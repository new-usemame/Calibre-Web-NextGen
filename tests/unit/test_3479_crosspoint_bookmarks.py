# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib

import pytest

from tests.unit.koreader_library_world import LibraryWorld
from tests.unit.test_crosspoint_clippings import _write_epub

pytestmark = pytest.mark.unit
URL = "/kosync/api/v1/bookmarks/433"
WEB = "/api/v1/books/433/page-bookmarks"
XPATH = "/body/DocFragment[1]/body/p[2]/text().3"
ITEM = dict(id=hashlib.sha256(XPATH.encode()).hexdigest()[:16], xpath=XPATH,
            percentage=0.35, si=0, pc=12, pp=4, summary="Second paragraph", name="Café", vo=123)


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.add_user("alice")
    w.enable_web()
    monkeypatch.setattr("cps.api.page_bookmarks.calibre_db", w.cdb)
    w.client.environ_base.update(HTTP_AUTHORIZATION=w.basic("alice")["Authorization"])
    yield w
    w.close()


def test_second_reader_keeps_layout_and_label(world):
    client = world.client
    assert client.put(URL, json={"items": [ITEM]}).json["accepted"] == 1
    older = {k: v for k, v in ITEM.items() if k not in ("name", "vo")}
    client.put(URL, json={"items": [older]})
    page = world.app.test_client().get(URL + "?limit=4&cursor=0", headers=world.basic("alice")).json
    assert page["sync_version"] == 2 and not page["more"]
    item, = page["items"]
    assert item == dict(ITEM, revision=page["cursor"], deleted=0, updated_at=item["updated_at"])


def test_a_bookmark_set_again_comes_back(world):
    client = world.client
    client.put(URL, json={"items": [ITEM]})
    client.put(URL, json={"items": [{"id": ITEM["id"], "deleted": 1}]})
    gone, = client.get(URL).json["items"]
    assert gone["deleted"] == 1
    # The same place has the same id; readers send the deletion first, then this.
    client.put(URL, json={"items": [ITEM]})
    item, = client.get(URL + "?cursor=%d" % gone["revision"]).json["items"]
    assert item["deleted"] == 0 and item["xpath"] == XPATH


def test_unmatched_bookmark_opens_at_paragraph_when_book_arrives(world):
    world.client.put(URL, json={"items": [ITEM]})
    world.add_book(433, "The book")
    _write_epub(world.book_file(433, "EPUB"), ["First paragraph", "Second paragraph"])
    browser = world.browser("alice")
    row, = browser.get(WEB).json["items"]
    assert row["cfi"] == "epubcfi(/6/2!/4/4/1:3)"
    assert browser.delete(WEB + "/%d" % row["id"]).status_code == 204
    assert world.client.get(URL).json["items"][0]["deleted"] == 1
