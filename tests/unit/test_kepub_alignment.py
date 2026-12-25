# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A Kobo span and a KOReader XPointer name the same word, through the text (#324).

Ground truth: ``alice-pg11.kepub.epub`` is exactly what CWNG serves a Kobo for
``alice-pg11.epub`` (kepubify v4.0.4, then the normalizer, which splits the
Gutenberg chapter files into pieces with new names), and each row of
``alice-pg11.kobo-spans.json`` pairs a span with the word KOReader's own
engine reports starting there in the EPUB (``engine/kobo_spans.py``).
"""

from __future__ import annotations

import json
import zipfile

import pytest

from cps.services import kepub_alignment as ka
from tests.unit.test_koreader_xpointer import FIXTURES

pytestmark = pytest.mark.unit

EPUB = FIXTURES / "alice-pg11.epub"
KEPUB = FIXTURES / "alice-pg11.kepub.epub"


def _rows():
    return json.loads((FIXTURES / "alice-pg11.kobo-spans.json").read_text(encoding="utf-8"))


def test_a_kobo_span_lands_on_the_word_koreader_starts_there_and_back():
    rows = _rows()
    wrong = [(row, ka.span_to_xpointer(EPUB, KEPUB, row["source"], row["span"]),
              ka.xpointer_to_span(EPUB, KEPUB, row["xpointer"]))
             for row in rows]
    wrong = [w for w in wrong if w[1] != w[0]["xpointer"]
             or w[2] != (w[0]["source"], w[0]["span"])]
    assert not wrong, wrong[:3]
    assert len(rows) > 400
    # Split pieces (names the EPUB does not have) and whole files both occur.
    assert any("-split-" in row["source"] for row in rows)
    assert any("-split-" not in row["source"] for row in rows)


def test_every_span_of_the_book_crosses_and_comes_back():
    kepub = ka._kepub(KEPUB)
    spans = [(d.member, span) for d in kepub.documents
             for span, (start, end) in d.spans.items() if end > start]
    lost = [s for s in spans
            if ka.xpointer_to_span(EPUB, KEPUB, ka.span_to_xpointer(EPUB, KEPUB, *s) or "") != s]
    assert not lost, lost[:5]
    assert len(spans) > 2000


def _copy_with(tmp_path, source, name, member, old, new):
    """A copy of ``source`` whose ``member`` has ``old`` replaced once in its body."""
    path = tmp_path / name
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(path, "w") as copy:
        for info in original.infolist():
            data = original.read(info)
            if info.filename == member:
                head, body = data.decode("utf-8").split("<body", 1)
                assert old in body
                data = (head + "<body" + body.replace(old, new, 1)).encode("utf-8")
            copy.writestr(info, data)
    return path


def test_a_book_whose_text_changed_anywhere_is_not_aligned(tmp_path):
    row = _rows()[0]
    assert ka.span_to_xpointer(EPUB, KEPUB, row["source"], row["span"]) == row["xpointer"]
    # One letter changed in the LAST chapter of the EPUB: every offset is
    # still right for the first chapter, but the books no longer match, so
    # nothing crosses (the KEPUB is not this EPUB's).
    with zipfile.ZipFile(EPUB) as archive:
        last = [n for n in archive.namelist() if n.endswith("-h-12.htm.html")][0]
    edited = _copy_with(tmp_path, EPUB, "edited.epub", last, "Alice", "Alise")
    assert ka.span_to_xpointer(edited, KEPUB, row["source"], row["span"]) is None
    assert ka.xpointer_to_span(edited, KEPUB, row["xpointer"]) is None


def test_spans_and_sources_the_kepub_does_not_hold_are_not_placed(tmp_path):
    row = _rows()[0]
    source, span = row["source"], row["span"]
    for bad_source, bad_span in [
        (source, "kobo.9999.1"),                 # no such span
        (source, "kobo.1.1'] | //*[@id='x"),     # not a span id at all
        ("OEBPS/missing.html", span),            # no such document
        ("../" + source, span),                  # outside the archive
        ("/" + source, span),
        ("", span),
    ]:
        assert ka.span_to_xpointer(EPUB, KEPUB, bad_source, bad_span) is None, bad_source
    assert ka.span_to_xpointer(EPUB, tmp_path / "missing.kepub.epub", source, span) is None


def _book(path, bodies, spans=False):
    """A one-file-per-body EPUB (or, with ``spans``, its KEPUB twin)."""
    manifest = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
                       for i in range(len(bodies)))
    spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(bodies)))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">t</dc:identifier><dc:title>t</dc:title><dc:language>en</dc:language></metadata>'
                   f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>")
        for i, body in enumerate(bodies):
            if spans:
                body = f'<div id="book-columns"><div id="book-inner">{body}</div></div>'
            z.writestr(f"OEBPS/c{i}.xhtml", '<?xml version="1.0" encoding="utf-8"?>\n'
                       '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
                       f"<body>{body}</body></html>")
    return path


def test_text_outside_every_span_has_no_span(tmp_path):
    epub = _book(tmp_path / "b.epub", ["<p>One. Two.</p>\n<p>Three</p>"])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One. </span>'
        '<span class="koboSpan" id="kobo.1.2">Two.</span></p>\n<p>Three</p>'], spans=True)
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c0.xhtml", "kobo.1.2") == (
        "/body/DocFragment/body/p[1]/text().5")
    assert ka.xpointer_to_span(epub, kepub, "/body/DocFragment/body/p[1]/text().6") == (
        "OEBPS/c0.xhtml", "kobo.1.2")
    assert ka.xpointer_to_span(epub, kepub, "/body/DocFragment/body/p[2]/text().0") is None


def test_a_span_without_text_is_no_place(tmp_path):
    # Its offset is the NEXT text's, which may be in another chapter.
    epub = _book(tmp_path / "b.epub", ["<p>One.</p>", "<p>Two.</p>"])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One.</span>'
        '<span class="koboSpan" id="kobo.1.2"></span></p>',
        '<p><span class="koboSpan" id="kobo.1.1">Two.</span></p>'], spans=True)
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c0.xhtml", "kobo.1.1") == (
        "/body/DocFragment[1]/body/p/text().0")
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c0.xhtml", "kobo.1.2") is None


@pytest.mark.parametrize("opening, xpointer", [
    ('<h2><img src="o.png" alt=""/></h2>', "h2/img.0"),
    ('<a id="top"></a>', "a"),
    ("<hr/>", "hr.0"),
    ("<p><br/></p>", "p[1]/br.0"),
    ('<div><svg xmlns="http://www.w3.org/2000/svg"/></div>', "div/svg.0"),
    # After a jump from the table of contents it names the whole chapter.
    ("", ""),
    ('<h2><img src="o.png" alt=""/></h2>', ""),
])
def test_a_chapter_that_opens_without_text_is_a_place(tmp_path, opening, xpointer):
    """The positions are what KOReader 2026.07.1 reports at such a page (#324)."""
    epub = _book(tmp_path / "b.epub", ["<p>One.</p>", f"{opening}<p>Two.</p>"])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One.</span></p>',
        f'{opening}<p><span class="koboSpan" id="kobo.2.1">Two.</span></p>'], spans=True)
    place = f"/body/DocFragment[2]/body/{xpointer}" if xpointer else "/body/DocFragment[2].0"
    assert ka.xpointer_to_span(epub, kepub, place) == ("OEBPS/c1.xhtml", "kobo.2.1")


