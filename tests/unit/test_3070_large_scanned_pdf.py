# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A scan with huge page images kept the converter at 1 % for hours (#3070)."""

import io
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS_DIR = str(Path(__file__).resolve().parents[2] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

WORDS = "The lunar module descends to the surface while the command module stays in orbit"


def _pdf(path, words=WORDS, image_filter="/JPXDecode", side=60000, in_drawing=False):
    """Two pages: one picture each that claims a size, plus hidden OCR words."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject

    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")}))
    fonts = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    text = f"BT 3 Tr /F1 12 Tf 72 700 Td ({words}) Tj ET".encode()
    for number in range(2):
        page = writer.add_blank_page(612, 792)
        image = StreamObject()
        image.set_data(b"x" * 100 + bytes([number]))
        image.update({
            NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(side), NameObject("/Height"): NumberObject(side),
            NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
            NameObject("/Filter"): NameObject(image_filter)})
        xobjects = DictionaryObject({NameObject("/Im0"): writer._add_object(image)})
        resources = DictionaryObject({NameObject("/XObject"): xobjects, **fonts})
        content = StreamObject()
        if in_drawing:
            drawing = StreamObject()
            drawing.set_data(text)
            drawing.update({
                NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                NameObject("/BBox"): ArrayObject([NumberObject(n) for n in (0, 0, 612, 792)]),
                NameObject("/Resources"): fonts})
            xobjects[NameObject("/OCR")] = writer._add_object(drawing)
            content.set_data(b"q /Im0 Do Q /OCR Do")
        else:
            content.set_data(b"q /Im0 Do Q " + (text if words else b""))
        page[NameObject("/Resources")] = resources
        page[NameObject("/Contents")] = writer._add_object(content)
    writer.write(str(path))
    return path


@pytest.mark.parametrize("in_drawing", [False, True])
def test_text_copy_holds_visible_words_and_no_pictures(tmp_path, in_drawing):
    from pypdf import PdfReader
    from cps.services import pdf_scan

    copy = tmp_path / "copy.pdf"
    assert pdf_scan.check(_pdf(tmp_path / "scan.pdf", in_drawing=in_drawing), copy) == pdf_scan.TEXT_ONLY

    for page in PdfReader(str(copy)).pages:
        assert WORDS in page.extract_text()
        drawn = page.get_contents().get_data()
        for _holder, _name, drawing in pdf_scan._xobjects(page, "/Form"):
            drawn += drawing.get_data()
        assert b"3 Tr" not in drawn  # calibre leaves invisible text out
        assert list(pdf_scan._xobjects(page, "/Image")) == []


def test_only_heavy_scans_are_singled_out(tmp_path):
    from cps.services import pdf_scan

    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"%PDF-1.4 nothing here")
    assert pdf_scan.check(_pdf(tmp_path / "pictures.pdf", words="")) == pdf_scan.NO_TEXT
    assert pdf_scan.check(_pdf(tmp_path / "small.pdf", side=2000)) == pdf_scan.CONVERTIBLE
    assert pdf_scan.check(_pdf(tmp_path / "jpeg.pdf", image_filter="/DCTDecode")) == pdf_scan.CONVERTIBLE
    assert pdf_scan.check(broken) == pdf_scan.CONVERTIBLE


@pytest.fixture
def convert(monkeypatch, tmp_path):
    from cps.tasks import convert as convert_mod

    temp = tmp_path / "temp"
    temp.mkdir()
    sources = []
    monkeypatch.setattr(convert_mod, "get_temp_dir", lambda: str(temp))
    monkeypatch.setattr(convert_mod, "config", types.SimpleNamespace(
        config_embed_metadata=False, config_calibre="", config_converterpath="/usr/bin/ebook-convert"))

    def fake_process_open(command, *_args, **_kwargs):
        sources.append((command[1], Path(command[1]).exists()))
        return types.SimpleNamespace(returncode=0, stdout=io.BytesIO(b""), stderr=io.BytesIO(b""),
                                     wait=lambda timeout=None: 0, poll=lambda: 0)

    monkeypatch.setattr(convert_mod, "process_open", fake_process_open)

    def run(pdf):
        stem = str(pdf)[:-len(".pdf")]
        task = convert_mod.TaskConvert(stem, 1, "msg", {}, None)
        result = task._convert_calibre(stem, ".pdf", ".epub", False)
        assert list(temp.iterdir()) == []  # no copy left behind
        return result, sources

    return run


def test_converting_a_heavy_scan_uses_its_words(convert, tmp_path):
    scan = _pdf(tmp_path / "scan.pdf")
    (status, _message), [(source, existed)] = convert(scan)
    assert status == 0 and existed and source != str(scan)


def test_converting_a_heavy_scan_without_words_fails_at_once(convert, tmp_path):
    (status, message), sources = convert(_pdf(tmp_path / "scan.pdf", words=""))
    assert status == 1 and message and sources == []


def test_an_ordinary_pdf_is_converted_as_it_is(convert, tmp_path):
    pdf = _pdf(tmp_path / "small.pdf", side=2000)
    (status, _message), [(source, _existed)] = convert(pdf)
    assert status == 0 and source == str(pdf)


@pytest.mark.parametrize("heavy", [True, False])
def test_importing_a_heavy_scan_skips_conversion(monkeypatch, tmp_path, heavy):
    import ingest_processor

    source = _pdf(tmp_path / "scan.pdf", side=60000 if heavy else 2000)
    converted = tmp_path / "scan.epub"
    converted.write_bytes(b"epub")
    calls = {"imported": [], "converted": 0}

    def convert_book():
        calls["converted"] += 1
        return True, str(converted)

    processor = types.SimpleNamespace(
        filepath=str(source), filename=source.name, input_format="pdf", target_format="epub",
        tmp_conversion_dir=str(tmp_path / "tmp"), ingest_ignored_formats=[], convert_ignored_formats=[],
        convert_retained_formats=[], cwa_settings={"ingest_timeout_minutes": 1}, is_target_format=False,
        auto_convert_on=True, can_convert=True, last_added_book_id=None,
        is_file_in_use=lambda timeout=None: True, is_supported_audiobook=lambda: False,
        convert_book=convert_book, set_library_permissions=lambda: None, delete_current_file=lambda: None,
        add_book_to_library=lambda path, **_kwargs: calls["imported"].append(path))
    monkeypatch.setattr(ingest_processor, "NewBookProcessor", lambda _path: processor)
    monkeypatch.setattr(ingest_processor, "initialize_runtime", lambda: True)
    monkeypatch.setattr(ingest_processor, "_acquire_process_lock_or_exit", lambda: None)

    assert ingest_processor.main(str(source)) == 0
    assert calls == ({"imported": [str(source)], "converted": 0} if heavy
                     else {"imported": [str(converted)], "converted": 1})
