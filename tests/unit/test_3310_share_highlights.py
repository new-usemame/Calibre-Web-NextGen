# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3310: devices with "Share my highlights" ticked hold one set of highlights.

Through the real KOReader routes, the way the plugin calls them. Kindle A,
Kindle B and the web reader share; Kindle C and the Kobo do not. A Kobo that does
is in test_3310_kobo_shared_highlights.py.
"""

import pytest

from cps import ub
from tests.unit.test_share_place_koreader_push_ownership import (  # noqa: F401 - fixture
    BOOK, DIGEST, NEW_NOTE, OLD_NOTE, LibraryWorld, _device, _push, _register, _row,
    _stale_copy, _stored, world,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def shared(world):  # noqa: F811
    w = world
    w.a, w.b, w.c = (_register(w, f"kindle-{x}", f"Kindle {x.upper()}") for x in "abc")
    w.kobo = _device(w, "kobo", "Libra")
    w.web = _device(w, "webreader", "Browser")
    for device in (w.a, w.b, w.web):
        device.share_highlights = True
    for name, source, origin in (("a-own", "koreader", w.a), ("b-own", "koreader", w.b),
                                 ("c-own", "koreader", w.c), ("kobo-own", "kobo", w.kobo),
                                 ("web-own", "webreader", w.web), ("web-old", "webreader", None)):
        _row(w, name, source, origin)
    w.session.commit()
    return w


def _pull(world, device_id):  # noqa: F811
    headers = LibraryWorld.basic("reader")
    headers.update({"Accept": "application/vnd.koreader.v1+json", "X-CWNG-Device-ID": device_id})
    body = world.client.get(f"/kosync/syncs/annotations/{DIGEST}", headers=headers).get_json()
    return {a["annotation_id"]: a for a in body["annotations"]}, set(body["foreign_annotation_ids"])


def _from(device_id):
    return {"device_id": device_id, "device": device_id.replace("-", " ").title()}


def test_ticked_devices_see_each_others_highlights_and_nobody_elses(shared):
    rows, foreign = _pull(shared, "kindle-a")
    assert set(rows) == {"a-own", "b-own", "web-own", "web-old"}
    assert foreign == {"c-own", "kobo-own"}

    rows, foreign = _pull(shared, "kindle-c")
    assert set(rows) == {"c-own"}
    assert foreign == {"a-own", "b-own", "kobo-own", "web-own"}


def test_unticking_takes_the_others_highlights_off_and_deletes_nothing(shared):
    shared.session.get(ub.Device, shared.a.id).share_highlights = False
    shared.session.commit()

    rows, foreign = _pull(shared, "kindle-a")
    assert set(rows) == {"a-own"}
    assert {"b-own", "web-own"} <= foreign
    assert set(_pull(shared, "kindle-b")[0]) == {"b-own", "web-own", "web-old"}
    assert not _stored(shared, "a-own").hidden


@pytest.mark.parametrize("target", ["b-own", "web-own", "web-old"])
def test_a_delete_on_one_device_reaches_the_one_that_made_it(shared, target):
    assert _push(shared, deleted=[target], **_from("kindle-a"))["deleted"] == 1

    assert _stored(shared, target).hidden
    if target == "b-own":
        row = _pull(shared, "kindle-b")[0]["b-own"]
        assert (row["hidden"], row["edited_elsewhere"]) == (True, True)


@pytest.mark.parametrize("target,pusher", [
    ("c-own", "kindle-a"), ("kobo-own", "kindle-a"), ("a-own", "kindle-c"), ("web-own", "kindle-c")])
def test_a_device_outside_the_group_is_neither_changed_nor_changes_it(shared, target, pusher):
    summary = _push(shared, annotations=[_stale_copy(target, note_text=NEW_NOTE)], deleted=[target], **_from(pusher))

    row = _stored(shared, target)
    assert (row.note_text, bool(row.hidden), summary["deleted"]) == (OLD_NOTE, False, 0)


def test_a_highlight_that_is_only_missing_is_not_deleted(shared):
    _push(shared, annotations=[], **_from("kindle-a"))

    assert not _stored(shared, "b-own").hidden
    assert not _stored(shared, "a-own").hidden


def test_an_edit_survives_the_makers_older_copy_until_the_maker_edits_it(shared):
    _push(shared, annotations=[{"annotation_id": "b-own", "note_text": NEW_NOTE, "color": "blue"}],
          **_from("kindle-a"))
    row = _pull(shared, "kindle-b")[0]["b-own"]
    assert (row["note_text"], row["color"], row["edited_elsewhere"]) == (NEW_NOTE, "blue", True)

    # B sends its whole set on every sync: first without having seen the
    # edit, then after taking it and saying it changed nothing.
    _push(shared, annotations=[_stale_copy("b-own")], **_from("kindle-b"))
    _push(shared, annotations=[_stale_copy("b-own", unchanged=["note_text", "color", "anchor"])],
          **_from("kindle-b"))
    assert _stored(shared, "b-own").note_text == NEW_NOTE
    assert _pull(shared, "kindle-b")[0]["b-own"]["edited_elsewhere"] is True

    _push(shared, annotations=[_stale_copy("b-own", note_text="B's own edit", unchanged=["color", "anchor"])],
          **_from("kindle-b"))
    row = _pull(shared, "kindle-a")[0]["b-own"]
    assert (row["note_text"], row["color"]) == ("B's own edit", "blue")


def test_another_devices_highlight_keeps_its_place_and_words(shared):
    _push(shared, annotations=[_stale_copy("b-own", highlighted_text="other words",
                                           start_xpointer="/elsewhere", note_text=NEW_NOTE)],
          **_from("kindle-a"))

    row = _stored(shared, "b-own")
    assert (row.note_text, row.highlighted_text) == (NEW_NOTE, "words of b-own")
    assert row.start_xpointer != "/elsewhere"
    assert row.origin_device_id == shared.b.id


def test_a_note_removed_elsewhere_is_said_to_be_removed(shared):
    _stored(shared, "b-own").note_text = None
    shared.session.commit()

    assert _pull(shared, "kindle-a")[0]["b-own"]["note_text"] == ""


def test_the_setting_is_offered_only_where_it_works(shared):
    from cps import annotations

    def save(device, value):
        return annotations.rename_annotation_device(
            device.public_id, user_id=shared.reader.id, share_highlights=value,
            session=shared.session, commit=shared.session.commit)

    word_client = _device(shared, "koreader", "Never named itself")
    with pytest.raises(annotations.InvalidShareHighlights):
        save(word_client, True)
    with pytest.raises(annotations.InvalidShareHighlights):
        save(shared.web, "yes")
    save(shared.web, False)
    save(shared.kobo, True)
    assert set(_pull(shared, "kindle-a")[0]) == {"a-own", "b-own", "kobo-own"}


def test_syncing_highlights_alone_is_enough_to_be_offered_the_setting(shared):
    from cps.services.highlight_sharing import can_share
    assert not can_share(shared.a)

    _push(shared, annotations=[_stale_copy("a-own")], **_from("kindle-a"))

    shared.session.expire_all()
    assert can_share(shared.session.get(ub.Device, shared.a.id))
