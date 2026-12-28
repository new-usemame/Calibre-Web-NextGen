# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Save the Open Library search data for a book.

Modelled on :class:`cps.tasks.metadata_backup.TaskBackupMetadata`: a
``CalibreTask`` that runs in the worker thread, opens its own ``CalibreDB``
session and writes into the book's folder. It is queued after a successful
metadata apply — the auto-fetch in ``metadata_helper`` or a manual apply in
``editbooks.edit_book_param`` — so it runs whichever metadata provider won.
The saved data is keyed on the book's own ISBN, not on the provider.

This is *not* the library backup workflow (``TaskBackupMetadata``, which
writes ``metadata.opf``). It only records what Open Library returned for the
book, so the lookup can be reproduced later without re-querying.

Layout written under
``<book_path>/<book.path>/data/metadata/<isbn13>/openlibrary/``:

* ``edition.json``  — the raw Open Library edition object.
* ``authors.json``  — ``[{"key": "/authors/...", "name": "..."}]`` resolved
  from the edition's structured author keys.
* ``cover.jpg`` — the exact edition's first positive cover ID, when available.
  A missing cover ID or a 404 writes no file and is not an error.
* ``marc_<n>_<item>_<offset>.mrc`` — one file per MARC record, ``<n>`` is the
  record's position (1-based), ``<item>``/``<offset>`` come from the
  ``source_records`` locator with the ``:``/``/`` stripped so the name is
  filesystem-safe.
* ``sources.json`` — the manifest and the archive's completion record: one
  entry per source with its ``locator``, ``file``, SHA-256, fetch date and, for
  a source that could not be retrieved, its ``error``. An unavailable edition
  cover is kept as a non-error ``available: false`` marker so it is not
  requested again.

An existing pre-layout ``data/openlibrary/`` directory is migrated once to
``data/metadata/<isbn13>/openlibrary/`` using the ISBN in its ``sources.json``.
Migration never overwrites an existing destination and leaves the old directory
untouched if anything fails.

The directory is created only once an edition has been retrieved, carries the
requested ISBN and is about to be written. A 404 (unknown ISBN), a mismatched
edition or an Open Library/Archive.org outage writes **nothing** to the
library: it is logged, and the next trigger retries. There is no failure
manifest; an old ``"status": "failed"`` manifest from an earlier build is still
read and treated as "not complete", so it is retried.

Completion is driven by the manifest, never by the mere presence of
``edition.json``: a run that saved the edition but failed a MARC download is
``partial`` and is retried on the next run, while ``complete``/``no_marc`` are
left alone. Files are written atomically (temp file + ``os.replace``) and the
manifest is written last, so an interrupted run cannot leave a file that looks
complete. The worker runs one task at a time, so no per-book lock is needed.

Every run ends with exactly one outcome line::

    Open Library save for book <id> (<isbn>): <outcome>

where ``<outcome>`` is ``saved``, ``skipped_complete``, ``no_isbn``,
``disabled``, ``not_found``, ``unavailable:<status>`` or ``cancelled``.
``not_found`` is logged at INFO, ``unavailable:<status>`` at WARNING, and
``skipped_complete`` / ``no_isbn`` / ``disabled`` at DEBUG. The line never
contains the contact email.
"""

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone

from cps import config, db, logger
from cps.services.isbn import ISBN_IDENTIFIER_TYPES, isbn13 as normalize_isbn
from cps.services.metadata_archive import (
    OPENLIBRARY_SOURCE,
    archive_dir,
    legacy_openlibrary_dir,
)
from cps.services.openlibrary_edition import (
    OLUnavailable,
    call_with_retries,
    edition_cover_id,
    edition_has_isbn,
    fetch_author,
    fetch_cover,
    fetch_edition,
    fetch_marc,
    is_image_bytes,
    marc_locators,
    parse_locator,
)
from cps.services.worker import CalibreTask, STAT_CANCELLED, STAT_ENDED
from flask_babel import lazy_gettext as N_

log = logger.create()

# The background task may be more patient than an interactive search. The
# retry helper owns the waits; the task only supplies the cancellable sleep.
BACKGROUND_ATTEMPTS = 4
BACKGROUND_MAX_DELAY = 60.0

# Manifest status values. ``failed`` is deliberately absent: a run that could
# not retrieve the edition writes nothing. Legacy manifests with that status
# are still read (and retried) because they are not complete.
STATUS_COMPLETE = "complete"    # edition + every discovered MARC source saved
STATUS_PARTIAL = "partial"      # edition saved, one or more MARC sources failed
STATUS_NO_MARC = "no_marc"      # edition saved, no MARC locators were present

AUTHORS_LOCATOR = "authors"

OUTCOME_SAVED = "saved"
OUTCOME_SKIPPED_COMPLETE = "skipped_complete"
OUTCOME_NO_ISBN = "no_isbn"
OUTCOME_DISABLED = "disabled"
OUTCOME_NOT_FOUND = "not_found"
OUTCOME_CANCELLED = "cancelled"


def _safe(value: str) -> str:
    """Strip the characters that are illegal or awkward in a file name."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", value or "")