def test_a_title_image_on_the_kobo_opens_koreader_at_the_text_after_it(tmp_path):
    epub = _book(tmp_path / "b.epub", ["<p>One.</p>", '<h2><img src="o.png" alt=""/></h2><p>Two.</p>'])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One.</span></p>',
        '<h2><span class="koboSpan" id="kobo.1.1"><img src="o.png" alt=""/></span></h2>'
        '<p><span class="koboSpan" id="kobo.2.1">Two.</span></p>'], spans=True)
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c1.xhtml", "kobo.1.1") == (
        "/body/DocFragment[2]/body/p/text().0")


def test_an_image_ending_a_chapter_does_not_reach_the_next_one(tmp_path):
    epub = _book(tmp_path / "b.epub", ['<p>One.</p><img src="o.png" alt=""/>', "<p>Two.</p>"])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One.</span></p><img src="o.png" alt=""/>',
        '<p><span class="koboSpan" id="kobo.1.1">Two.</span></p>'], spans=True)
    assert ka.xpointer_to_span(epub, kepub, "/body/DocFragment[1]/body/img.0") == (
        "OEBPS/c0.xhtml", "kobo.1.1")


def test_a_chapter_split_in_two_maps_into_the_right_piece(tmp_path):
    epub = _book(tmp_path / "b.epub", ["<h1>I</h1><p>Alpha beta.</p><h1>II</h1><p>Gamma.</p>"])
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<h1><span class="koboSpan" id="kobo.1.1">I</span></h1>'
        '<p><span class="koboSpan" id="kobo.2.1">Alpha beta.</span></p>',
        '<h1><span class="koboSpan" id="kobo.1.1">II</span></h1>'
        '<p><span class="koboSpan" id="kobo.2.1">Gamma.</span></p>'], spans=True)
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c1.xhtml", "kobo.2.1") == (
        "/body/DocFragment/body/p[2]/text().0")
    assert ka.span_to_xpointer(epub, kepub, "OEBPS/c0.xhtml", "kobo.2.1") == (
        "/body/DocFragment/body/p[1]/text().0")
    assert ka.xpointer_to_span(epub, kepub, "/body/DocFragment/body/p[2]/text().2") == (
        "OEBPS/c1.xhtml", "kobo.2.1")


