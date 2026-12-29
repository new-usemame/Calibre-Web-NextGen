# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights from different readers come in the order of the book (#3438)."""
from datetime import datetime
from types import SimpleNamespace
import zipfile

from cps.services.annotation_order import ReadingOrder


def _row(name, **values):
    fields = dict(annotation_id=name, cfi_range=None, start_xpointer=None, content_id=None, pdf_page=None,
                  comic_page=None, position_type=None, chapter_progress=None, created_at=datetime(2026, 12, 1))
    return SimpleNamespace(**dict(fields, **values))


def test_readers_with_their_own_places_share_one_order(tmp_path):
    path = tmp_path / "book.epub"
    with zipfile.ZipFile(path, "w") as book:
        book.writestr("META-INF/container.xml", """<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
            <rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>""")
        book.writestr("OPS/book.opf", """<package xmlns="http://www.idpf.org/2007/opf"><manifest>
            <item id="z" href="z.xhtml"/><item id="a" href="a.xhtml"/></manifest>
            <spine><itemref idref="z"/><itemref idref="a"/></spine></package>""")
        book.writestr("OPS/z.xhtml", "x" * 300)
        book.writestr("OPS/a.xhtml", "x" * 100)
    order = ReadingOrder(lambda: str(path))
    rows = [
        _row("lost", content_id="book!!gone.xhtml", chapter_progress=0.0),
        _row("second-late", content_id="book!!OPS/a.xhtml", chapter_progress=0.5),
        _row("second-early", start_xpointer="/body/DocFragment[2]/body/p[9]/text().0", chapter_progress=0.1),
        _row("first-p10", cfi_range="epubcfi(/6/2[z]!/4/20,/1:0,/1:9)", chapter_progress=0.9),
        _row("first-p2", cfi_range="epubcfi(/6/2!/4/4,/1:0,/1:9)"),
        _row("about-the-book", position_type="unanchored"),
    ]
    assert [row.annotation_id for row in order.sort(rows)] == [
        "about-the-book", "first-p2", "first-p10", "second-early", "second-late", "lost"]
    # Half of the last quarter of the book, not half of its chapter.
    assert order.percent(rows[1]) == 88
    assert order.percent(rows[0]) is None


def test_a_missing_file_still_lists_its_highlights():
    rows = [_row("b", chapter_progress=0.8), _row("a", chapter_progress=0.2)]
    assert [row.annotation_id for row in ReadingOrder(lambda: None).sort(rows)] == ["a", "b"]
