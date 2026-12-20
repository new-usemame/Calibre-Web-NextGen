# SPDX-License-Identifier: GPL-3.0-or-later
"""Upload type checks work on native Windows with the bundled libmagic."""
import io
import sys
import zipfile

import pytest

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(sys.platform != "win32", reason="the bundled libmagic is Windows-only"),
]


def _epub():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("META-INF/container.xml", "<container/>")
    buffer.seek(0)
    return buffer


def test_upload_check_accepts_a_book_and_refuses_a_program():
    from cps import file_helper

    assert file_helper.error is None
    assert file_helper.validate_mime_type(_epub(), ["epub"])
    assert not file_helper.validate_mime_type(io.BytesIO(b"MZ" + b"\0" * 512), ["epub"])
