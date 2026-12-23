# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run by calibre-debug: does our import helper take the cover Calibre makes up?

The picture itself is stubbed, because it needs a working browser engine; the
decision whether to ask for it is Calibre's own (#1664).
"""

import importlib.util
import json
import sys
import zipfile

CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
PACKAGE = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="i">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Hand Made</dc:title><dc:creator>A Writer</dc:creator>
<dc:identifier id="i">x1</dc:identifier><dc:language>en</dc:language></metadata>
<manifest><item id="a" href="one.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="a"/></spine></package>"""
PAGE = '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>x</title></head><body><p>Hello.</p></body></html>'

book = "/tmp/cwng-no-cover.epub"
with zipfile.ZipFile(book, "w") as archive:
    archive.writestr("mimetype", "application/epub+zip")
    archive.writestr("META-INF/container.xml", CONTAINER)
    archive.writestr("c.opf", PACKAGE)
    archive.writestr("one.xhtml", PAGE)

spec = importlib.util.spec_from_file_location("helper", sys.argv[-1])
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)

from calibre.ebooks.metadata import epub  # noqa: E402

epub.render_cover = lambda *args, **kwargs: b"first page"


def cover(**options):
    for metadata, _extension, _path in helper.prepare_book(book, {}, **options):
        return bool(metadata.cover_data and metadata.cover_data[1])


print("CWNG_COVERS=" + json.dumps({"usual": cover(), "left_bare": cover(made_up_cover=False)}))
