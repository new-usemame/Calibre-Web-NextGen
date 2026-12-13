# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A Kobo opens a new book at the shared place after one sync.

Nickel opens a first download at the place its ``NewEntitlement`` carried and
does not ask for the state before opening it. The place used to be sent only
once the download was proven, so it arrived one sync later: on a Clara BW the
book opened on page one.
"""

import os
import shutil
from datetime import timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from cps import db, helper, kobo, ub
from cps.services import kobo_first_offer
from tests.unit.koreader_library_world import LibraryWorld
from tests.unit.share_place_span_world import (  # noqa: F401  (fixture)
    after_now, location_of, span_location, span_rows, sw,
)

pytestmark = pytest.mark.unit

PLACE = span_rows()[300]
EXACT = span_location(PLACE["source"], PLACE["span"])


@pytest.fixture(autouse=True)
def real_locks_and_gates(monkeypatch):
    monkeypatch.setattr(LibraryWorld, "on_disk", True)
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    monkeypatch.setattr(kobo_first_offer, "_tried", {})
    monkeypatch.setattr(kobo_first_offer, "_late", set())


@pytest.fixture
def world(real_locks_and_gates, sw):
    sw.koreader_device = sw.koreader("koreader-1", "KOReader", checked=True)
    sw.kobo = sw.kobo_device("Kobo", checked=True)
    return sw


def _offered_location(response):
    offers = [item["NewEntitlement"] for item in response.get_json() if "NewEntitlement" in item]
    assert len(offers) == 1, response.get_json()
    return location_of((offers[0].get("ReadingState") or {}).get("CurrentBookmark"))


def _convert_with(monkeypatch, world, tmp_path, *, error=None):
    """The library has only the EPUB; a conversion restores the KEPUB."""
    saved = shutil.move(world.kepub, str(tmp_path / "saved.kepub.epub"))
    kepub_row = world.session.query(db.Data).filter_by(book=world.book.id, format="KEPUB").one()
    name = kepub_row.name
    world.session.delete(kepub_row)
    world.session.commit()
    calls = []

    def convert(book_id, _path, old, new, _user, *, blocking, timeout, **_kw):
        calls.append((book_id, old, new, blocking, timeout))
        # This takes seconds. Another reader must be able to save meanwhile.
        with Session(world.engine) as other:
            other.execute(text("PRAGMA busy_timeout=0"))
            other.execute(text("UPDATE kobo_reading_state SET priority_timestamp = NULL"))
            other.rollback()
        if error:
            return error
        shutil.copyfile(saved, world.kepub)
        stamp = after_now(-30).replace(tzinfo=timezone.utc).timestamp()
        os.utime(world.kepub, (stamp, stamp))
        # The conversion worker has its own session, as here.
        with Session(world.engine) as worker:
            worker.add(db.Data(book_id, "KEPUB", os.path.getsize(saved), name))
            worker.commit()
        return None

    monkeypatch.setattr(helper, "convert_book_format", convert)
    monkeypatch.setattr(helper.config, "config_kepubifypath", "/usr/bin/kepubify", raising=False)
    monkeypatch.setattr(helper.config, "config_kobo_prefer_kepub", True, raising=False)
    return calls


@pytest.mark.parametrize("plugin", [True, False], ids=["cwng-plugin", "stock-koreader"])
def test_the_first_offer_carries_a_place_saved_before_the_kepub_existed(
        monkeypatch, world, tmp_path, plugin):
    calls = _convert_with(monkeypatch, world, tmp_path)
    world.push(PLACE["xpointer"], 40, identified=plugin,
               raw_id="koreader-1" if plugin else "stock-koreader")

    assert _offered_location(world.sync(world.kobo)) == EXACT
    assert [call[:4] for call in calls] == [(world.book.id, "EPUB", "KEPUB", True)]
    assert 0 < calls[0][4] <= kobo_first_offer.PREPARE_SECONDS


def test_a_lost_first_offer_is_sent_again_with_its_place(world):
    world.push(PLACE["xpointer"], 40)
    first = world.sync(world.kobo)
    assert _offered_location(first) == EXACT

    # The Kobo never got the reply, so it asks again with the token it had.
    world.forget_token(world.kobo)
    assert _offered_location(world.sync(world.kobo)) == EXACT


def test_a_failed_conversion_still_offers_the_book(monkeypatch, world, tmp_path):
    calls = _convert_with(monkeypatch, world, tmp_path, error="kepubify: bad file")
    world.push(PLACE["xpointer"], 40)

    assert _offered_location(world.sync(world.kobo)) is None
    # Nor does it hold up the sync of every other Kobo from now on.
    assert _offered_location(world.sync(world.kobo_device("Second", checked=True))) is None
    assert len(calls) == 1


def test_a_sync_that_runs_out_of_time_does_not_give_up_on_the_book(
        monkeypatch, world, tmp_path):
    calls = _convert_with(monkeypatch, world, tmp_path)
    world.push(PLACE["xpointer"], 40)
    with monkeypatch.context() as late:
        late.setattr(kobo_first_offer, "PREPARE_SECONDS", 0)
        # The first makes the KEPUB; the second finds it, but has no time either.
        assert _offered_location(world.sync(world.kobo)) is None
        assert _offered_location(
            world.sync(world.kobo_device("Second", checked=True))) is None

    assert _offered_location(world.sync(world.kobo_device("Third", checked=True))) == EXACT
    assert calls


def test_only_books_this_kobo_will_hold_get_a_kepub(monkeypatch, world, tmp_path):
    calls = _convert_with(monkeypatch, world, tmp_path)
    world.push(PLACE["xpointer"], 40)
    kobo.calibre_db.common_filters = lambda **_k: db.Books.id != world.book.id
    monkeypatch.setattr(world.cdb, "common_filters", kobo.calibre_db.common_filters)

    world.sync(world.kobo)
    assert calls == []


def test_a_book_sent_to_the_kobo_later_opens_at_its_older_place(world):
    """Read in KOReader first, sent to the Kobo after its syncs had already
    gone past that reading: no later page would carry the place."""
    world.push(PLACE["xpointer"], 40, client_at=after_now(-60))
    earlier = world.kobo_device("Kobo without the book", checked=True)
    world.settle(earlier)
    token = world.sync(earlier).headers[world.token_header]
    world.book.last_modified = after_now(60).replace(tzinfo=timezone.utc)
    world.session.commit()

    assert _offered_location(world.sync(world.kobo, token=token)) == EXACT


def test_a_kobo_holding_another_download_is_not_sent_the_span(world):
    """This Kobo downloaded a KEPUB the library has since replaced."""
    world.push(PLACE["xpointer"], 40)
    world.download(world.kobo, at=world.kepub_written() - timedelta(minutes=5))

    assert _offered_location(world.sync(world.kobo)) is None


def test_a_kobo_that_syncs_regularly_gets_a_new_book_at_its_place(
        monkeypatch, world, tmp_path):
    """Its sync first acknowledges the previous page, so app.db is already
    being written when the new book comes up for offer."""
    show_all = kobo.calibre_db.common_filters
    kobo.calibre_db.common_filters = lambda **_k: db.Books.id != world.book.id
    world.add_book(world.book.id + 1, "Held", formats=("EPUB", "KEPUB"))
    assert world.sync(world.kobo).get_json()

    calls = _convert_with(monkeypatch, world, tmp_path)
    world.push(PLACE["xpointer"], 40)
    world.book.timestamp = world.book.last_modified = after_now(30).replace(tzinfo=timezone.utc)
    world.session.commit()
    kobo.calibre_db.common_filters = show_all

    assert _offered_location(world.sync(world.kobo)) == EXACT
    assert len(calls) == 1
    # The page before it stays acknowledged: "Held" is not offered again.
    assert not [item for item in world.sync(world.kobo).get_json() if "NewEntitlement" in item]


def test_a_download_waits_for_the_conversion_the_sync_started(monkeypatch, world):
    """The sync gave up waiting; a second job would write the KEPUB again
    after the Kobo had already fetched the first one."""
    queued = []
    worker = SimpleNamespace(tasks=queued)
    monkeypatch.setattr(helper.WorkerThread, "get_instance", lambda: worker)
    monkeypatch.setattr(helper.WorkerThread, "add",
                        lambda _user, task: queued.append(SimpleNamespace(task=task)))
    monkeypatch.setattr(helper, "url_for", lambda *_a, **_k: "/book/1")

    def ask():
        with world.app.test_request_context("/"):
            return helper.convert_book_format(world.book.id, str(world.root), "EPUB", "KEPUB",
                                              None, blocking=True, timeout=0.05)

    assert ask() and ask()  # both time out: nothing runs the job
    assert len(queued) == 1
    queued[0].task.stat = helper.STAT_FINISH_SUCCESS
    queued[0].task.done_event.set()
    ask()
    assert len(queued) == 2  # a finished job is not waited for again


@pytest.mark.parametrize("finished_on", ["web", "kobo"])
def test_a_finished_book_sent_to_the_kobo_later_arrives_finished(world, finished_on):
    """Marked read before the Kobo had the book, and before its last sync:
    no later page would carry the mark (#2144)."""
    if finished_on == "web":
        read = ub.ReadBook(user_id=world.reader.id, book_id=world.book.id,
                           read_status=ub.ReadBook.STATUS_FINISHED)
        state = ub.KoboReadingState(user_id=world.reader.id, book_id=world.book.id)
        state.current_bookmark = ub.KoboBookmark()
        state.statistics = ub.KoboStatistics()
        read.kobo_reading_state = state
        world.session.add(read)
        world.session.commit()
    else:
        world.put(world.kobo, None, None, 100, after_now(-60), status="Finished")
    earlier = world.kobo_device("Kobo without the book", checked=True)
    world.settle(earlier)
    token = world.sync(earlier).headers[world.token_header]
    world.book.last_modified = after_now(60).replace(tzinfo=timezone.utc)
    world.session.commit()

    second = world.kobo_device("Second", checked=True)
    offers = [item["NewEntitlement"] for item in world.sync(second, token=token).get_json()
              if "NewEntitlement" in item]
    assert len(offers) == 1
    assert (offers[0].get("ReadingState") or {}).get("StatusInfo", {}).get("Status") == "Finished"
