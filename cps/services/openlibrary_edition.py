# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""HTTP access to Open Library edition JSON and the original MARC records.

This is the single place every Open Library request goes through, so the
exception contract, the rate limiter and the response validation are shared by
the foreground provider and the background save task alike.

Exception contract
------------------
``OLUnavailable`` means "the request did not produce a usable answer and may be
retried": a timeout, a connection error, a rate-limit (429), a refusal (403) or
a 5xx. It carries ``status`` (``rate_limited`` / ``blocked`` / ``error``) and,
when the server sent one, ``retry_after``. A 404 means "no such edition" and
returns ``None`` (an empty result for a search). A malformed body or a permanent
client error (any other 4xx) raises ``ValueError`` — that is a data/format
problem, not a transient outage, and must not be retried as one.

Retries
-------
Each request function performs exactly one HTTP attempt. ``call_with_retries``
adds bounded exponential backoff (with jitter, and ``Retry-After`` when the
server sent one) around it; the foreground provider uses two attempts and the
background task four. ``Retry-After`` accepts seconds or an HTTP date and is
capped by the caller's ``max_delay``.

Rate limiting
-------------
Open Library allows 1 request/second anonymously and 3 requests/second when the
client identifies itself with a contact email, so the Open Library interval is
1.1 s without one and 0.4 s with one. Open Library and archive.org have
independent limiters, so a background MARC download cannot
delay an interactive search. Each limiter reserves its next free slot under a
short lock and sleeps *outside* it, so a waiting thread never blocks the other
service (or another caller of the same service). This is thread-safe within one
process; it does not coordinate separate OS processes that share one public IP,
so a multi-process deployment should either run a single worker or accept the
conservative interval per process.
"""

import copy
import random
import re
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache

import requests

from cps import constants
from cps.services.isbn import isbn13 as normalize_isbn

# Open Library's edition JSON uses ``<item>/<file>:<offset>:<length>``
# (for example ``marc_overdrive/InternetArchiveCrMarc-....mrc:2799750:1952``).
# Some older fixtures/documents also show a leading ``marc:``; accept both.
_LOC = re.compile(r"^(?:marc:)?([^/]+)/([^:]+):(\d+):(\d+)$")

SEARCH_URL = "https://openlibrary.org/search.json"
# Foreground timeouts are short: a user is waiting in the search dialog.
DEFAULT_SEARCH_TIMEOUT = (5, 12)
# The background task may be more patient with the edition and MARC requests.
DEFAULT_EDITION_TIMEOUT = (10, 30)
DEFAULT_MARC_TIMEOUT = (10, 30)
DEFAULT_AUTHOR_TIMEOUT = (10, 30)
DEFAULT_COVER_TIMEOUT = (10, 30)

# One request per this many seconds, shared by every caller in this process.
MIN_INTERVAL = 1.1
# An identified client (contact email in the User-Agent) may use 3 req/s.
IDENTIFIED_INTERVAL = 0.4
# Archive.org is a different service with its own policy; keep its throttle
# separate from the Open Library one.
ARCHIVE_MIN_INTERVAL = 1.1


def _contact_email():
    """The admin-configured contact address, or "" in CLI/ingest contexts."""
    try:
        from cps import config
        return config.resolved_openlibrary_contact_email()
    except Exception:  # noqa: BLE001 — never fail a request over a header
        return ""


def build_headers():
    """Per-request headers; the email identifies this server to Open Library.

    The address is optional and is never logged. Callers must not put the
    result into an exception message.
    """
    email = _contact_email()
    user_agent = (f"{constants.USER_AGENT} ({email})" if email
                  else constants.USER_AGENT)
    return {"User-Agent": user_agent}


class _Limiter:
    """Reserve a request slot under a lock, then sleep outside it."""

    def __init__(self, interval_fn):
        self._interval_fn = interval_fn
        self._lock = threading.Lock()
        self._next_free = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_free)
            self._next_free = start + self._interval_fn()
        delay = start - now
        if delay > 0:
            time.sleep(delay)


OL_LIMITER = _Limiter(
    lambda: IDENTIFIED_INTERVAL if _contact_email() else MIN_INTERVAL)
ARCHIVE_LIMITER = _Limiter(lambda: ARCHIVE_MIN_INTERVAL)

# Edition JSON is immutable for our purposes and a repeated lookup is common
# (provider then task). Keep a success for an hour; remember a 404 for a day so
# an ISBN Open Library does not know is not requested on every trigger.
# Exceptions are never cached, so an outage is retried on the next trigger.
_EDITION_CACHE = {}
_EDITION_CACHE_LOCK = threading.Lock()
_EDITION_CACHE_MAX = 256
_EDITION_SUCCESS_TTL = 3600.0
_EDITION_MISS_TTL = 86400.0

# Author names are shared between the interactive ISBN lookup and the archive
# task. Cache by author key; misses (404) are remembered for a day and errors
# are never cached.
_AUTHOR_CACHE = {}
_AUTHOR_CACHE_LOCK = threading.Lock()
_AUTHOR_CACHE_MAX = 512
_AUTHOR_SUCCESS_TTL = 3600.0
_AUTHOR_MISS_TTL = 86400.0
_AUTHOR_KEY = re.compile(r"^(?:/authors/)?([A-Za-z0-9_-]+)/?$")


def _cache_edition(isbn, value, now):
    ttl = _EDITION_MISS_TTL if value is None else _EDITION_SUCCESS_TTL
    with _EDITION_CACHE_LOCK:
        if len(_EDITION_CACHE) >= _EDITION_CACHE_MAX:
            for key, (expiry, _unused) in list(_EDITION_CACHE.items()):
                if expiry <= now:
                    _EDITION_CACHE.pop(key, None)
            while len(_EDITION_CACHE) >= _EDITION_CACHE_MAX:
                _EDITION_CACHE.pop(next(iter(_EDITION_CACHE)))
        _EDITION_CACHE[isbn] = (now + ttl, value)


def _cache_author(key, value, now):
    ttl = _AUTHOR_MISS_TTL if value is None else _AUTHOR_SUCCESS_TTL
    with _AUTHOR_CACHE_LOCK:
        if len(_AUTHOR_CACHE) >= _AUTHOR_CACHE_MAX:
            for cached_key, (expiry, _unused) in list(_AUTHOR_CACHE.items()):
                if expiry <= now:
                    _AUTHOR_CACHE.pop(cached_key, None)
            while len(_AUTHOR_CACHE) >= _AUTHOR_CACHE_MAX:
                _AUTHOR_CACHE.pop(next(iter(_AUTHOR_CACHE)))
        _AUTHOR_CACHE[key] = (now + ttl, value)


class OLUnavailable(Exception):
    """Timeout / connection error / 403 / 429 / 5xx — retryable."""

    def __init__(self, message, status="error", retry_after=None):
        super().__init__(message)
        #: UI-facing class: "rate_limited", "blocked" or "error".
        self.status = status
        #: Seconds the server asked us to wait, when it sent Retry-After.
        self.retry_after = retry_after


def _retry_after_seconds(response):
    """Parse the Retry-After header (seconds or an HTTP date) or None."""
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _jittered_backoff(delay, max_delay):
    """Exponential backoff with jitter, never above ``max_delay``."""
    return min(min(delay, max_delay) * (0.5 + random.random()), max_delay)


def _close(response):
    """Close a response without letting teardown mask the real error.

    Test doubles and aborted streams can have no ``raw``; a failing ``close``
    must not replace the status/validation exception the caller needs.
    """
    try:
        response.close()
    except Exception:  # noqa: BLE001
        pass


def _http_failure(response):
    """Map a retryable status to OLUnavailable, or return None."""
    code = response.status_code
    if code == 429:
        return OLUnavailable(f"HTTP {code}", status="rate_limited",
                             retry_after=_retry_after_seconds(response))
    if code in (403, 503):
        # 503 is how a fronting CDN says "go away"; the shared provider-status
        # vocabulary already calls that blocked, not a generic error.
        return OLUnavailable(f"HTTP {code}", status="blocked")
    if code >= 500:
        return OLUnavailable(f"HTTP {code}", status="error",
                             retry_after=_retry_after_seconds(response))
    return None


def call_with_retries(fn, *, attempts, base_delay=1.0, max_delay=8.0,
                      sleep=time.sleep, cancelled=None):
    """Call ``fn`` once per attempt, retrying only ``OLUnavailable``.

    Exponential backoff with jitter, and the server's ``Retry-After`` when the
    failure carries one, capped at ``max_delay``. ``cancelled`` is polled before
    every attempt so a task can stop waiting between retries.
    """
    delay = base_delay
    for attempt in range(attempts):
        if cancelled and cancelled():
            raise OLUnavailable("cancelled", status="cancelled")
        try:
            return fn()
        except OLUnavailable as exc:
            if attempt == attempts - 1:
                raise
            if exc.retry_after is not None:
                wait = min(max(exc.retry_after, 0.0), max_delay)
            else:
                wait = _jittered_backoff(delay, max_delay)
            sleep(wait)
            delay *= 2
    raise OLUnavailable("retries exhausted")


def search_books(query, fields, limit, *, timeout=DEFAULT_SEARCH_TIMEOUT,
                 query_param="q"):
    """Search Open Library through the shared HTTP service.

    ``query`` is the URL-encoded value for ``query_param`` (normally ``q``
    built from the title tokens; ``isbn`` for an ISBN lookup). One HTTP attempt:
    the caller wraps this in ``call_with_retries``. A 404 is an empty result;
    permanent 4xx errors and malformed JSON raise ``ValueError``.
    """
    url = f"{SEARCH_URL}?{query_param}={query}&fields={fields}&limit={limit}"
    OL_LIMITER.wait()
    try:
        r = requests.get(url, headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    try:
        if r.status_code == 404:
            return {"docs": []}
        failure = _http_failure(r)
        if failure:
            raise failure
        if 400 <= r.status_code < 500:
            raise ValueError(f"unexpected HTTP {r.status_code}")
        try:
            return r.json()
        except ValueError as exc:
            raise ValueError(f"invalid search JSON: {exc}") from exc
    finally:
        _close(r)


def fetch_edition(isbn13, *, timeout=DEFAULT_EDITION_TIMEOUT):
    """One attempt at the edition JSON; 404 returns None.

    A successful edition is cached for an hour and a 404 for a day. Callers get
    a deep copy, so mutating a returned record cannot poison the cache.
    """
    now = time.monotonic()
    with _EDITION_CACHE_LOCK:
        cached = _EDITION_CACHE.get(isbn13)
        if cached is not None and cached[0] > now:
            return copy.deepcopy(cached[1])

    OL_LIMITER.wait()
    try:
        r = requests.get(f"https://openlibrary.org/isbn/{isbn13}.json",
                         headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    try:
        if r.status_code == 404:
            _cache_edition(isbn13, None, now)
            return None
        failure = _http_failure(r)
        if failure:
            raise failure
        if 400 <= r.status_code < 500:
            raise ValueError(f"unexpected HTTP {r.status_code}")
        try:
            value = r.json()
        except ValueError as exc:
            # Invalid JSON / wrong content type: a data problem, not an outage.
            raise ValueError(f"invalid edition JSON: {exc}") from exc
        _cache_edition(isbn13, value, now)
        return copy.deepcopy(value)
    finally:
        _close(r)


def normalize_author_key(key):
    """Return the canonical ``/authors/<id>`` path, or None for an invalid key."""
    if not isinstance(key, str):
        return None
    match = _AUTHOR_KEY.match(key.strip())
    return f"/authors/{match.group(1)}" if match else None


def fetch_author(key, *, timeout=DEFAULT_AUTHOR_TIMEOUT):
    """One attempt at an author JSON; return its display name or None on 404.

    The author key must resolve to an Open Library ``/authors/<id>`` path so
    the request is always to the fixed Open Library host. Successful names are
    cached for an hour and 404s for a day; exceptions are not cached. Callers
    wrap this in ``call_with_retries``.
    """
    normalized = normalize_author_key(key)
    if not normalized:
        raise ValueError("invalid Open Library author key")
    now = time.monotonic()
    with _AUTHOR_CACHE_LOCK:
        cached = _AUTHOR_CACHE.get(normalized)
        if cached is not None and cached[0] > now:
            return cached[1]

    OL_LIMITER.wait()
    try:
        r = requests.get(f"https://openlibrary.org{normalized}.json",
                         headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    try:
        if r.status_code == 404:
            _cache_author(normalized, None, now)
            return None
        failure = _http_failure(r)
        if failure:
            raise failure
        if 400 <= r.status_code < 500:
            raise ValueError(f"unexpected HTTP {r.status_code}")
        try:
            payload = r.json()
        except ValueError as exc:
            raise ValueError(f"invalid author JSON: {exc}") from exc
        name = payload.get("name") if isinstance(payload, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("invalid author JSON: missing name")
        name = name.strip()
        _cache_author(normalized, name, now)
        return name
    finally:
        _close(r)


def positive_cover_id(value):
    """Return a positive integer cover ID, or None."""
    if isinstance(value, bool):
        return None
    try:
        cover_id = int(value)
    except (TypeError, ValueError):
        return None
    return cover_id if cover_id > 0 else None


def edition_cover_id(edition):
    """The exact edition's first positive cover ID, or None.

    ``covers`` may contain ``-1`` as Open Library's "no cover" sentinel and
    other entries may be malformed; only the exact edition object is consulted,
    never a work or sibling edition.
    """
    if not isinstance(edition, dict):
        return None
    covers = edition.get("covers")
    if isinstance(covers, (str, bytes)) or not isinstance(covers, (list, tuple)):
        return None
    for value in covers:
        cover_id = positive_cover_id(value)
        if cover_id is not None:
            return cover_id
    return None


def is_image_bytes(content):
    """True when ``content`` starts with a supported image format's magic bytes."""
    if not isinstance(content, (bytes, bytearray)) or not content:
        return False
    data = bytes(content)
    if data.startswith(b"\xff\xd8\xff"):              # JPEG
        return True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):        # PNG
        return True
    if (len(data) >= 12 and data[:4] == b"RIFF"
            and data[8:12] == b"WEBP"):              # WebP
        return True
    if data.startswith(b"BM"):                       # BMP
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):      # GIF
        return True
    return False


