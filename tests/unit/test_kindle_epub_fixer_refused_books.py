# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Two kinds of EPUB a Kindle refuses or shows garbled, and what the fixer must not touch.

Both were tried with Send to Kindle on 2026-12-09 (github.com/sjoblom/kindle-e999-study,
discussion #3224): a spine item whose file isn't in the archive bounces with E999, and a
chapter that claims UTF-8 but holds Windows-1252 letters arrives with replacement characters.
"""

import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

CONTAINER = (b'<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             b'<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
OPF = '''<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title><dc:language>en</dc:language><dc:identifier id="uid">x</dc:identifier></metadata>
  <manifest>
{items}  </manifest>
  <spine>
{refs}  </spine>
</package>
'''


@pytest.fixture()
def fix(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import kindle_epub_fixer

    class Settings:
        cwa_settings = {"auto_backup_epub_fixes": False, "kindle_epub_fixer_aggressive": 0}

        def epub_fixer_add_entry(self, *args):
            pass

    monkeypatch.setattr(kindle_epub_fixer, "CWA_DB", Settings)

    def run(chapters, hrefs):
        """chapters: archive name -> bytes; hrefs: what manifest and spine name. Returns the fixed entries."""
        book = tmp_path / "book.epub"
        items = "".join(f'    <item id="c{n}" href="{href}" media-type="application/xhtml+xml"/>\n' for n, href in enumerate(hrefs))
        refs = "".join(f'    <itemref linear="yes" idref="c{n}"/>\n' for n in range(len(hrefs)))
        with zipfile.ZipFile(book, "w") as archive:
            archive.writestr("mimetype", b"application/epub+zip")
            archive.writestr("META-INF/container.xml", CONTAINER)
            archive.writestr("OEBPS/content.opf", OPF.format(items=items, refs=refs))
            for name, data in chapters.items():
                archive.writestr("OEBPS/" + name, data)
        kindle_epub_fixer.EPUBFixer().process(str(book))
        with zipfile.ZipFile(book) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    return run


def page(body, encoding="utf-8"):
    return (f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
            f'<head><title>c</title></head><body><p>{body}</p></body></html>').encode(encoding)


def test_a_chapter_that_is_not_in_the_book_leaves_the_reading_order(fix):
    fixed = fix({"one.xhtml": page("one"), "Two & a half.xhtml": page("two"), "Three.xhtml": page("three")},
                ["one.xhtml", "missing.xhtml", "Two%20&amp;%20a%20half.xhtml", "three.xhtml"])
    opf = fixed["OEBPS/content.opf"].decode()
    assert "missing.xhtml" not in opf and 'idref="c1"' not in opf
    # Escaped names and names that differ only in case do have a file.
    assert all(f'idref="c{n}"' in opf and f'id="c{n}"' in opf for n in (0, 2, 3))


def test_a_book_without_any_chapter_file_is_left_alone(fix):
    opf = fix({}, ["one.xhtml", "two.xhtml"])["OEBPS/content.opf"].decode()
    assert 'idref="c0"' in opf and 'idref="c1"' in opf


def test_windows_1252_letters_are_repaired_and_good_ones_kept(fix):
    text = "“A café in Malmö”, she said – twice. " * 4
    mixed = page("Žluťoučký ") .replace(b"</p>", "café".encode("cp1252") + b"</p>")
    fixed = fix({"one.xhtml": page(text, "cp1252"), "two.xhtml": mixed}, ["one.xhtml", "two.xhtml"])
    assert text in fixed["OEBPS/one.xhtml"].decode("utf-8")
    assert "Žluťoučký café" in fixed["OEBPS/two.xhtml"].decode("utf-8")


def test_another_alphabet_is_not_turned_into_latin_letters(fix):
    russian = page("Все счастливые семьи похожи друг на друга, каждая несчастливая семья несчастлива по-своему. " * 5, "cp1251")
    assert fix({"one.xhtml": russian}, ["one.xhtml"])["OEBPS/one.xhtml"] == russian
