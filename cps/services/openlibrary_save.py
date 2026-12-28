# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Single entry point for queueing the Open Library search-data save.

Both the ingest auto-fetch (``cps.metadata_helper``) and the manual metadata
apply (``cps.editbooks.edit_book_param``) call :func:`queue_save_search_data`,
so the two call sites cannot drift. The search route calls it too, under an
edit-role check.

Queueing is best-effort: a failure here must never undo a metadata apply that
has already committed. A single user action can reach this function several
times (once per changed field in the SPA editor, plus the search route), so a
book that is already *pending* is not queued again. Once the task starts, a new
request may queue again because the ISBN may have changed meanwhile. The task
is hidden from the Tasks page; it is maintenance work, not a user job.
"""

import threading
import time

from cps import config, logger

log = logger.create()

_PENDING = {}                  # book_id -> monotonic time queued
_PENDING_LOCK = threading.Lock()
_PENDING_TTL = 600.0           # a task that never starts must not block forever


def save_data_enabled():
    """Whether the admin opted in to writing Open Library data with books."""
    return bool(getattr(config, "config_openlibrary_save_data", False))


def queue_save_search_data(book_id):
    """Queue the Open Library search-data save for ``book_id``, once.

    The save is keyed on the book's own ISBN, so it runs whichever provider
    supplied the metadata. Never raises.
    """
    if book_id is None or not save_data_enabled():
        return
    now = time.monotonic()
    with _PENDING_LOCK:
        queued_at = _PENDING.get(book_id)
        if queued_at is not None and now - queued_at < _PENDING_TTL:
            log.debug("Open Library save already queued for book %s", book_id)
            return
        _PENDING[book_id] = now
    try:
        from cps.services.worker import WorkerThread
        from cps.tasks.openlibrary_savesearch import TaskSaveOpenLibrarySearch
        WorkerThread.add(None, TaskSaveOpenLibrarySearch(book_id=book_id), hidden=True)
        log.info("Queued Open Library search-data save for book %s", book_id)
    except Exception as e:  # noqa: BLE001 — saving is best-effort
        forget_pending(book_id)
        log.warning("Could not queue Open Library search-data save for book %s: %s",
                    book_id, e)


def forget_pending(book_id):
    """Let a later request queue the book again (called when the task starts)."""
    with _PENDING_LOCK:
        _PENDING.pop(book_id, None)