def fetch_cover(cover_id, *, timeout=DEFAULT_COVER_TIMEOUT):
    """One attempt at the exact edition's large cover; 404 means no cover.

    ``default=false`` makes Open Library answer 404 instead of its generic
    placeholder, so a missing image is never stored as a cover. The body must
    have a supported image signature; a non-image error page raises ValueError.
    Callers wrap this in ``call_with_retries``.
    """
    cid = positive_cover_id(cover_id)
    if cid is None:
        raise ValueError("invalid Open Library cover id")
    url = f"https://covers.openlibrary.org/b/id/{cid}-L.jpg?default=false"
    OL_LIMITER.wait()
    try:
        r = requests.get(url, headers=build_headers(), timeout=timeout)
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    try:
        if r.status_code == 404:
            return None
        failure = _http_failure(r)
        if failure:
            raise failure
        if 400 <= r.status_code < 500:
            raise ValueError(f"unexpected HTTP {r.status_code}")
        if r.status_code != 200:
            raise OLUnavailable(f"cover HTTP {r.status_code}")
        content = r.content
        if not is_image_bytes(content):
            raise ValueError("cover is not an image")
        return bytes(content)
    finally:
        _close(r)


def edition_has_isbn(edition, isbn):
    """True when ``edition`` carries ``isbn`` in ``isbn_13`` or ``isbn_10``.

    Both sides are compared as checksum-valid ISBN-13s, so a matching ISBN-10
    is equivalent to the requested ISBN-13 and a redirected or unrelated
    edition does not pass.
    """
    wanted = normalize_isbn(isbn)
    if not isinstance(edition, dict) or not wanted:
        return False
    for field in ("isbn_13", "isbn_10"):
        values = edition.get(field)
        if values is None:
            continue
        if isinstance(values, str) or not isinstance(values, (list, tuple, set)):
            values = [values]
        if any(normalize_isbn(value) == wanted for value in values):
            return True
    return False


