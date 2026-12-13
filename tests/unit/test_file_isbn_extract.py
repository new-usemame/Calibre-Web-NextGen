"""ISBN extraction from a book's stored text format is bounded and read-only."""
from types import SimpleNamespace
import os
import sys
import zipfile

import pytest


_ISOLATED_PLATFORM = sys.platform.startswith("linux") or sys.platform == "win32"


def _isbn13(prefix12):
    checksum = sum(int(digit) * (1 if index % 2 == 0 else 3)
                   for index, digit in enumerate(prefix12))
    return prefix12 + str((10 - checksum % 10) % 10)


def _epub(path, chapters):
    manifest = []
    spine = []
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/", b"")
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OPS/package.opf"/></rootfiles></container>',
        )
        for index, text in enumerate(chapters):
            item_id = f"chapter-{index}"
            href = f"text/chapter-{index}.xhtml"
            manifest.append(f'<item id="{item_id}" href="{href}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="{item_id}"/>')
            archive.writestr(
                f"OPS/{href}",
                f"<html xmlns='http://www.w3.org/1999/xhtml'><body><p>{text}</p></body></html>",
            )
        archive.writestr(
            "OPS/package.opf",
            '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
            + "".join(manifest)
            + "</manifest><spine>" + "".join(spine) + "</spine></package>",
        )


@pytest.mark.unit
@pytest.mark.skipif(not _ISOLATED_PLATFORM, reason="parser isolation is Linux/Windows-only")
def test_epub_returns_only_checksum_valid_candidates_in_front_back_remaining_order(tmp_path, monkeypatch):
    from cps.services import isbn_extract

    identifiers = [_isbn13(f"978{i:09d}") for i in range(16)]
    # This 13-digit value has the right prefix and length but the wrong check digit.
    bad_isbn = identifiers[0][:-1] + str((int(identifiers[0][-1]) + 1) % 10)
    book_dir = tmp_path / "Author" / "A Book"
    book_dir.mkdir(parents=True)
    path = book_dir / "A Book.epub"
    # Invalid candidates are omitted without hiding a nearby valid one.
    chapter_texts = [f"Chapter {i}. " + (f"ISBN {bad_isbn}. " if i == 0 else "")
                     + f"ISBN {isbn}." for i, isbn in enumerate(identifiers)]
    _epub(path, chapter_texts)
    book = SimpleNamespace(
        id=42, path="Author/A Book", data=[SimpleNamespace(name="A Book", format="EPUB")],
        identifiers=[SimpleNamespace(type="asin", val="B000000000")],
    )
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(tmp_path))

    result = isbn_extract.extract_candidates(book)

    expected_indexes = list(range(10)) + [15, 14, 13, 12, 11, 10]
    assert [item["isbn"] for item in result["candidates"]] == [identifiers[i] for i in expected_indexes]
    assert all(item["format"] == "epub" and "Chapter" in item["context"]
               for item in result["candidates"])
    assert result["available"] is True
    assert result["scanned_formats"] == ["epub"]
    assert bad_isbn not in {item["isbn"] for item in result["candidates"]}
    assert [(item.type, item.val) for item in book.identifiers] == [("asin", "B000000000")]


@pytest.mark.unit
@pytest.mark.skipif(not _ISOLATED_PLATFORM, reason="parser isolation is Linux/Windows-only")
def test_txt_format_extracts_candidate_and_marks_unsupported_formats(tmp_path, monkeypatch):
    from cps.services import isbn_extract

    book_dir = tmp_path / "A" / "B"
    book_dir.mkdir(parents=True)
    (book_dir / "B.txt").write_text("Publisher data: ISBN-13 978-0-306-40615-7", encoding="utf-8")
    book = SimpleNamespace(
        path="A/B",
        data=[SimpleNamespace(name="B", format="TXT"), SimpleNamespace(name="B", format="MOBI")],
    )
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(tmp_path))

    result = isbn_extract.extract_candidates(book)

    assert result["available"] is True
    assert result["candidates"] == [{
        "isbn": "9780306406157", "type": "isbn13",
        "context": "Text: Publisher data: ISBN-13 978-0-306-40615-7", "format": "txt",
    }]
    assert result["unsupported_formats"] == ["MOBI"]
    assert result["unavailable_formats"] == []


