# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Two ways the books table and the edit form could lose what a book had:

1. Clearing a book's description answered 500 (nothing left to read back).
2. A language that doesn't exist erased the languages the book had, because
   they are replaced before the new ones are checked.
"""
from types import SimpleNamespace
import pytest

import cps.editbooks as editbooks
from cps import constants, db
from tests.unit.koreader_library_world import LibraryWorld


@pytest.mark.unit
def test_a_wrong_language_changes_nothing_and_a_description_can_be_cleared(monkeypatch, tmp_path):
    world = LibraryWorld(monkeypatch, tmp_path)
    try:
        world.enable_web()
        world.app.register_blueprint(editbooks.editbook)
        monkeypatch.setattr(editbooks, "calibre_db", world.cdb)
        world.add_user("admin").role |= constants.ROLE_ADMIN | constants.ROLE_EDIT
        world.session.commit()
        book = world.add_book(41, "Kept")
        book.languages.append(db.Languages("eng"))
        book.comments.append(db.Comments("<p>Old words</p>", 41))
        world.cdb.session.commit()
        admin = world.browser("admin")

        wrong = admin.post("/ajax/editbooks/languages", data={"pk": 41, "value": "Klingonish"})
        cleared = admin.post("/ajax/editbooks/comments", data={"pk": 41, "value": ""})

        assert wrong.get_json()["success"] is False
        assert cleared.get_json() == {"success": True, "newValue": ""}
        world.cdb.session.expire_all()
        book = world.cdb.session.get(db.Books, 41)
        assert [language.lang_code for language in book.languages] == ["eng"]
        assert not any(comment.text for comment in book.comments)
    finally:
        world.close()


@pytest.mark.unit
def test_preserve_classic_text_newlines_restores_stored_crlf():
    """A textarea submits LF; the existing CRLF row must be written back."""
    existing = [SimpleNamespace(value="History\r\nLocal Archives")]

    assert editbooks._preserve_classic_text_newlines(
        "History\nLocal Archives", existing, multiple=False
    ) == "History\r\nLocal Archives"


@pytest.mark.unit
def test_preserve_classic_text_newlines_matches_each_multi_value_part():
    existing = [
        SimpleNamespace(value="History\r\nLocal Archives"),
        SimpleNamespace(value="Computers\r\nDB"),
    ]

    assert editbooks._preserve_classic_text_newlines(
        "History\nLocal Archives, Computers\nDB, New", existing, multiple=True
    ) == "History\r\nLocal Archives, Computers\r\nDB, New"


@pytest.mark.unit
def test_preserve_classic_text_newlines_normalizes_unmatched_values():
    assert editbooks._preserve_classic_text_newlines(
        "Unknown\r\nValue", [], multiple=False
    ) == "Unknown\nValue"
