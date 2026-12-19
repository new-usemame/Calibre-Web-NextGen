# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A KOReader place shared before the library had a KEPUB reaches a Kobo exactly.

CWNG converts a KOReader XPointer to a Kobo span only when the report
arrives, and the conversion needs the library KEPUB. A KEPUB made later,
for example on the first Kobo download, left the shared place with a
percentage and no Location, so the Kobo was sent no place at all. A proven
download now converts the waiting report against the KEPUB it delivered.
"""

import os
import shutil
from datetime import timezone

import pytest

from cps import ub
from tests.unit.share_place_span_world import (  # noqa: F401  (fixture)
    after_now, location_of, span_location, span_rows, sw,
)
from tests.unit.test_share_place_kobo_download_proof import _download as _serve

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def gates_enforced(monkeypatch):
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")


@pytest.fixture
def no_kepub(sw, tmp_path):
    """The library holds only the EPUB until the Kobo first downloads it."""
    sw.koreader_device = sw.koreader("koreader-1", "KOReader", checked=True)
    sw.checked = sw.kobo_device("Kobo Checked", checked=True)
    sw.saved_kepub = str(tmp_path / "saved.kepub.epub")
    shutil.move(sw.kepub, sw.saved_kepub)

    def convert_on_download():
        shutil.copyfile(sw.saved_kepub, sw.kepub)
        # The conversion writes a new file, so its identity is new as well.
        stamp = after_now(-30).replace(tzinfo=timezone.utc).timestamp()
        os.utime(sw.kepub, (stamp, stamp))
    sw.convert_on_download = convert_on_download
    return sw


def _download(monkeypatch, sw):
    """Serve the download, then wait for its completion work to end.

    The conversion runs off the hub, so the server greenlet yields after the
    Kobo has read the last byte. Wait for it before the next sync."""
    import gevent.event
    from cps.services import kobo_post_download_restore
    done = gevent.event.Event()
    resend = kobo_post_download_restore._re_send_shared_place

    def tracked(*args, **kwargs):
        try:
            return resend(*args, **kwargs)
        finally:
            done.set()
    monkeypatch.setattr(kobo_post_download_restore, "_re_send_shared_place", tracked)
    served = _serve(monkeypatch, sw)
    assert done.wait(5), "the download completion did not run"
    sw.session.expire_all()
    return served


def _shared_bookmark(sw):
    return (sw.session.query(ub.KoboBookmark)
            .join(ub.KoboReadingState,
                  ub.KoboBookmark.kobo_reading_state_id == ub.KoboReadingState.id)
            .filter(ub.KoboReadingState.user_id == sw.reader.id,
                    ub.KoboReadingState.book_id == sw.book.id)
            .one())


def test_a_place_shared_before_the_kepub_existed_reaches_the_kobo_exactly(
        monkeypatch, no_kepub):
    sw = no_kepub
    late = span_rows()[300]
    sw.push(late["xpointer"], 40)
    before = _shared_bookmark(sw)
    assert before.location_value is None
    clocks = before.last_modified, before.server_modified_at
    sw.settle(sw.checked)

    sw.convert_on_download()
    served = _download(monkeypatch, sw)
    assert served.status == 200 and served.complete

    after = _shared_bookmark(sw)
    assert (after.last_modified, after.server_modified_at) == clocks
    assert sw.synced_location(sw.checked) == span_location(late["source"], late["span"])


def _restamp_bookmark(sw, delta):
    """Move the bookmark receipt only, as an older build stamped it."""
    from sqlalchemy import update
    bookmark = _shared_bookmark(sw)
    table = ub.KoboBookmark.__table__
    sw.session.execute(update(table).where(table.c.id == bookmark.id).values(
        server_modified_at=bookmark.server_modified_at + delta,
        last_modified=bookmark.last_modified))
    sw.session.commit()
    sw.session.expire_all()


def test_a_place_with_unmatched_old_receipts_stays_until_a_fresh_report(monkeypatch, no_kepub):
    """An old receipt mismatch leaves the bookmark intact. A fresh report with
    a matching receipt allows the Kobo to resume at the exact location."""
    from datetime import timedelta

    sw = no_kepub
    late = span_rows()[300]
    sw.push(late["xpointer"], 40)
    _restamp_bookmark(sw, timedelta(milliseconds=250))
    before = _shared_bookmark(sw)
    clocks = before.last_modified, before.server_modified_at
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.last_modified, after.server_modified_at) == clocks
    assert after.progress_percent == 40
    assert after.location_value is None

    fresh = span_rows()[301]
    sw.push(fresh["xpointer"], 41, client_at=after_now(5))
    assert sw.synced_location(sw.checked) == span_location(fresh["source"], fresh["span"])


def test_the_newest_waiting_report_is_the_one_converted(monkeypatch, no_kepub):
    """Two readers shared a place before the KEPUB existed. The Kobo gets the
    newer one, never the older report of the other reader."""
    sw = no_kepub
    early, late = span_rows()[5], span_rows()[300]
    sw.push(late["xpointer"], 40)
    sw.koreader("koreader-2", "KOReader 2", checked=True)
    sw.push(early["xpointer"], 3, raw_id="koreader-2", name="KOReader 2",
            client_at=after_now(30))
    assert _shared_bookmark(sw).progress_percent == 3
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    assert sw.synced_location(sw.checked) == span_location(early["source"], early["span"])


def test_a_report_that_is_no_longer_the_shared_place_is_not_converted(
        monkeypatch, no_kepub):
    """A Kobo wrote a newer place after the KOReader report. The download must
    not turn the shared place back into the older KOReader place."""
    sw = no_kepub
    late, own = span_rows()[300], span_rows()[5]
    sw.push(late["xpointer"], 40)
    other = sw.kobo_device("Kobo Other", checked=True)
    sw.put(other, own["source"], own["span"], 5, after_now(60))
    before = _shared_bookmark(sw)
    kept = (before.progress_percent, before.location_value, before.server_modified_at)
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.progress_percent, after.location_value, after.server_modified_at) == kept


def test_a_kobo_span_at_the_same_percentage_is_not_replaced(monkeypatch, no_kepub):
    """A Kobo saved its own span at the same percentage as the KOReader
    report. The percentages match, but the Kobo owns the shared place now, so
    the download must not bring the older KOReader span back."""
    sw = no_kepub
    late, own = span_rows()[300], span_rows()[5]
    sw.push(late["xpointer"], 40)
    other = sw.kobo_device("Kobo Other", checked=True)
    sw.put(other, own["source"], own["span"], 40, after_now(60))
    before = _shared_bookmark(sw)
    kept = (before.progress_percent, before.location_value, before.server_modified_at,
            before.shared_from_koreader)
    assert kept[0] == 40 and kept[1] is not None and not kept[3]
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.progress_percent, after.location_value, after.server_modified_at,
            after.shared_from_koreader) == kept


def test_a_place_with_a_matching_span_is_left_alone(monkeypatch, sw):
    """With the KEPUB present at the push the span is already exact."""
    sw.koreader_device = sw.koreader("koreader-1", "KOReader", checked=True)
    sw.checked = sw.kobo_device("Kobo Checked", checked=True)
    late = span_rows()[300]
    sw.push(late["xpointer"], 40)
    before = _shared_bookmark(sw)
    stamp = (before.server_modified_at, before.span_kepub_identity)
    sw.settle(sw.checked)

    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.server_modified_at, after.span_kepub_identity) == stamp
    assert sw.synced_location(sw.checked) == span_location(late["source"], late["span"])

def test_private_place_cannot_supply_a_missing_shared_span(monkeypatch, no_kepub):
    sw = no_kepub
    public, private = span_rows()[300], span_rows()[5]
    sw.push(public["xpointer"], 40, client_at=after_now(-60))
    sw.koreader("private", "Private reader", checked=False)
    sw.push(private["xpointer"], 40, raw_id="private", name="Private reader",
            client_at=after_now(-30))

    writer = sw.kobo_device("Other Kobo", checked=True)
    sw.put(writer, None, None, 40, after_now())
    before = _shared_bookmark(sw)
    assert before.shared_from_koreader and before.location_value is None
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)
    assert _shared_bookmark(sw).location_value is None


def test_later_received_older_report_cannot_hide_the_winner(monkeypatch, no_kepub):
    sw = no_kepub
    public, older = span_rows()[300], span_rows()[5]
    sw.push(public["xpointer"], 40, client_at=after_now())
    sw.koreader("older", "Other reader", checked=True)
    sw.push(older["xpointer"], 40, raw_id="older", name="Other reader",
            client_at=after_now(-60))
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)
    assert sw.synced_location(sw.checked) == span_location(public["source"], public["span"])


def test_an_opt_out_during_conversion_stops_the_update(monkeypatch, no_kepub):
    from cps.services import kobo_place_gate
    sw = no_kepub
    public = span_rows()[300]
    sw.push(public["xpointer"], 40)
    sw.settle(sw.checked)
    convert = kobo_place_gate.koreader_span

    def convert_then_opt_out(*args):
        converted = convert(*args)
        sw.share(sw.koreader_device, False)
        return converted

    monkeypatch.setattr(kobo_place_gate, "koreader_span", convert_then_opt_out)
    sw.convert_on_download()
    _download(monkeypatch, sw)
    assert _shared_bookmark(sw).location_value is None


def test_another_journal_entry_with_the_same_receipt_is_not_the_winner(monkeypatch, no_kepub):
    sw = no_kepub
    public, private = span_rows()[300], span_rows()[5]
    sw.push(public["xpointer"], 40, client_at=after_now())
    private_reader = sw.koreader("private", "Private reader", checked=False)
    sw.push(private["xpointer"], 40, raw_id="private", name="Private reader")
    # Simulate a server receipt shared by two workers at clock resolution.
    private_report = sw.session.query(ub.DeviceReadingPosition).filter_by(
        device_id=private_reader.id, book_id=sw.book.id).one()
    private_report.server_modified_at = _shared_bookmark(sw).server_modified_at
    sw.session.commit()
    sw.share(sw.koreader_device, False)
    sw.share(private_reader, True)
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)
    assert _shared_bookmark(sw).location_value is None


def test_first_state_request_gets_the_place_while_download_completion_finishes(monkeypatch, no_kepub):
    """A Kobo can ask for state before the download worker finishes."""
    world = no_kepub
    row = span_rows()[300]
    world.push(row["xpointer"], 40)
    world.settle(world.checked)
    world.convert_on_download()

    from gevent.event import Event
    from cps.services import kobo_post_download_restore

    converting = Event()
    resume = Event()
    complete = Event()
    resend = kobo_post_download_restore._re_send_shared_place

    def pause_conversion(*args, **kwargs):
        try:
            converting.set()
            assert resume.wait(5)
            return resend(*args, **kwargs)
        finally:
            complete.set()

    monkeypatch.setattr(kobo_post_download_restore, "_re_send_shared_place", pause_conversion)
    served = _serve(monkeypatch, world)
    assert served.status == 200 and served.complete
    try:
        assert converting.wait(5)
        state = world.get(world.checked)
        first_location = location_of(state.get("CurrentBookmark"))
    finally:
        resume.set()
        assert complete.wait(5)
    later_location = world.synced_location(world.checked)
    expected = span_location(row["source"], row["span"])
    assert first_location == expected
    assert later_location == expected


def test_preparing_the_shared_place_does_not_prove_an_interrupted_download(
        monkeypatch, no_kepub):
    world = no_kepub
    row = span_rows()[300]
    world.push(row["xpointer"], 40)
    world.settle(world.checked)
    world.convert_on_download()

    served = _serve(monkeypatch, world, broken=True)

    assert not served.complete
    assert _shared_bookmark(world).location_value == row["span"]
    assert location_of(world.get(world.checked).get("CurrentBookmark")) is None


@pytest.mark.parametrize("later_private_report", [False, True])
def test_a_later_kobo_report_with_the_same_clock_cannot_borrow_the_koreader_span(
        monkeypatch, no_kepub, later_private_report):
    """The bookmark and KOSync carrier can diverge if the mirror write fails."""
    from cps.services import kosync_place

    sw = no_kepub
    late = span_rows()[300]
    client_clock = after_now(-30).replace(microsecond=0)
    sw.push(late["xpointer"], 40, client_at=client_clock)
    first_receipt = _shared_bookmark(sw).server_modified_at

    def fail_mirror(*_args, **_kwargs):
        raise RuntimeError("test: Kobo mirror unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(kosync_place, "latest_write", fail_mirror)
        sw.put(sw.checked, None, None, 40, client_clock)

    newer = _shared_bookmark(sw)
    assert newer.server_modified_at > first_receipt
    assert newer.location_value is None
    if later_private_report:
        # The journal retains only the last position. A private write can
        # replace the receipt of the report that really updated the bookmark.
        sw.share(sw.checked, False)
        sw.put(sw.checked, None, None, 51, after_now(-10))
        sw.checked = sw.kobo_device("Other Kobo", checked=True)
    sw.convert_on_download()
    _download(monkeypatch, sw)

    assert _shared_bookmark(sw).location_value is None


# KOReader's built-in sync and other KOSync apps send no CWNG device header.
APP = dict(identified=False, raw_id="stock-koreader", name="KOReader")


def test_a_headerless_place_shared_before_the_kepub_existed_reaches_the_kobo_exactly(
        monkeypatch, no_kepub):
    sw = no_kepub
    late = span_rows()[300]
    sw.push(late["xpointer"], 40, **APP)
    before = _shared_bookmark(sw)
    assert before.location_value is None
    clocks = before.last_modified, before.server_modified_at
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.last_modified, after.server_modified_at) == clocks
    assert sw.synced_location(sw.checked) == span_location(late["source"], late["span"])


def test_a_headerless_place_follows_a_remade_kepub(monkeypatch, no_kepub):
    """The span was exact for the old KEPUB; the Kobo then downloads a new one."""
    sw = no_kepub
    late = span_rows()[300]
    sw.convert_on_download()
    sw.push(late["xpointer"], 40, **APP)
    old = _shared_bookmark(sw).span_kepub_identity
    assert old is not None

    stamp = after_now(-10).replace(tzinfo=timezone.utc).timestamp()
    os.utime(sw.kepub, (stamp, stamp))
    sw.settle(sw.checked)
    _download(monkeypatch, sw)

    assert _shared_bookmark(sw).span_kepub_identity != old
    assert sw.synced_location(sw.checked) == span_location(late["source"], late["span"])


def test_a_headerless_report_behind_the_kobo_is_not_converted(monkeypatch, no_kepub):
    """Forward-only: the Kobo is at 60%, so an app at 40% is not the shared place."""
    sw = no_kepub
    rows = span_rows()
    sw.put(sw.checked, rows[100]["source"], rows[100]["span"], 60, after_now())
    own = _shared_bookmark(sw).location_value
    sw.push(rows[300]["xpointer"], 40, **APP)
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.progress_percent, after.location_value) == (60, own)


def test_a_kobo_span_at_the_headerless_percentage_is_not_replaced(monkeypatch, no_kepub):
    sw = no_kepub
    rows = span_rows()
    sw.push(rows[300]["xpointer"], 40, **APP)
    sw.put(sw.checked, rows[100]["source"], rows[100]["span"], 40, after_now())
    own = _shared_bookmark(sw).location_value
    assert own == rows[100]["span"]
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    assert _shared_bookmark(sw).location_value == own


@pytest.mark.parametrize("first", ["headerless", "plugin", "kobo"])
def test_another_report_at_the_same_percentage_does_not_lend_its_paragraph(
        monkeypatch, no_kepub, first):
    """A bookmark keeps its first report at a percentage; the KOSync row takes
    the last one. Only the report that wrote the bookmark may be converted."""
    sw = no_kepub
    rows = span_rows()
    if first == "kobo":
        sw.put(sw.checked, None, None, 40, after_now(-60))
    else:
        sw.push(rows[5]["xpointer"], 40, **(APP if first == "headerless" else {}))
    before = _shared_bookmark(sw)
    clocks = before.last_modified, before.server_modified_at
    sw.push(rows[300]["xpointer"], 40, **dict(APP, raw_id="another-app"))
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    after = _shared_bookmark(sw)
    assert (after.progress_percent, after.location_value) == (40, None)
    assert (after.last_modified, after.server_modified_at) == clocks


def test_a_plugin_report_made_while_sharing_was_off_is_not_taken_for_an_app(
        monkeypatch, no_kepub):
    sw = no_kepub
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "0")
    sw.push(span_rows()[300]["xpointer"], 40)
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    sw.share(sw.koreader_device, False)
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    assert _shared_bookmark(sw).location_value is None


def test_a_plugin_report_with_a_wrong_clock_is_still_converted(monkeypatch, no_kepub):
    """A clock far ahead is ignored, so the report has only its receipt."""
    sw = no_kepub
    late = span_rows()[300]
    sw.push(late["xpointer"], 40, client_at=after_now(600))
    sw.settle(sw.checked)

    sw.convert_on_download()
    _download(monkeypatch, sw)

    assert sw.synced_location(sw.checked) == span_location(late["source"], late["span"])


def test_a_kobo_report_during_a_headerless_save_cannot_undo_it(monkeypatch, no_kepub):
    """The app's report and its mirror onto the bookmark are two commits. A
    Kobo that reports between them, then repeats that place before it has seen
    the app's, has not moved (#2783)."""
    import importlib
    kosync = importlib.import_module("cps.progress_syncing.protocols.kosync")
    sw = no_kepub
    rows = span_rows()
    journal = kosync._journal_koreader_report

    def journal_then_kobo(*args, **kwargs):
        journal(*args, **kwargs)
        sw.put(sw.checked, rows[5]["source"], rows[5]["span"], 10, after_now(-60))
    monkeypatch.setattr(kosync, "_journal_koreader_report", journal_then_kobo)
    sw.push(rows[300]["xpointer"], 40, **APP)
    assert _shared_bookmark(sw).progress_percent == 40

    sw.put(sw.checked, rows[5]["source"], rows[5]["span"], 10, after_now(5))

    assert _shared_bookmark(sw).progress_percent == 40
    assert sw.pull(**{k: v for k, v in APP.items() if k != "identified"})[0] == 40
