# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""HTTP contract and retry behaviour of the shared Open Library service.

No network access: ``requests.get`` is replaced by a queue of fake responses.
The retry helper's ``sleep`` is injected, so the tests are instant.
"""
from __future__ import annotations

import datetime as dt
from email.utils import format_datetime

import pytest

from cps.services import openlibrary_edition as ol

pytestmark = pytest.mark.unit


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None,
                 content=b"", json_error=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.content = content
        self._json_error = json_error
        self.closed = False

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    """Never wait on the real limiters and never reuse a cached MARC record."""
    monkeypatch.setattr(ol.OL_LIMITER, "wait", lambda: None)
    monkeypatch.setattr(ol.ARCHIVE_LIMITER, "wait", lambda: None)
    ol.fetch_marc.cache_clear()
    with ol._EDITION_CACHE_LOCK:
        ol._EDITION_CACHE.clear()
    with ol._AUTHOR_CACHE_LOCK:
        ol._AUTHOR_CACHE.clear()


def _install(monkeypatch, responses):
    calls = []
    queue = list(responses)

    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return queue.pop(0)

    monkeypatch.setattr(ol.requests, "get", fake_get)
    return calls


def test_edition_404_returns_none_without_retry(monkeypatch):
    calls = _install(monkeypatch, [FakeResponse(404)])
    assert ol.fetch_edition("9780521821490") is None
    assert len(calls) == 1


def test_edition_429_carries_status_and_retry_after(monkeypatch):
    _install(monkeypatch, [FakeResponse(429, headers={"Retry-After": "30"})])
    with pytest.raises(ol.OLUnavailable) as info:
        ol.fetch_edition("9780521821490")
    assert info.value.status == "rate_limited"
    assert info.value.retry_after == 30.0


def test_retry_helper_clamps_retry_after(monkeypatch):
    _install(monkeypatch, [
        FakeResponse(429, headers={"Retry-After": "3600"}),
        FakeResponse(200, payload={"key": "/books/OL1M"}),
    ])
    sleeps = []
    result = ol.call_with_retries(
        lambda: ol.fetch_edition("9780521821490"),
        attempts=2, max_delay=8.0, sleep=sleeps.append,
    )
    assert result == {"key": "/books/OL1M"}
    assert sleeps == [8.0]


def test_retry_after_accepts_an_http_date():
    when = dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=3)
    response = FakeResponse(headers={
        "Retry-After": format_datetime(when, usegmt=True)})
    assert 1.0 <= ol._retry_after_seconds(response) <= 4.0


def test_permanent_4xx_is_a_value_error_and_is_not_retried(monkeypatch):
    calls = _install(monkeypatch, [FakeResponse(410)])
    with pytest.raises(ValueError, match="unexpected HTTP 410"):
        ol.fetch_edition("9780521821490")
    assert len(calls) == 1


def test_foreground_attempts_are_bounded(monkeypatch):
    calls = _install(monkeypatch, [FakeResponse(500), FakeResponse(500)])
    with pytest.raises(ol.OLUnavailable):
        ol.call_with_retries(
            lambda: ol.fetch_edition("9780521821490"),
            attempts=2, sleep=lambda _delay: None,
        )
    assert len(calls) == 2


def test_403_is_reported_as_blocked(monkeypatch):
    _install(monkeypatch, [FakeResponse(403)])
    with pytest.raises(ol.OLUnavailable) as info:
        ol.fetch_edition("9780521821490")
    assert info.value.status == "blocked"


def test_503_is_reported_as_blocked(monkeypatch):
    _install(monkeypatch, [FakeResponse(503)])
    with pytest.raises(ol.OLUnavailable) as info:
        ol.fetch_edition("9780521821490")
    assert info.value.status == "blocked"


def test_search_404_is_an_empty_result(monkeypatch):
    _install(monkeypatch, [FakeResponse(404)])
    assert ol.search_books("q", "key", 10) == {"docs": []}


def test_invalid_json_is_a_value_error(monkeypatch):
    _install(monkeypatch, [FakeResponse(200, json_error=ValueError("bad"))])
    with pytest.raises(ValueError, match="invalid edition JSON"):
        ol.fetch_edition("9780521821490")


def _marc_blob(length=30):
    body = b"x" * (length - 6)
    return (b"%05d" % length) + body + b"\x1d"


def test_fetch_marc_200_is_unavailable(monkeypatch):
    _install(monkeypatch, [FakeResponse(200, content=_marc_blob())])
    with pytest.raises(ol.OLUnavailable):
        ol.fetch_marc("item-200", "f.mrc", 0, 30)


def test_fetch_marc_rejects_a_mismatched_range(monkeypatch):
    _install(monkeypatch, [FakeResponse(
        206, content=_marc_blob(), headers={"Content-Range": "bytes 5-34/100"})])
    with pytest.raises(ValueError, match="range mismatch"):
        ol.fetch_marc("item-range", "f.mrc", 0, 30)


def test_fetch_marc_rejects_a_short_body(monkeypatch):
    _install(monkeypatch, [FakeResponse(206, content=_marc_blob())])
    with pytest.raises(ValueError, match="incomplete MARC record"):
        ol.fetch_marc("item-short", "f.mrc", 0, 31)


def test_fetch_marc_returns_the_slice(monkeypatch):
    blob = _marc_blob()
    _install(monkeypatch, [FakeResponse(
        206, content=blob, headers={"Content-Range": "bytes 0-29/100"})])
    assert ol.fetch_marc("item-good", "f.mrc", 0, 30) == blob


def test_edition_404_is_cached_for_a_day(monkeypatch):
    calls = _install(monkeypatch, [FakeResponse(404), FakeResponse(404)])
    clock = [1000.0]
    monkeypatch.setattr(ol.time, "monotonic", lambda: clock[0])

    assert ol.fetch_edition("9780521821490") is None
    assert ol.fetch_edition("9780521821490") is None
    assert len(calls) == 1

    clock[0] += ol._EDITION_MISS_TTL + 1
    assert ol.fetch_edition("9780521821490") is None
    assert len(calls) == 2


def test_edition_success_is_cached_and_deep_copied(monkeypatch):
    payload = {"key": "/books/OL1M", "title": "T"}
    calls = _install(monkeypatch, [
        FakeResponse(200, payload=payload),
        FakeResponse(200, payload=payload),
    ])
    first = ol.fetch_edition("9780521821490")
    first["title"] = "mutated"
    second = ol.fetch_edition("9780521821490")
    assert second["title"] == "T"
    assert len(calls) == 1


def test_an_outage_is_not_cached(monkeypatch):
    calls = _install(monkeypatch, [
        FakeResponse(500),
        FakeResponse(200, payload={"key": "/books/OL1M"}),
    ])
    with pytest.raises(ol.OLUnavailable):
        ol.fetch_edition("9780521821490")
    assert ol.fetch_edition("9780521821490") == {"key": "/books/OL1M"}
    assert len(calls) == 2


def test_author_name_uses_the_shared_limiter_and_is_cached(monkeypatch):
    waited = []
    monkeypatch.setattr(ol.OL_LIMITER, "wait", lambda: waited.append(True))
    calls = _install(monkeypatch, [
        FakeResponse(200, payload={"key": "/authors/OL1A", "name": "Jane Doe"}),
    ])
    assert ol.fetch_author("/authors/OL1A") == "Jane Doe"
    assert ol.fetch_author("/authors/OL1A") == "Jane Doe"
    assert len(calls) == 1
    assert waited == [True]
    assert calls[0][0] == "https://openlibrary.org/authors/OL1A.json"


def test_author_404_is_none_and_cached(monkeypatch):
    calls = _install(monkeypatch, [FakeResponse(404)])
    assert ol.fetch_author("/authors/OL404A") is None
    assert ol.fetch_author("/authors/OL404A") is None
    assert len(calls) == 1


def test_author_outage_is_not_cached(monkeypatch):
    calls = _install(monkeypatch, [
        FakeResponse(500),
        FakeResponse(200, payload={"name": "Jane Doe"}),
    ])
    with pytest.raises(ol.OLUnavailable):
        ol.fetch_author("/authors/OL1A")
    assert ol.fetch_author("/authors/OL1A") == "Jane Doe"
    assert len(calls) == 2


def test_invalid_author_key_is_rejected_without_a_request(monkeypatch):
    calls = _install(monkeypatch, [])
    with pytest.raises(ValueError, match="author key"):
        ol.fetch_author("https://example.org/authors/OL1A")
    assert calls == []


def test_author_without_a_name_is_invalid(monkeypatch):
    _install(monkeypatch, [FakeResponse(200, payload={"key": "/authors/OL1A"})])
    with pytest.raises(ValueError, match="missing name"):
        ol.fetch_author("/authors/OL1A")


def test_edition_cover_id_uses_first_positive_id_only():
    assert ol.edition_cover_id({"covers": [-1, 0, 14759191, 2]}) == 14759191
    assert ol.edition_cover_id({"covers": [-1, 0]}) is None
    assert ol.edition_cover_id({}) is None
    assert ol.edition_cover_id({"covers": "14759191"}) is None


def test_fetch_cover_uses_default_false_and_shared_limiter(monkeypatch):
    waited = []
    monkeypatch.setattr(ol.OL_LIMITER, "wait", lambda: waited.append(True))
    jpeg = b"\xff\xd8\xff\xe0fake-jpeg"
    calls = _install(monkeypatch, [FakeResponse(200, content=jpeg)])
    assert ol.fetch_cover(14759191) == jpeg
    assert waited == [True]
    assert calls[0][0] == (
        "https://covers.openlibrary.org/b/id/14759191-L.jpg?default=false")


def test_fetch_cover_404_is_no_cover(monkeypatch):
    _install(monkeypatch, [FakeResponse(404, content=b"not found")])
    assert ol.fetch_cover(14759191) is None


def test_fetch_cover_rejects_a_non_image(monkeypatch):
    _install(monkeypatch, [FakeResponse(200, content=b"<html>not an image</html>")])
    with pytest.raises(ValueError, match="not an image"):
        ol.fetch_cover(14759191)


def test_fetch_cover_429_is_unavailable(monkeypatch):
    _install(monkeypatch, [FakeResponse(429)])
    with pytest.raises(ol.OLUnavailable) as info:
        ol.fetch_cover(14759191)
    assert info.value.status == "rate_limited"


def test_invalid_cover_id_is_rejected_without_a_request(monkeypatch):
    calls = _install(monkeypatch, [])
    with pytest.raises(ValueError, match="cover id"):
        ol.fetch_cover(0)
    assert calls == []