@pytest.mark.unit
@pytest.mark.skipif(not _ISOLATED_PLATFORM, reason="parser isolation is Linux/Windows-only")
def test_pdf_format_uses_bounded_child_parser(tmp_path, monkeypatch):
    from cps.services import isbn_extract

    fixture = os.path.join(os.path.dirname(__file__), "..", "fixtures", "sample_books",
                           "three_page_sample.pdf")
    library = tmp_path / "library"
    book_dir = library / "A" / "PDF"
    book_dir.mkdir(parents=True)
    with open(fixture, "rb") as source:
        (book_dir / "PDF.pdf").write_bytes(source.read())
    book = SimpleNamespace(path="A/PDF", data=[SimpleNamespace(name="PDF", format="PDF")])
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(library))

    result = isbn_extract.extract_candidates(book)

    assert result["available"] is True
    assert result["scanned_formats"] == ["pdf"]
    assert result["failed_formats"] == []
    assert result["candidates"] == []
    assert result["truncated"] is False


@pytest.mark.unit
def test_pdf_sampling_reaches_actual_last_page_after_page_cap(monkeypatch):
    import sys as runtime_sys
    from types import ModuleType
    from cps.services import isbn_extract_worker

    last_isbn = "9780306406157"

    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    fake_pypdf = ModuleType("pypdf")
    fake_pypdf.PdfReader = lambda _stream, strict=False: type(
        "Reader", (), {"pages": [Page("") for _ in range(252 - 1)] + [Page(last_isbn)]}
    )()
    monkeypatch.setitem(runtime_sys.modules, "pypdf", fake_pypdf)
    candidates = {}

    truncated = isbn_extract_worker._scan_pdf(object(), "PDF", candidates)

    assert truncated is True
    assert candidates[last_isbn]["context"].startswith("Page 252:")


@pytest.mark.unit
def test_epub_sampling_uses_actual_back_chapters_before_scan_cap(tmp_path):
    from cps.services import isbn_extract_worker

    isbn = "9780306406157"
    path = tmp_path / "Long.epub"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("META-INF/container.xml",
                         '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                         '<rootfiles><rootfile full-path="package.opf"/></rootfiles></container>')
        manifest = []
        spine = []
        for index in range(252):
            item_id = f"c{index}"
            href = f"c{index}.xhtml"
            manifest.append(f'<item id="{item_id}" href="{href}" media-type="application/xhtml+xml"/>')
            spine.append(f'<itemref idref="{item_id}"/>')
            body = f"ISBN {isbn}" if index == 251 else "No identifier here"
            archive.writestr(href, f"<html><body><p>{body}</p></body></html>")
        archive.writestr("package.opf", '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
                         + "".join(manifest) + "</manifest><spine>" + "".join(spine)
                         + "</spine></package>")
    candidates = {}

    with open(path, "rb") as stream:
        truncated = isbn_extract_worker._scan_epub(stream, "EPUB", candidates)

    assert truncated is True
    assert candidates[isbn]["context"].startswith("Chapter c251.xhtml:")


@pytest.mark.unit
@pytest.mark.skipif(sys.platform != "linux", reason="resource limits are Linux-only")
def test_parser_child_fails_closed_when_resource_limits_cannot_be_installed(monkeypatch, capsys):
    import io
    import json
    import resource
    from cps.services import isbn_extract_worker

    def deny_limits(*_args):
        raise OSError("resource limit denied")

    monkeypatch.setattr(resource, "setrlimit", deny_limits)
    monkeypatch.setattr(isbn_extract_worker.sys, "stdin",
                        type("Stdin", (), {"buffer": io.BytesIO(b"{}")})())
    isbn_extract_worker.main()

    output = json.loads(capsys.readouterr().out)
    assert output["sandboxed"] is False
    assert output["scanned_formats"] == []
    assert output["candidates"] == []


@pytest.mark.unit
@pytest.mark.skipif(os.name != "posix", reason="symlink semantics are POSIX-only")
def test_local_symlink_escape_is_rejected_before_the_worker_runs(tmp_path, monkeypatch):
    from cps.services import isbn_extract

    library = tmp_path / "library"
    book_dir = library / "A" / "B"
    book_dir.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("ISBN 9780306406157", encoding="utf-8")
    link = book_dir / "B.txt"
    link.symlink_to(outside)
    book = SimpleNamespace(path="A/B", data=[SimpleNamespace(name="B", format="TXT")])
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(library))
    monkeypatch.setattr(isbn_extract.sys, "platform", "linux")

    with pytest.raises(isbn_extract.ISBNExtractionError, match="unsafe_book_path"):
        isbn_extract.extract_candidates(book)


