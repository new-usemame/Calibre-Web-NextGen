# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Converting to KEPUB must leave the library's EPUB where it is.

The conversion works on an exported copy with the metadata embedded, and removes
that copy afterwards. When the export times out, fails or finds both export
slots taken, it works on the library file itself, which must not be removed.
"""

import zipfile
from types import SimpleNamespace

import pytest

import cps.helper  # noqa: F401 - establish the application's normal import order
from cps.tasks import convert


def _kepub(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", "<container/>")


@pytest.fixture
def convert_book(tmp_path, monkeypatch):
    library, exports = tmp_path / "library", tmp_path / "exports"
    library.mkdir()
    exports.mkdir()
    (library / "book.epub").write_bytes(b"the only copy")

    def run(exported, writes_kepub=True, exit_code=0):
        def kepubify(command, *_args, **_kwargs):
            # The real binary writes <name>.kepub.epub into the folder after -o.
            source, folder = command[1], command[3]
            name = source.rsplit("/", 1)[-1][:-len(".epub")]
            if writes_kepub:
                _kepub(f"{folder}/{name}.kepub.epub")
            return SimpleNamespace(returncode=exit_code)

        def export(_book_id, _book_format):
            if not exported:
                return None, None
            (exports / "copy.epub").write_bytes(b"copy with metadata")
            return str(exports), "copy"

        monkeypatch.setattr(convert.config, "config_embed_metadata", True, raising=False)
        monkeypatch.setattr(convert.config, "config_binariesdir", "/usr/bin", raising=False)
        monkeypatch.setattr(convert.config, "config_kepubifypath", "/bin/kepubify", raising=False)
        monkeypatch.setattr(convert.helper, "do_calibre_export", export)
        monkeypatch.setattr(convert, "process_open", kepubify)
        monkeypatch.setattr(convert, "stream_process_output", lambda *_a, **_k: [])
        monkeypatch.setattr(convert, "normalize_kepub_package", lambda *_a, **_k: None)
        task = convert.TaskConvert(str(library / "book"), 1, "convert", {}, None)
        monkeypatch.setattr(task, "_book_has_annotations", lambda: True)
        check, _error = task._convert_kepubify(str(library / "book"), ".epub", ".kepub")
        return check, library, exports

    return run


@pytest.mark.unit
@pytest.mark.parametrize("writes_kepub, exit_code, expected",
                         [(True, 0, 0), (False, 0, 1), (False, 2, 2)],
                         ids=["converted", "no output", "kepubify failed"])
def test_the_library_epub_survives_when_the_export_failed(convert_book, writes_kepub, exit_code, expected):
    check, library, _exports = convert_book(False, writes_kepub, exit_code)

    assert check == expected
    assert (library / "book.epub").read_bytes() == b"the only copy"
    assert (library / "book.kepub").exists() is (expected == 0)


@pytest.mark.unit
def test_the_exported_copy_is_cleaned_up(convert_book):
    check, library, exports = convert_book(True)

    assert check == 0
    assert (library / "book.epub").read_bytes() == b"the only copy"
    assert (library / "book.kepub").exists()
    assert list(exports.iterdir()) == []
