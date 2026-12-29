# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights and notes from a Kindle's My Clippings.txt (#883).

The second lines are ones real Kindles wrote, in the languages they come in.
"""

import io
from datetime import datetime

import pytest

from cps import annotations, duplicates, ub
from cps.services import clippings
from tests.unit.koreader_library_world import LibraryWorld
from tests.unit.test_2808_calibre_highlights import epub

pytestmark = pytest.mark.unit

LINES = [
    ("- Your Highlight on page 12 | Location 180-182 | Added on Monday, March 3, 2014 9:12:34\u202fPM", False, 180, 182, datetime(2014, 3, 3, 21, 12, 34)),
    ("- Your Note at location 13 | Added on Thursday, 10 December 2015 18:39:21", True, 13, 13, datetime(2015, 12, 10, 18, 39, 21)),
    ("- Highlight Loc. 2153-55 | Added on Monday, August 08, 2011, 12:07 AM", False, 2153, 2155, datetime(2011, 8, 8, 0, 7)),
    ("- Je highlight op pagina 79 | locatie 1293 t/m 1295 | Toegevoegd op dinsdag 30 augustus 2022 19:46:26", False, 1293, 1295, datetime(2022, 8, 30, 19, 46, 26)),
    ("- Ihre Notiz auf Seite 262 | Position 7077 | Hinzugefügt am Sonntag, 27. März 2012 um 01:31:13 Uhr", True, 7077, 7077, datetime(2012, 3, 27, 1, 31, 13)),
    ("- Votre surlignement sur la page 9 | emplacement 52-53 | Ajouté le samedi 30 décembre 2024 23:26:32", False, 52, 53, datetime(2024, 12, 30, 23, 26, 32)),
    ("-  La tua nota alla posizione 72 | Aggiunto in data lunedì 5 aprile 2021 23:14:27", True, 72, 72, datetime(2021, 4, 5, 23, 14, 27)),
    ("– Ваш выделенный отрывок на странице 414 | Место 6339–6340 | Добавлено: среда, 26 марта 2025 г. в 08:10:38", False, 6339, 6340, datetime(2025, 3, 26, 8, 10, 38)),
    ("- 您在第 5 页（位置 #150）的笔记 | 添加于 2016年2月26日星期五 下午1:55:35", True, 150, 150, datetime(2016, 2, 26, 13, 55, 35)),
    ("- 位置No. 77のメモ |作成日: 2014年3月3日月曜日 9:12:34", True, 77, 77, datetime(2014, 3, 3, 9, 12, 34)),
]


@pytest.mark.parametrize("line,note,start,end,added", LINES)
def test_reads_what_kindles_write(line, note, start, end, added):
    raw = "\ufeffDune (Dune, #1) (Herbert (Sr.), Frank)\r\n%s\r\n\r\nthe words\r\n==========\r\n" % line
    assert clippings.parse(raw.encode()) == [
        clippings.Clip("Dune (Dune, #1)", "Herbert (Sr.), Frank", note, start, end, added, "the words")]


def entry(title, kind, where, text):
    return "%s\n- Your %s on Location %s | Added on Monday, March 3, 2014 9:12:34 AM\n\n%s\n==========\n" % (
        title, kind, where, text)


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    w.app.register_blueprint(annotations.annotations_bp)
    w.app.testing = True
    for module in (annotations, duplicates):
        monkeypatch.setattr(module, "calibre_db", w.cdb)
    w.add_user("alice")
    w.session.commit()
    w.add_book(1, "Marked: A Story", authors=("Jane Doe",), author_sort="Doe, Jane")
    w.book_file(1, "EPUB").write_bytes(epub())
    w.add_book(2, "Dune", authors=("Frank Herbert",), author_sort="Herbert, Frank")
    w.browse = w.browser("alice")
    yield w
    w.close()


def send(world, text, **fields):
    return world.browse.post("/annotations/import/clippings", data={
        "file": (io.BytesIO(text.encode()), "My Clippings.txt"), **fields}, content_type="multipart/form-data")


def rows(world):
    return sorted((row.book_id, row.highlighted_text, row.note_text or "", row.position_type)
                  for row in world.session.query(ub.Annotation))


def test_highlights_notes_and_the_right_book(world):
    text = (entry("Marked: A Story (Penguin Classics) (Jane Doe)", "Highlight", "10-11", "a singular")
            + entry("Marked: A Story (Penguin Classics) (Jane Doe)", "Highlight", "10-12", "a singular sentence.")   # made longer
            + entry("Marked: A Story (Penguin Classics) (Jane Doe)", "Note", "12", "lovely")
            + entry("Marked (Jane Doe)", "Bookmark", "40", "")
            + entry("Marked (Jane Doe)", "Highlight", "50-51", "<You have reached the clipping limit for this item>")
            # The same author and first word, but another book: its words aren't in Dune.
            + entry("Dune: Messiah (Frank Herbert)", "Highlight", "5-6", "No more terrible disaster could befall you"))
    answer = send(world, text).get_json()
    assert (answer["imported"], answer["skipped_limit"], answer["next_after"]) == (1, 1, None)
    assert answer["unmatched"] == [{"title": "Dune: Messiah", "author": "Frank Herbert", "highlights": 1}]
    assert rows(world) == [(1, "a singular sentence.", "lovely", "koreader_xpointer")]

    again = send(world, text).get_json()
    assert (again["imported"], again["skipped_existing"]) == (0, 1)

    # Somebody says which book it is.
    chosen = send(world, text, title="Dune: Messiah", author="Frank Herbert", book_id="2").get_json()
    assert (chosen["imported"], chosen["unmatched"]) == (1, [])
    assert [row[0] for row in rows(world)] == [1, 2]


def test_another_file_is_refused(world):
    assert send(world, "just some text\n").status_code == 400