def _book_isbn(book) -> str:
    """The book's first checksum-valid ISBN-13, or ''."""
    for identifier in getattr(book, "identifiers", []) or []:
        itype = (getattr(identifier, "type", "") or "").lower()
        if itype in ISBN_IDENTIFIER_TYPES:
            isbn = normalize_isbn(getattr(identifier, "val", ""))
            if isbn:
                return isbn
    return ""


class TaskSaveOpenLibrarySearch(CalibreTask):
    """Write the Open Library edition + MARC records into the book folder."""

    def __init__(self, book_id, task_message=N_("Saving Open Library search data")):
        super().__init__(task_message)
        self.book_id = book_id
        self.log = logger.create()
        self.calibre_db = None

    # -- CalibreTask API ---------------------------------------------------

    def run(self, worker_thread):
        # The queue suppresses duplicate work while a task is pending; once it
        # starts, a later ISBN change may queue again.
        from cps.services.openlibrary_save import forget_pending, save_data_enabled
        forget_pending(self.book_id)
        isbn = ""
        outcome = "unavailable:error"
        try:
            if not save_data_enabled():
                outcome = OUTCOME_DISABLED
            else:
                self.calibre_db = db.CalibreDB(expire_on_commit=False, init=True)
                book = self.calibre_db.get_book(self.book_id)
                if book is None:
                    self.log.debug("No book %s for the Open Library save", self.book_id)
                    outcome = "unavailable:book_not_found"
                else:
                    isbn = _book_isbn(book)
                    outcome = self._save_book(book, isbn)
            self._handleSuccess()
        except Exception as ex:  # noqa: BLE001 — task must not crash the worker
            self.log.debug("Error saving Open Library search data: %s", ex)
            outcome = "unavailable:error"
            self._handleError(str(ex))
        finally:
            self._log_outcome(isbn, outcome)
            if self.calibre_db is not None and self.calibre_db.session is not None:
                self.calibre_db.session.close()

    @property
    def name(self):
        return "Open Library search data"

    @property
    def is_cancellable(self):
        return True

    def __str__(self):
        return f"Save Open Library search data for book {self.book_id}"

    # -- work --------------------------------------------------------------

    def _cancelled(self):
        return self.stat in (STAT_CANCELLED, STAT_ENDED)

    def _save_book(self, book, isbn):
        """Archive one book; return its outcome token."""
        from cps.services.openlibrary_save import save_data_enabled
        if not save_data_enabled():
            return OUTCOME_DISABLED
        if self._cancelled():
            return OUTCOME_CANCELLED
        isbn = normalize_isbn(isbn)
        if not isbn:
            self.log.debug("Book %s has no valid ISBN; skipping Open Library save",
                           getattr(book, "id", "?"))
            return OUTCOME_NO_ISBN

        # Google Drive storage has no sidecar-directory equivalent here; say so
        # rather than writing to an unrelated local path.
        if getattr(config, "config_use_google_drive", False):
            self.log.warning("Open Library save is not supported with Google Drive "
                             "storage; skipping book %s", getattr(book, "id", "?"))
            return "unavailable:storage"

        book_dir = os.path.join(config.get_book_path(), book.path)
        self._migrate_legacy_archive(book_dir)
        target = archive_dir(book_dir, isbn, OPENLIBRARY_SOURCE)
        return self._save_book_locked(book, isbn, target)

    def _migrate_legacy_archive(self, book_dir):
        """Move ``data/openlibrary`` into the per-ISBN layout, if possible.

        The manifest's ISBN decides the destination, not the book's current
        ISBN: when a book's ISBN changed, the old archive still belongs to the
        old ISBN. The move is skipped if the destination already exists, and a
        failed move leaves the legacy directory in place.
        """
        legacy = legacy_openlibrary_dir(book_dir)
        if not os.path.isdir(legacy):
            return False
        legacy_manifest = self._read_manifest(os.path.join(legacy, "sources.json"))
        legacy_isbn = normalize_isbn(
            (legacy_manifest or {}).get("isbn"))
        if not legacy_isbn:
            self.log.debug("Legacy Open Library archive %s has no usable ISBN; "
                           "leaving it in place", legacy)
            return False
        destination = archive_dir(book_dir, legacy_isbn, OPENLIBRARY_SOURCE)
        if os.path.lexists(destination):
            self.log.debug("Open Library archive destination %s already exists; "
                           "leaving legacy archive %s in place", destination, legacy)
            return False
        try:
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            if os.path.lexists(destination):
                return False
            os.rename(legacy, destination)
        except OSError as exc:
            self.log.warning("Could not migrate legacy Open Library archive %s to %s: %s",
                             legacy, destination, exc)
            return False
        self.log.info("Migrated Open Library archive for %s to %s", legacy_isbn, destination)
        return True

    def _save_book_locked(self, book, isbn, target):
        manifest_path = os.path.join(target, "sources.json")
        manifest = self._read_manifest(manifest_path)
        edition_path = os.path.join(target, "edition.json")
        saved_edition = self._load_edition(edition_path) if os.path.isfile(edition_path) else None

        # Trust only files that are still on disk and whose SHA-256 matches the
        # manifest. Failed locators from a previous partial run are kept so they
        # are retried, and so a partial archive is never demoted to no_marc by
        # losing them. An unavailable cover (404 with default=false) is recorded
        # as a non-error marker so it is not requested again on every trigger.
        prev = list(manifest.get("sources", [])) if manifest else []
        verified = {}  # locator -> source entry (edition/author/cover/MARC file)
        cover_unavailable = {}
        for s in prev:
            locator = s.get("locator") or ""
            if locator.startswith("cover:") and s.get("available") is False:
                cover_unavailable[locator] = s
                continue
            if (locator and s.get("sha256") and not s.get("error")
                    and self._verify_file(target, s.get("file"), s["sha256"])):
                verified[locator] = s
        failed_locators = [s.get("locator") for s in prev
                           if s.get("error") and s.get("locator")]
        edition_key = manifest.get("edition_key") if manifest else None

        # Only a complete archive for the SAME ISBN is skippable, and only when
        # it also has authors.json and the exact edition's cover (or an explicit
        # unavailable-cover marker). Older Phase-2 archives are revisited once
        # to add those files. A no_marc manifest may predate real source_records.
        if self._archive_is_final(manifest, target, verified, cover_unavailable,
                                  saved_edition, isbn):
            self.log.debug("Book %s already has complete Open Library data for %s; skipping",
                           book.id, isbn)
            return OUTCOME_SKIPPED_COMPLETE

        edition = saved_edition
        has_edition_source = any(
            (s.get("locator") == f"isbn:{isbn}") for s in prev)
        if edition is not None and has_edition_source and f"isbn:{isbn}" not in verified:
            edition = None
        if edition is None:
            if self._cancelled():
                return OUTCOME_CANCELLED
            try:
                edition = self._get_edition(isbn)
            except OLUnavailable as exc:
                if self._cancelled():
                    return OUTCOME_CANCELLED
                self.log.debug("Open Library unavailable for %s: %s", isbn, exc)
                return f"unavailable:{exc.status}"
            if not edition:
                self.log.debug("No Open Library edition for ISBN %s (book %s)",
                               isbn, book.id)
                return OUTCOME_NOT_FOUND
            if not edition_has_isbn(edition, isbn):
                self.log.debug("Open Library edition for ISBN %s does not carry that "
                               "ISBN (book %s)", isbn, book.id)
                return OUTCOME_NOT_FOUND
            # Nothing was written yet: a failed lookup must not leave a folder
            # (or a failure manifest) in the user's library.
            os.makedirs(target, exist_ok=True)
            digest = self._atomic_write(edition_path, self._dumps(edition).encode("utf-8"))
            verified[f"isbn:{isbn}"] = {
                "file": "edition.json", "locator": f"isbn:{isbn}",
                "sha256": digest, "fetched_at": self._now(),
            }
            edition_key = self._edition_key(edition)
        elif f"isbn:{isbn}" not in verified and not edition_key:
            edition_key = self._edition_key(edition)

        cover_id = edition_cover_id(edition)
        active_cover = f"cover:{cover_id}" if cover_id is not None else None
        for locator in list(cover_unavailable):
            if locator != active_cover:
                cover_unavailable.pop(locator, None)

        authors_failed = False
        authors_path = os.path.join(target, "authors.json")
        if (AUTHORS_LOCATOR not in verified
                and manifest and manifest.get("status") in (STATUS_COMPLETE, STATUS_NO_MARC)
                and os.path.isfile(authors_path)):
            try:
                with open(authors_path, "rb") as f:
                    existing_authors = f.read()
                verified[AUTHORS_LOCATOR] = {
                    "file": "authors.json", "locator": AUTHORS_LOCATOR,
                    "sha256": hashlib.sha256(existing_authors).hexdigest(),
                    "fetched_at": manifest.get("updated_at") or self._now(),
                }
            except OSError:
                pass
        if AUTHORS_LOCATOR not in verified:
            if self._cancelled():
                self._write_manifest(
                    manifest_path, isbn, STATUS_PARTIAL,
                    self._final_sources(verified, [], cover_unavailable.values()), edition_key)
                return OUTCOME_CANCELLED
            author_entries, authors_failed, authors_cancelled = self._resolve_authors(edition)
            author_data = self._dumps(author_entries).encode("utf-8")
            author_digest = self._atomic_write(
                os.path.join(target, "authors.json"), author_data)
            if not authors_failed and not authors_cancelled:
                verified[AUTHORS_LOCATOR] = {
                    "file": "authors.json", "locator": AUTHORS_LOCATOR,
                    "sha256": author_digest, "fetched_at": self._now(),
                }
            if authors_cancelled:
                self._write_manifest(
                    manifest_path, isbn, STATUS_PARTIAL,
                    self._final_sources(verified, [], cover_unavailable.values()), edition_key)
                return OUTCOME_CANCELLED

        # Reconstruct the full locator set: from the loaded edition when
        # available, otherwise from verified + failed manifest entries.
        locators = marc_locators(edition) if edition else self._locators_from(
            list(verified.values()) + [{"locator": loc} for loc in failed_locators])
        failed = []
        for n, (item, fname, off, ln) in enumerate(locators, start=1):
            if self._cancelled():
                self._write_manifest(
                    manifest_path, isbn, STATUS_PARTIAL,
                    self._final_sources(verified, failed, cover_unavailable.values()), edition_key)
                return OUTCOME_CANCELLED
            locator = f"marc:{item}/{fname}:{off}:{ln}"
            if locator in verified:
                continue  # already verified on disk; do not re-download
            name = f"marc_{n}_{_safe(item)}_{_safe(off)}.mrc"
            try:
                data = self._get_marc(item, fname, off, ln)
                digest = self._atomic_write(os.path.join(target, name), data)
                verified[locator] = {
                    "file": name, "locator": locator, "sha256": digest,
                    "fetched_at": self._now(),
                }
            except (OLUnavailable, ValueError) as exc:
                self.log.debug("MARC %s/%s@%s unavailable: %s", item, fname, off, exc)
                failed.append({"locator": locator, "error": str(exc)})

        cover_failed = False
        if cover_id is not None and active_cover not in verified \
                and active_cover not in cover_unavailable:
            if self._cancelled():
                self._write_manifest(
                    manifest_path, isbn, STATUS_PARTIAL,
                    self._final_sources(verified, failed, cover_unavailable.values()), edition_key)
                return OUTCOME_CANCELLED
            try:
                cover_data = self._get_cover(cover_id)
                if cover_data is not None and not is_image_bytes(cover_data):
                    raise ValueError("cover is not an image")
            except (OLUnavailable, ValueError) as exc:
                if self._cancelled():
                    self._write_manifest(
                        manifest_path, isbn, STATUS_PARTIAL,
                        self._final_sources(verified, failed, cover_unavailable.values()),
                        edition_key)
                    return OUTCOME_CANCELLED
                self.log.debug("Cover %s unavailable: %s", cover_id, exc)
                cover_failed = True
            else:
                if cover_data is None:
                    cover_unavailable[active_cover] = {
                        "locator": active_cover,
                        "available": False,
                        "fetched_at": self._now(),
                    }
                else:
                    cover_digest = self._atomic_write(
                        os.path.join(target, "cover.jpg"), cover_data)
                    verified[active_cover] = {
                        "file": "cover.jpg", "locator": active_cover,
                        "sha256": cover_digest, "fetched_at": self._now(),
                    }

        if self._cancelled():
            self._write_manifest(
                manifest_path, isbn, STATUS_PARTIAL,
                self._final_sources(verified, failed, cover_unavailable.values()), edition_key)
            return OUTCOME_CANCELLED

        if authors_failed or failed or cover_failed:
            status = STATUS_PARTIAL
        elif not locators:
            status = STATUS_NO_MARC
        else:
            status = STATUS_COMPLETE
        self._write_manifest(
            manifest_path, isbn, status,
            self._final_sources(verified, failed, cover_unavailable.values()), edition_key)
        return OUTCOME_SAVED

    def _archive_is_final(self, manifest, target, verified, cover_unavailable,
                          edition, isbn):
        if not manifest or manifest.get("isbn") != isbn:
            return False
        status = manifest.get("status")
        if status == STATUS_NO_MARC and edition is not None and marc_locators(edition):
            status = None
        if status not in (STATUS_COMPLETE, STATUS_NO_MARC):
            return False
        if not os.path.isfile(os.path.join(target, "authors.json")):
            return False
        cover_id = edition_cover_id(edition)
        if cover_id is not None:
            locator = f"cover:{cover_id}"
            if locator in verified:
                return True
            marker = cover_unavailable.get(locator)
            return bool(marker and marker.get("available") is False)
        return True

    # -- network (rate-limited, backed off) --------------------------------

    def _get_edition(self, isbn):
        return call_with_retries(
            lambda: fetch_edition(isbn), attempts=BACKGROUND_ATTEMPTS,
            max_delay=BACKGROUND_MAX_DELAY, sleep=self._backoff,
            cancelled=self._cancelled,
        )

    def _get_author(self, key):
        return call_with_retries(
            lambda: fetch_author(key), attempts=BACKGROUND_ATTEMPTS,
            max_delay=BACKGROUND_MAX_DELAY, sleep=self._backoff,
            cancelled=self._cancelled,
        )

    def _resolve_authors(self, edition):
        """Resolve each structured author key; return (entries, failed, cancelled)."""
        entries = []
        failed = False
        for entry in edition.get("authors") or []:
            if self._cancelled():
                return entries, failed, True
            if not isinstance(entry, dict) or not entry.get("key"):
                continue
            key = entry["key"]
            try:
                name = self._get_author(key)
            except (OLUnavailable, ValueError) as exc:
                self.log.debug("Author %s unavailable: %s", key, exc)
                if self._cancelled():
                    return entries, True, True
                failed = True
                continue
            if name:
                entries.append({"key": key, "name": name})
            else:
                failed = True
        if self._cancelled():
            return entries, failed, True
        return entries, failed, False

    def _get_cover(self, cover_id):
        return call_with_retries(
            lambda: fetch_cover(cover_id), attempts=BACKGROUND_ATTEMPTS,
            max_delay=BACKGROUND_MAX_DELAY, sleep=self._backoff,
            cancelled=self._cancelled,
        )

    def _get_marc(self, item, fname, off, ln):
        return call_with_retries(
            lambda: fetch_marc(item, fname, off, ln),
            attempts=BACKGROUND_ATTEMPTS, max_delay=BACKGROUND_MAX_DELAY,
            sleep=self._backoff, cancelled=self._cancelled,
        )

    def _backoff(self, delay):
        """Sleep in small slices so a cancel is noticed promptly."""
        end = time.monotonic() + min(delay, BACKGROUND_MAX_DELAY)
        while time.monotonic() < end:
            if self._cancelled():
                return
            time.sleep(min(0.2, end - time.monotonic()))

    # -- outcome -----------------------------------------------------------

    def _log_outcome(self, isbn, outcome):
        """Log the one summary line for this run, at the agreed level."""
        message = "Open Library save for book %s (%s): %s"
        isbn = isbn or "-"
        if outcome.startswith("unavailable:"):
            self.log.warning(message, self.book_id, isbn, outcome)
        elif outcome in (OUTCOME_SKIPPED_COMPLETE, OUTCOME_NO_ISBN, OUTCOME_DISABLED):
            self.log.debug(message, self.book_id, isbn, outcome)
        else:
            # saved, not_found and cancelled are ordinary, visible outcomes.
            self.log.info(message, self.book_id, isbn, outcome)

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _read_manifest(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    @staticmethod
    def _locators_from(sources):
        """Recover locators from a manifest when the edition JSON is gone."""
        out = []
        for s in sources:
            parsed = parse_locator(s.get("locator", ""))
            if parsed:
                out.append(parsed)
        return out

    @staticmethod
    def _edition_key(edition):
        # The edition JSON always carries ``key``; a work key is not an edition
        # key and must not be stored as one.
        return edition.get("key")

    @staticmethod
    def _load_edition(path):
        """Load a previously saved edition.json, or None."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    @staticmethod
    def _verify_file(target, filename, sha256):
        """True only when ``filename`` exists and its SHA-256 matches."""
        if not filename or not sha256:
            return False
        try:
            with open(os.path.join(target, filename), "rb") as f:
                data = f.read()
            return hashlib.sha256(data).hexdigest() == sha256
        except OSError:
            return False

    @staticmethod
    def _final_sources(verified, failed, extras=()):
        """Manifest source list: verified entries, failed locators and markers."""
        return list(verified.values()) + list(failed) + list(extras)

    def _write_manifest(self, path, isbn, status, sources, edition_key):
        """Write the manifest best-effort.

        A failure to write the manifest must not obscure the original network
        error that led here, so it is logged and swallowed.
        """
        payload = {
            "isbn": isbn,
            "edition_key": edition_key,
            "status": status,
            "sources": sources,
            "updated_at": self._now(),
        }
        try:
            self._atomic_write(path, self._dumps(payload).encode("utf-8"))
        except OSError as exc:
            self.log.warning("Failed to write Open Library manifest %s: %s", path, exc)

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _dumps(obj):
        return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)

    @staticmethod
    def _atomic_write(path, data):
        """Write ``data`` to ``path`` atomically; return its SHA-256."""
        tmp = f"{path}.tmp-{os.getpid()}-{threading.get_ident()}"
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return hashlib.sha256(data).hexdigest()
