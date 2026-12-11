# SPDX-License-Identifier: GPL-3.0-or-later
"""A second KOSync request can finish while the first reads its EPUB from disk."""

from importlib import import_module

import gevent
from gevent.event import Event
import pytest

from tests.unit.share_place_span_world import (
    after_now, location_of, span_location, span_rows,
    sw,  # noqa: F401
)

pytestmark = pytest.mark.unit


@pytest.fixture
def parallel():
    # Resolve the same module as koreader_span after collection can replace it.
    return import_module("cps.services.parallel")


@pytest.mark.parametrize("newer_push_is_shared", [False, True])
def test_shared_push_survives_another_request_during_span_conversion(
    sw, monkeypatch, newer_push_is_shared, parallel
):
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    sw.koreader("koreader-1", "KOReader", checked=True)
    sw.koreader("other", "Other KOReader", checked=newer_push_is_shared)
    kobo = sw.kobo_device("Kobo", checked=True)
    sw.download(kobo)
    row = span_rows()[300]

    reading_book = Event()
    resume_read = Event()
    run_blocking = parallel.run_blocking

    def slow_book_read(convert):
        reading_book.set()
        assert resume_read.wait(timeout=5)
        return run_blocking(convert)

    monkeypatch.setattr(parallel, "run_blocking", slow_book_read)
    shared_push = gevent.spawn(sw.push, row["xpointer"], 40)
    try:
        assert reading_book.wait(timeout=5)
        sw.push("12", 70, raw_id="other", name="Other KOReader", client_at=after_now(4))
    finally:
        resume_read.set()
        shared_push.join(timeout=5)

    shared_push.get(timeout=1)
    assert sw.pull(raw_id="other", name="Other KOReader") == (70, "12")
    if newer_push_is_shared:
        assert sw.pull() == (70, "12")
    else:
        assert sw.pull() == (40, row["xpointer"])
        assert location_of(sw.get(kobo)["CurrentBookmark"]) == span_location(row["source"], row["span"])


def test_switching_off_sharing_during_conversion_keeps_the_new_place_private(
    sw, monkeypatch, parallel
):
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    reader = sw.koreader("koreader-1", "KOReader", checked=True)
    sw.push("10", 30)
    kobo = sw.kobo_device("Kobo", checked=True)
    sw.download(kobo)
    row = span_rows()[300]
    run_blocking = parallel.run_blocking

    def switch_off_sharing(convert):
        sw.share(reader, False)
        return run_blocking(convert)

    monkeypatch.setattr(parallel, "run_blocking", switch_off_sharing)
    sw.push(row["xpointer"], 40, client_at=after_now(4))

    assert sw.pull() == (40, row["xpointer"])
    assert sw.pull(raw_id="observer", name="Observer") == (30, "10")
    assert location_of(sw.get(kobo).get("CurrentBookmark")) is None