# kepubify's own blank page, byte for byte (kepub/transform.go,
# transformDummyTitlepageAdd): it goes next to the OPF and second in the spine
# when kepubify's heuristic says the book's first page is not a bare title page.
_KEPUBIFY_DUMMY = (
    '<!DOCTYPE html><html xmlns="http://www.w3.org/1999/xhtml" lang="en"><head><title></title></head>'
    '<body><p style="text-align: center; margin: 4em 0; font-size: .7em; font-style: italic;">'
    'Page intentionally left blank by kepubify.</p></body></html>')


def _with_kepubify_dummy(tmp_path, source, name):
    """A copy of the KEPUB ``source`` with kepubify's dummy title page added."""
    path = tmp_path / name
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(path, "w") as copy:
        for info in original.infolist():
            data = original.read(info)
            if info.filename.endswith(".opf"):
                opf = data.decode("utf-8")
                opf = opf.replace("</manifest>", '<item id="kepubify-titlepage-dummy" href='
                                  '"kepubify-titlepage-dummy.xhtml" media-type="application/xhtml+xml"/>'
                                  "</manifest>", 1)
                first = opf.index("/>", opf.index("<itemref")) + 2
                opf = opf[:first] + '<itemref idref="kepubify-titlepage-dummy"/>' + opf[first:]
                data = opf.encode("utf-8")
            copy.writestr(info, data)
        copy.writestr("OEBPS/kepubify-titlepage-dummy.xhtml", _KEPUBIFY_DUMMY)
    return path


def test_kepubifys_blank_title_page_does_not_stop_a_place_crossing(tmp_path):
    # #2804: with the dummy page the KEPUB holds 37 more characters than the
    # EPUB ("Page intentionally left blank by kepubify."), so before the fix no
    # place in such a book ever crossed, and a Kobo always got its own old page.
    kepub = _with_kepubify_dummy(tmp_path, KEPUB, "dummy.kepub.epub")
    with zipfile.ZipFile(kepub) as archive:
        spine = archive.read("OEBPS/content.opf").decode("utf-8")
    assert spine.index("kepubify-titlepage-dummy") < spine.index('idref="pg-header"')
    rows = _rows()
    wrong = [row for row in rows
             if ka.span_to_xpointer(EPUB, kepub, row["source"], row["span"]) != row["xpointer"]
             or ka.xpointer_to_span(EPUB, kepub, row["xpointer"]) != (row["source"], row["span"])]
    assert not wrong, wrong[:3]


def test_a_dummy_page_does_not_excuse_other_differences(tmp_path):
    # Leaving the blank page out must not loosen the proof: an EPUB whose text
    # changed anywhere still matches nothing.
    row = _rows()[0]
    kepub = _with_kepubify_dummy(tmp_path, KEPUB, "dummy.kepub.epub")
    with zipfile.ZipFile(EPUB) as archive:
        last = [n for n in archive.namelist() if n.endswith("-h-12.htm.html")][0]
    edited = _copy_with(tmp_path, EPUB, "edited.epub", last, "Alice", "Alise")
    assert ka.span_to_xpointer(edited, kepub, row["source"], row["span"]) is None
    assert ka.xpointer_to_span(edited, kepub, row["xpointer"]) is None


def test_an_epub_that_already_carries_the_dummy_page_still_aligns(tmp_path):
    # A library EPUB made from a KEPUB keeps kepubify's page; the KEPUB made
    # from it has the page too, and leaving it out of one side only would
    # break a book that aligns today.
    epub = _with_kepubify_dummy(tmp_path, EPUB, "dummy.epub")
    kepub = _with_kepubify_dummy(tmp_path, KEPUB, "dummy.kepub.epub")
    row = _rows()[0]
    xpointer = ka.span_to_xpointer(epub, kepub, row["source"], row["span"])
    assert xpointer is not None
    assert ka.xpointer_to_span(epub, kepub, xpointer) == (row["source"], row["span"])