@pytest.mark.unit
def test_oversized_local_format_is_not_opened_by_parser(tmp_path, monkeypatch):
    from cps.services import isbn_extract

    library = tmp_path / "library"
    book_dir = library / "A" / "B"
    book_dir.mkdir(parents=True)
    path = book_dir / "B.txt"
    path.write_bytes(b"x")
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(library))
    monkeypatch.setattr(isbn_extract, "MAX_INPUT_BYTES", 0)
    monkeypatch.setattr(isbn_extract.sys, "platform", "linux")
    book = SimpleNamespace(path="A/B", data=[SimpleNamespace(name="B", format="TXT")])

    result = isbn_extract.extract_candidates(book)

    assert result["available"] is False
    assert result["unavailable_formats"] == ["TXT"]
    assert result["candidates"] == []


@pytest.mark.unit
def test_google_drive_source_is_explicitly_unavailable(monkeypatch):
    from cps.services import isbn_extract

    monkeypatch.setattr(isbn_extract.config, "config_use_google_drive", True, raising=False)
    with pytest.raises(isbn_extract.ISBNExtractionError, match="unsupported_storage"):
        isbn_extract.extract_candidates(SimpleNamespace(data=[]))


@pytest.mark.unit
@pytest.mark.parametrize("name", [
    "CON", "con", "CON.txt", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9",
    "CONIN$", "CONOUT$", "A:B", "stream:ads", "trailing.", "trailing ",
])
def test_windows_device_and_stream_names_are_rejected(name):
    from cps.services import isbn_extract

    assert isbn_extract._windows_name_is_safe(name) is False


@pytest.mark.unit
@pytest.mark.parametrize("name", ["COM10", "LPT0", "A Book", "Author - Title", "delete"])
def test_ordinary_windows_book_names_are_accepted(name):
    from cps.services import isbn_extract

    assert isbn_extract._windows_name_is_safe(name) is True


@pytest.mark.unit
@pytest.mark.skipif(sys.platform != "win32", reason="Windows path rules are Windows-only")
@pytest.mark.parametrize("name", ["A:B", "CON", "trailing."])
def test_windows_unsafe_book_names_are_rejected_before_opening(tmp_path, monkeypatch, name):
    from cps.services import isbn_extract

    book = SimpleNamespace(
        path="Author/Book",
        data=[SimpleNamespace(name=name, format="TXT")],
    )
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(tmp_path))

    with pytest.raises(isbn_extract.ISBNExtractionError, match="unsafe_book_path"):
        isbn_extract.extract_candidates(book)


@pytest.mark.unit
@pytest.mark.parametrize("book_path", ["/absolute", "..", "A/../../B", "A\\..\\B"])
def test_absolute_and_parent_book_paths_are_rejected(tmp_path, monkeypatch, book_path):
    from cps.services import isbn_extract

    book = SimpleNamespace(
        path=book_path,
        data=[SimpleNamespace(name="Book", format="TXT")],
    )
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(tmp_path))

    with pytest.raises(isbn_extract.ISBNExtractionError, match="unsafe_book_path"):
        isbn_extract.extract_candidates(book)


@pytest.mark.unit
@pytest.mark.skipif(sys.platform != "win32", reason="Windows path rules are Windows-only")
@pytest.mark.parametrize("book_path", [
    "C:/evil", "C:evil", "//server/share", "\\\\server\\share",
    "Author/Book:stream",
])
def test_windows_absolute_and_stream_book_paths_are_rejected(tmp_path, monkeypatch, book_path):
    from cps.services import isbn_extract

    book = SimpleNamespace(
        path=book_path,
        data=[SimpleNamespace(name="Book", format="TXT")],
    )
    monkeypatch.setattr(isbn_extract.config, "get_book_path", lambda: str(tmp_path))

    with pytest.raises(isbn_extract.ISBNExtractionError, match="unsafe_book_path"):
        isbn_extract.extract_candidates(book)


