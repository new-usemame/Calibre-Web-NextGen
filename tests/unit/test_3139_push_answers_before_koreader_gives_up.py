# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The first push of a book answers while its files are still being read.

KOReader's plugin reports a failed sync when the server is silent for two
seconds. On a small server with the library on a network drive, reading the
EPUB and the KEPUB took longer, so the reader saw an error although the place
was saved (#3139).
"""

import threading
from importlib import import_module

import pytest

from cps.services import kobo_first_offer
from tests.unit.share_place_span_world import (  # noqa: F401  (fixture)
    after_now, span_location, span_rows, sw,
)

pytestmark = pytest.mark.unit

# The package re-exports its blueprint under the module's name.
kosync = import_module("cps.progress_syncing.protocols.kosync")
PLUGIN_GIVES_UP_AFTER = 2
SERVER_WAITS = kosync.SPAN_WAIT_SECONDS
PLACE = span_rows()[300]
EXACT = span_location(PLACE["source"], PLACE["span"])


@pytest.fixture
def slow_files(sw, monkeypatch):
    """Reading a book's files takes until ``finish`` is called."""
    monkeypatch.setattr(kosync, "SPAN_WAIT_SECONDS", SERVER_WAITS)
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    monkeypatch.setattr(kobo_first_offer, "_tried", {})
    monkeypatch.setattr(kobo_first_offer, "_late", set())
    parallel = import_module("cps.services.parallel")
    monkeypatch.setattr(parallel, "_OFFLOAD_POOL", None)  # owned by this test's thread
    alignment = import_module("cps.services.kepub_alignment")
    convert, may_finish, done = alignment.xpointer_to_span, threading.Event(), threading.Event()

    def slow(*args):
        may_finish.wait(timeout=30)
        try:
            return convert(*args)
        finally:
            done.set()

    monkeypatch.setattr(alignment, "xpointer_to_span", slow)

    def finish():
        may_finish.set()
        assert done.wait(timeout=10)

    finish.still_reading = lambda: not done.is_set()
    yield finish
    may_finish.set()


def test_a_slow_first_push_answers_in_time_and_the_kobo_still_gets_the_exact_place(sw, slow_files):
    sw.koreader("koreader-1", "KOReader", checked=True)
    kobo = sw.kobo_device("Kobo", checked=True)
    sw.download(kobo)
    sw.settle(kobo)

    # Not timed here: on a busy machine the rest of the push is slow by itself.
    assert SERVER_WAITS < PLUGIN_GIVES_UP_AFTER
    sw.push(PLACE["xpointer"], 40)
    assert slow_files.still_reading()
    assert sw.pull() == (40, PLACE["xpointer"])

    slow_files()
    assert sw.synced_location(kobo) == EXACT


def test_a_newer_place_is_not_replaced_by_the_late_one(sw, slow_files):
    sw.koreader("koreader-1", "KOReader", checked=True)
    kobo = sw.kobo_device("Kobo", checked=True)
    sw.download(kobo)
    sw.settle(kobo)
    newer = span_rows()[-1]

    sw.push(PLACE["xpointer"], 40)
    slow_files()
    sw.push(newer["xpointer"], 70, client_at=after_now(5))
    assert sw.synced_location(kobo) == span_location(newer["source"], newer["span"])


def test_a_reader_without_the_plugin_is_answered_in_time_too(sw, slow_files):
    kobo = sw.kobo_device("Kobo", checked=True)
    sw.download(kobo)
    sw.settle(kobo)

    sw.push(PLACE["xpointer"], 40, identified=False)
    assert slow_files.still_reading()

    slow_files()
    assert sw.synced_location(kobo) == EXACT
