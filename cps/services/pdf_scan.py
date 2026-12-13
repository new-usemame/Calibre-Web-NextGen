# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Find PDFs whose page images are too large for calibre to convert (#3070).

calibre unpacks every picture in a PDF to PNG before it writes the book. JPEGs
are copied as they are, but a scan stored as JPEG 2000 takes seconds and up to
100 MB per page: the reported 547-page scan needs over two hours and several
gigabytes. The words behind such a scan convert in seconds.

Reading a PDF keeps the CPU busy, so :func:`check` does it in another process
and never on the web server's thread. This file is that process's script too,
and therefore imports nothing from ``cps``.
"""

import subprocess
import sys

# About ten minutes of unpacking at the ~10 MB/s measured for JPEG 2000.
MAX_UNPACKED_IMAGE_BYTES = 6 * 10 ** 9
CHECK_TIMEOUT_SECONDS = 300

CONVERTIBLE = "convertible"
TEXT_ONLY = "text_only"
NO_TEXT = "no_text"
_EXIT_CODES = {10: CONVERTIBLE, 11: TEXT_ONLY, 12: NO_TEXT}

_COLORS = {"/DeviceGray": 1, "/CalGray": 1, "/Indexed": 1, "/Separation": 1, "/DeviceCMYK": 4}


def _xobjects(holder, kind):
    """The pictures or nested drawings a page or drawing uses."""
    resources = holder.get("/Resources")
    xobjects = resources.get_object().get("/XObject") if resources is not None else None
    if xobjects is None:
        return
    xobjects = xobjects.get_object()
    for name in list(xobjects):
        item = xobjects[name].get_object()
        if item.get("/Subtype") == kind:
            yield xobjects, name, item


def _unpacked_bytes(image):
    filters = image.get("/Filter", [])
    filters = [filters] if isinstance(filters, str) else filters
    if "/DCTDecode" in filters:
        return 0  # calibre copies JPEGs without unpacking them
    if image.get("/ImageMask"):
        bits = 1
    else:
        space = image.get("/ColorSpace")
        space = space.get_object() if space is not None else None
        if isinstance(space, list) and space:
            space = space[0]
        bits = int(image.get("/BitsPerComponent", 8)) * _COLORS.get(space, 3)
    return int(image.get("/Width", 0)) * int(image.get("/Height", 0)) * bits // 8


def _show_words(stream):
    """Draw the text a scanner's OCR put behind the picture.

    It is stored as invisible text (mode 3), which calibre leaves out.
    """
    for operands, operator in stream.operations:
        if operator == b"Tr" and operands and operands[0] == 3:
            operands[0] = type(operands[0])(0)
    stream.operations = stream.operations


def _write_text_copy(reader, target):
    from pypdf import PdfWriter
    from pypdf.generic import ContentStream

    for page in reader.pages:  # before cloning, or the copy keeps the pictures' data
        for holder, name, _image in _xobjects(page, "/Image"):
            del holder[name]
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        contents = page.get_contents()
        if contents is not None:
            _show_words(contents)
            page.replace_contents(contents)
        for _holder, _name, drawing in _xobjects(page, "/Form"):
            stream = ContentStream(drawing, writer)
            _show_words(stream)
            drawing.set_data(stream.get_data())
    writer.write(target)


def inspect(path, text_copy=None):
    """Classify the PDF, and write a copy with only its words when asked to."""
    from pypdf import PdfReader

    reader = PdfReader(path, strict=False)
    seen, total = set(), 0
    for page in reader.pages:
        for _holder, _name, image in _xobjects(page, "/Image"):
            reference = getattr(image, "indirect_reference", None)
            key = (reference.idnum, reference.generation) if reference is not None else id(image)
            if key not in seen:
                seen.add(key)
                total += _unpacked_bytes(image)
    if total <= MAX_UNPACKED_IMAGE_BYTES:
        return CONVERTIBLE

    pages = len(reader.pages)
    sample = sorted({index * pages // 20 for index in range(20)})
    with_text = sum(len((reader.pages[index].extract_text() or "").strip()) >= 50 for index in sample)
    if with_text * 2 < len(sample):
        return NO_TEXT
    if text_copy:
        _write_text_copy(reader, text_copy)
    return TEXT_ONLY


def check(path, text_copy=None):
    """:func:`inspect` in its own process. An unreadable PDF is left to calibre."""
    command = [sys.executable, "-I", __file__, str(path)] + ([str(text_copy)] if text_copy else [])
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=CHECK_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return CONVERTIBLE
    return _EXIT_CODES.get(result.returncode, CONVERTIBLE)


if __name__ == "__main__":
    verdict = inspect(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
    sys.exit(next(code for code, name in _EXIT_CODES.items() if name == verdict))
