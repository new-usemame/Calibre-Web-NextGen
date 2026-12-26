# SPDX-License-Identifier: GPL-3.0-or-later
"""Choosing which book on Hardcover is ours, in the new interface (#584)."""
import json

import pytest

from cps import admin, constants, db, ub
from cps.api import admin_hardcover
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    w.add_user("admin").role |= constants.ROLE_ADMIN
    w.add_user("alice")
    w.session.commit()
    for module in (admin, admin_hardcover):
        monkeypatch.setattr(module, "calibre_db", w.cdb)
    monkeypatch.setattr(admin.config, "hardcover_sync_enabled", lambda: False, raising=False)
    yield w
    w.close()


def test_a_choice_links_the_book_and_keeps_its_isbn(world):
    world.add_book(1, "Dune", authors=("Frank Herbert",))
    world.session.add(db.Identifiers("9780441013593", "isbn", 1))
    world.session.add(ub.HardcoverMatchQueue(
        book_id=1, book_title="Dune", book_authors="Frank Herbert", search_query="dune", created_at="2026-12-25",
        confidence_scores="[]", hardcover_results=json.dumps([
            {"id": 7, "title": "Dune", "authors": ["Frank Herbert"], "cover": "//img/x.jpg", "url": "javascript:alert(1)",
             "identifiers": {"hardcover-id": "7", "isbn": "9999999999999"}}])))
    world.session.commit()
    assert world.browser("alice").get("/api/v1/admin/hardcover").status_code == 403

    browser = world.browser("admin")
    match = browser.get("/api/v1/admin/hardcover").get_json()["matches"][0]
    assert (match["candidates"][0]["cover"], match["candidates"][0]["url"]) == ("https://img/x.jpg", None)
    address = "/api/v1/admin/hardcover/matches/%d" % match["id"]

    assert browser.post(address, json={"take": None}).get_json()["waiting"] == 0
    assert browser.get("/api/v1/admin/hardcover/missing").get_json()["counts"]["rejected"] == 1
    assert browser.post(address, json={"undo": True}).get_json()["waiting"] == 1

    assert browser.post(address, json={"take": "8"}).status_code == 404
    assert browser.post(address, json={"take": "7"}).get_json()["waiting"] == 0
    assert {i.type: i.val for i in world.session.query(db.Identifiers)} == {"isbn": "9780441013593", "hardcover-id": "7"}