def parse_locator(text):
    """Parse an ``<item>/<file>:<offset>:<length>`` locator, or None.

    Open Library's real ``source_records`` omit the optional leading ``marc:``
    (``marc_overdrive/...``); both spellings are accepted.
    """
    match = _LOC.match(text or "")
    return match.groups() if match else None


def marc_locators(edition):
    return [parsed for s in edition.get("source_records", [])
            if (parsed := parse_locator(s))]


def ordered_marc_locators(edition):
    """MARC locators with the most authoritative source first.

    Library of Congress records are the most likely to carry series fields
    (490/830); ``marc_loc_updates`` is the freshest LoC extract. The sort is
    stable, so the order inside a group is preserved. The save task deliberately
    keeps the unsorted order: its archive file names contain the 1-based
    position, and re-ordering would rename files of an existing archive.
    """
    def rank(locator):
        item = locator[0]
        if item.startswith("marc_loc_updates"):
            return 0
        if item.startswith("marc_loc"):
            return 1
        return 2

    return sorted(marc_locators(edition), key=rank)


@lru_cache(maxsize=128)
def fetch_marc(item, fname, off, ln, *, timeout=DEFAULT_MARC_TIMEOUT):
    off, ln = int(off), int(ln)
    ARCHIVE_LIMITER.wait()
    try:
        r = requests.get(f"https://archive.org/download/{item}/{fname}",
                         headers={**build_headers(), "Range": f"bytes={off}-{off+ln-1}"},
                         stream=True, timeout=timeout)
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    try:
        if r.status_code == 200:           # the whole ~200 MB file, not our range
            raise OLUnavailable("archive.org ignored the range request")
        failure = _http_failure(r)
        if failure:
            raise failure
        if 400 <= r.status_code < 500:
            raise ValueError(f"unexpected archive.org HTTP {r.status_code}")
        if r.status_code != 206:
            raise OLUnavailable(f"archive.org HTTP {r.status_code}")
        data = r.content
        # Content-Range: "bytes 0-898/123456" — the served window must match the
        # requested one, or a proxy/redirect handed back a different slice.
        content_range = r.headers.get("Content-Range", "")
        m = re.match(r"bytes\s+(\d+)-(\d+)/(\d+)", content_range)
        if m and (int(m.group(1)) != off or int(m.group(2)) != off + ln - 1):
            raise ValueError(f"archive.org range mismatch: {content_range!r}")
        if len(data) != ln:
            raise ValueError(f"incomplete MARC record: {len(data)} != {ln}")
        if int(data[:5]) != len(data) or data[-1:] != b"\x1d":
            raise ValueError("incomplete MARC record")
        return data
    except requests.RequestException as exc:
        raise OLUnavailable(type(exc).__name__) from exc
    finally:
        _close(r)