def test_a_kobo_weights_by_document_size_not_by_text(tmp_path):
    # #2821: a Kobo's percentage is its documents' share of the KEPUB's bytes
    # (content.___FileSize), so a document with much markup per character
    # counts for more than one of plain prose, unlike the web reader's text.
    plain = "<p>" + "word " * 400 + "</p>"
    marked = "".join(f'<p><span class="koboSpan" id="kobo.{i}.1">word </span></p>'
                     for i in range(1, 401))
    kepub = _book(tmp_path / "w.kepub.epub", [plain, marked], spans=True)
    with zipfile.ZipFile(kepub) as archive:
        first, second = (archive.getinfo(f"OEBPS/c{i}.xhtml").file_size for i in (0, 1))
    start = ka.kobo_progress_percent(kepub, "OEBPS/c1.xhtml", "kobo.1.1")
    middle = ka.kobo_progress_percent(kepub, "OEBPS/c1.xhtml", "kobo.200.1")
    assert start == pytest.approx(100 * first / (first + second))
    assert start < 25  # where the text, half of it before the second file, says 50
    assert middle == pytest.approx(start + (100 - start) / 2, abs=1)


def test_kepubifys_blank_page_counts_in_the_kobo_percentage_but_has_no_place(tmp_path):
    # The helper puts the blank page after the first chapter, so the second
    # chapter starts after both files' bytes.
    base = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One two three.</span></p>',
        '<p><span class="koboSpan" id="kobo.1.1">Four five six.</span></p>'], spans=True)
    kepub = _with_kepubify_dummy(tmp_path, base, "d.kepub.epub")
    with zipfile.ZipFile(kepub) as archive:
        sizes = {name: archive.getinfo(name).file_size for name in (
            "OEBPS/c0.xhtml", "OEBPS/c1.xhtml", "OEBPS/kepubify-titlepage-dummy.xhtml")}
    total = sum(sizes.values())
    before = sizes["OEBPS/c0.xhtml"] + sizes["OEBPS/kepubify-titlepage-dummy.xhtml"]
    assert ka.kobo_progress_percent(kepub, "OEBPS/c1.xhtml", "kobo.1.1") == pytest.approx(
        100 * before / total)
    assert ka.kobo_progress_percent(kepub, "OEBPS/kepubify-titlepage-dummy.xhtml",
                                    "kobo.1.1") is None


def test_the_kobo_percentage_needs_a_span_the_kepub_holds(tmp_path):
    kepub = _book(tmp_path / "b.kepub.epub", [
        '<p><span class="koboSpan" id="kobo.1.1">One.</span></p>'], spans=True)
    assert ka.kobo_progress_percent(kepub, "OEBPS/c0.xhtml", "kobo.9.9") is None
    assert ka.kobo_progress_percent(kepub, "OEBPS/nope.xhtml", "kobo.1.1") is None
    assert ka.kobo_progress_percent(kepub, "OEBPS/c0.xhtml", "bad") is None
    assert ka.kobo_progress_percent(tmp_path / "missing.kepub", "OEBPS/c0.xhtml", "kobo.1.1") is None


def test_an_empty_span_has_no_kobo_percentage(tmp_path):
    """An empty span names no readable place, even at a chapter's end; its
    offset must not be presented as the next chapter's percentage."""
    kepub = _book(tmp_path / "empty.kepub.epub", [
        '<p><span id="kobo.1.1">One.</span><span id="kobo.1.2"></span></p>',
        '<p><span id="kobo.1.1">Two.</span></p>'], spans=True)
    assert ka.kobo_progress_percent(kepub, "OEBPS/c0.xhtml", "kobo.1.2") is None


@pytest.mark.parametrize("source, span", [(None, "kobo.1.1"), (1, "kobo.1.1"),
                                         ("OEBPS/c0.xhtml", None), ("OEBPS/c0.xhtml", [])])
def test_invalid_location_types_have_no_kobo_percentage(tmp_path, source, span):
    kepub = _book(tmp_path / "b.kepub.epub", ['<p><span id="kobo.1.1">One.</span></p>'], spans=True)
    assert ka.kobo_progress_percent(kepub, source, span) is None