@pytest.mark.unit
def test_candidate_api_returns_suggestions_without_applying_them(monkeypatch):
    from flask import Flask
    from cps.api import edit

    book = SimpleNamespace(id=42, identifiers=[SimpleNamespace(type="asin", val="B000000000")])
    payload = {
        "available": True,
        "candidates": [{"isbn": "9780306406157", "type": "isbn13",
                        "context": "Page 3: ISBN 9780306406157", "format": "pdf"}],
        "scanned_formats": ["pdf"], "unsupported_formats": [], "failed_formats": [], "truncated": False,
    }
    monkeypatch.setattr(edit, "_require_edit", lambda: None)
    monkeypatch.setattr(edit, "_editable_book", lambda _book_id: book)
    monkeypatch.setattr(edit.isbn_extract, "extract_candidates", lambda _book: payload)
    app = Flask(__name__)
    with app.test_request_context("/api/v1/books/42/isbn-candidates", method="POST"):
        response = edit.extract_isbn_candidates.__wrapped__(42)

    assert response.get_json() == payload
    assert [(item.type, item.val) for item in book.identifiers] == [("asin", "B000000000")]


@pytest.mark.unit
def test_candidate_api_checks_editor_and_book_visibility_before_reading(monkeypatch):
    from flask import Flask, jsonify
    from cps.api import edit

    app = Flask(__name__)
    with app.test_request_context("/api/v1/books/42/isbn-candidates", method="POST"):
        forbidden = (jsonify({"error": {"code": "forbidden"}}), 403)
        monkeypatch.setattr(edit, "_require_edit", lambda: forbidden)
        monkeypatch.setattr(edit.isbn_extract, "extract_candidates",
                            lambda _book: pytest.fail("must not read without metadata-edit permission"))
        response, status = edit.extract_isbn_candidates.__wrapped__(42)
        assert status == 403

        monkeypatch.setattr(edit, "_require_edit", lambda: None)
        monkeypatch.setattr(edit, "_editable_book", lambda _book_id: None)
        response, status = edit.extract_isbn_candidates.__wrapped__(42)
        assert status == 404


def _scan_text(text):
    from cps.services import isbn_extract_worker

    candidates = {}
    truncated = isbn_extract_worker._scan_text(text, "TXT", "Text", candidates)
    return list(candidates.values()), truncated


def _isbn10(prefix9):
    total = sum((10 - index) * int(digit) for index, digit in enumerate(prefix9))
    check = (11 - total % 11) % 11
    return prefix9 + ("X" if check == 10 else str(check))


@pytest.mark.unit
def test_scan_text_finds_labelled_isbn10_and_isbn13_in_text_order():
    candidates, truncated = _scan_text(
        "ISBN-10: 0-306-40615-2 then ISBN-13: 978-0-306-40615-7")

    assert truncated is False
    assert [(item["isbn"], item["type"], item["format"]) for item in candidates] == [
        ("0306406152", "isbn10", "txt"),
        ("9780306406157", "isbn13", "txt"),
    ]
    assert all(item["context"].startswith("Text: ") for item in candidates)


@pytest.mark.unit
def test_scan_text_rejects_unlabelled_isbn10():
    candidates, truncated = _scan_text("Order number 0306406152 shipped")

    assert candidates == []
    assert truncated is False


@pytest.mark.unit
def test_scan_text_does_not_read_an_isbn10_prefix_from_an_isbn13():
    candidates, _ = _scan_text("ISBN-13: 978-0-306-40615-7")

    assert [item["type"] for item in candidates] == ["isbn13"]


@pytest.mark.unit
def test_scan_text_rejects_isbn10_prefix_of_a_longer_separated_number():
    # Without the trailing separator lookahead this would yield 0306406152.
    candidates, _ = _scan_text("ISBN 0-306-40615-2-9")

    assert candidates == []


@pytest.mark.unit
def test_scan_text_keeps_both_forms_of_one_book():
    candidates, _ = _scan_text("ISBN 0-306-40615-2 / ISBN 978-0-306-40615-7")

    assert {item["isbn"] for item in candidates} == {"0306406152", "9780306406157"}
    assert {item["type"] for item in candidates} == {"isbn10", "isbn13"}


@pytest.mark.unit
def test_scan_text_deduplicates_repeated_values():
    candidates, _ = _scan_text("ISBN 0-306-40615-2 then ISBN 0-306-40615-2")

    assert [item["isbn"] for item in candidates] == ["0306406152"]