def parse_marc(data):
    """Binary MARC21 to {tag: [str | {subfield: [values]}]}. UTF-8 records only."""
    if len(data) < 25:
        raise ValueError("MARC record too short")
    if data[9:10] != b"a":                # leader/09: 'a' = UTF-8, blank = MARC-8
        raise ValueError("MARC-8 record: store the raw file, skip parsing")
    base = int(data[12:17])
    if not 25 <= base <= len(data):
        raise ValueError(f"bad MARC base address {base}")
    directory = data[24:base - 1]
    if len(directory) % 12:
        raise ValueError("MARC directory length not a multiple of 12")
    out = {}
    for i in range(0, len(directory), 12):
        tag = directory[i:i+3].decode("ascii", "replace")
        ln, st = int(directory[i+3:i+7]), int(directory[i+7:i+12])
        start = base + st
        if start < base or start + ln - 1 > len(data):
            raise ValueError(f"MARC field {tag} out of bounds")
        field = data[start: start + ln - 1]
        if tag < "010":
            out.setdefault(tag, []).append(field.decode("utf-8", "replace"))
        else:
            subs = {}
            for part in field[2:].split(b"\x1f"):
                if part:
                    subs.setdefault(chr(part[0]), []).append(part[1:].decode("utf-8", "replace"))
            out.setdefault(tag, []).append(subs)
    return out


def series_from_marc(rec):
    for tag in ("830", "490"):            # 830 = authorised form, 490 = as printed
        for f in rec.get(tag, []):
            name = re.sub(r"\s*\([^)]*\)", "", (f.get("a") or [""])[0]).strip(" ;,.:/")
            m = re.search(r"\d+(?:\.\d+)?", (f.get("v") or [""])[0])
            if name:
                return name, float(m.group()) if m else None
    return None, None