@pytest.mark.unit
def test_scan_text_accepts_lowercase_x_and_unicode_separators():
    candidates, _ = _scan_text("ISBN 0\u00a0306\u201340615\u20142 and ISBN 0-8044-2957-x")

    assert [(item["isbn"], item["type"]) for item in candidates] == [
        ("0306406152", "isbn10"),
        ("080442957X", "isbn10"),
    ]


@pytest.mark.unit
def test_scan_text_does_not_report_invalid_lookalikes():
    candidates, _ = _scan_text("ISBN 0-306-40615-3 and ISBN 978-0-306-40615-8")

    assert candidates == []


@pytest.mark.unit
def test_scan_text_does_not_let_repeated_duplicates_hide_a_later_isbn():
    candidates, _ = _scan_text(("ISBN 0-306-40615-2 " * 1000) + "ISBN 978-0-306-40615-7")

    assert [item["isbn"] for item in candidates] == ["0306406152", "9780306406157"]


@pytest.mark.unit
@pytest.mark.parametrize("text, expected", [
    ("ISBN 978 3023195 274", "9783023195274"),
    ("ISBN 978\u00a07495\u00a0288\u00a0311", "9787495288311"),
    ("ISBN 978\u00a05123308\u00a0059", "9785123308059"),
    ("ISBN 978\u00a037\u00a021178\u00a0159", "9783721178159"),
])
def test_scan_text_space_grouped_isbn13_does_not_yield_an_isbn10_prefix(text, expected):
    # The first ten digits of each value are a valid ISBN-10 by coincidence.
    candidates, _ = _scan_text(text)

    assert [(item["isbn"], item["type"]) for item in candidates] == [(expected, "isbn13")]


@pytest.mark.unit
def test_scan_text_space_grouped_isbn13_with_bad_checksum_yields_nothing():
    # Same digits as above with a wrong check digit: still one ISBN-13 attempt,
    # so its ISBN-10-valid prefix must not be reported either.
    candidates, _ = _scan_text("ISBN 978 3023195 275")

    assert candidates == []


@pytest.mark.unit
@pytest.mark.parametrize("text", [
    "ISBN 0-306-40615-2 2023",
    "ISBN 0 306 40615 2 and 2023",
    "ISBN-10: 0-306-40615-2 123 pages",
])
def test_scan_text_isbn10_followed_by_other_numbers_is_still_found(text):
    candidates, _ = _scan_text(text)

    assert [(item["isbn"], item["type"]) for item in candidates] == [("0306406152", "isbn10")]


@pytest.mark.unit
def test_scan_text_isbn10_label_gap_allows_layout_padding():
    candidates, _ = _scan_text("ISBN" + " " * 20 + "0-306-40615-2")

    assert [item["isbn"] for item in candidates] == ["0306406152"]


@pytest.mark.unit
@pytest.mark.parametrize("pad", [10_000, 50_000])
def test_scan_text_label_followed_by_long_whitespace_run_is_linear(pad):
    import time

    started = time.perf_counter()
    candidates, _ = _scan_text("ISBN" + " " * pad + "x")
    elapsed = time.perf_counter() - started

    assert candidates == []
    # The old pattern needed ~0.5 s at 10k and ~14 s at 50k spaces.
    assert elapsed < 0.5


@pytest.mark.unit
def test_epub_scan_reports_isbn10_and_isbn13_separately(tmp_path):
    from cps.services import isbn_extract_worker

    path = tmp_path / "Both.epub"
    _epub(path, ["ISBN-10: 0-306-40615-2", "ISBN-13: 978-0-306-40615-7"])
    candidates = {}

    with open(path, "rb") as stream:
        truncated = isbn_extract_worker._scan_epub(stream, "EPUB", candidates)

    assert truncated is False
    assert [(item["isbn"], item["type"], item["format"]) for item in candidates.values()] == [
        ("0306406152", "isbn10", "epub"),
        ("9780306406157", "isbn13", "epub"),
    ]
    assert all("Chapter " in item["context"] for item in candidates.values())


@pytest.mark.unit
def test_scan_text_caps_candidates_and_reports_truncation():
    values = [_isbn10(f"{index:09d}") for index in range(1, 22)]
    candidates, truncated = _scan_text(" ".join(f"ISBN {value}" for value in values))

    assert truncated is True
    assert len(candidates) == 20
    assert [item["isbn"] for item in candidates] == values[:20]
    assert all(item["type"] == "isbn10" for item in candidates)
