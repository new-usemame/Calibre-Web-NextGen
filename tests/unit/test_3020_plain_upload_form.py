# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A form upload without the upload widget must end on a page, not on JSON (#3020)."""
import io

import pytest

from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

PAGE = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
WIDGET = {"Accept": "*/*", "X-Requested-With": "XMLHttpRequest"}


@pytest.fixture
def uploader(monkeypatch, tmp_path):
    from cps import constants, editbooks
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    world.app.register_blueprint(editbooks.editbook)
    for path, endpoint in (("/", "web.index"), ("/tasks", "tasks.get_tasks_status")):
        world.app.add_url_rule(path, endpoint, lambda: "page")
    ingest = tmp_path / "ingest"
    ingest.mkdir()
    monkeypatch.setattr(editbooks, "_ensure_ingest_dir_writable", lambda **_kw: None)
    monkeypatch.setattr(editbooks, "_get_ingest_path",
                        lambda upload, prefix_parts: str(ingest / "book.epub"))
    monkeypatch.setattr(editbooks.WorkerThread, "add", lambda *_a, **_kw: None)
    monkeypatch.setattr(editbooks.config, "config_uploading", 1, raising=False)
    monkeypatch.setattr(editbooks.config, "config_upload_formats", "epub", raising=False)
    monkeypatch.setattr(editbooks.config, "config_check_extensions", False, raising=False)
    user = world.add_user("alice")
    user.role |= constants.ROLE_UPLOAD | constants.ROLE_EDIT
    world.session.commit()
    book = object()
    monkeypatch.setattr(editbooks.calibre_db, "get_book", lambda book_id: book if book_id == 7 else None)
    client = world.browser("alice")

    def send(field, name, headers, **extra):
        return client.post("/upload", headers=headers, content_type="multipart/form-data",
                           data={field: (io.BytesIO(b"book"), name), **extra})
    yield send
    world.close()


CASES = [
    ("btn-upload", "book.epub", {}, "/tasks"),
    ("btn-upload", "notes.exe", {}, "/"),
    ("btn-upload-format", "book.epub", {"book_id": "7"}, "/admin/book/7"),
    ("btn-upload-format", "notes.exe", {"book_id": "7"}, "/admin/book/7"),
    ("btn-upload-format", "book.epub", {"book_id": "x"}, "/"),
]


@pytest.mark.parametrize("field,name,extra,target", CASES)
def test_plain_form_is_redirected_and_the_widget_keeps_its_json(uploader, field, name, extra, target):
    page = uploader(field, name, PAGE, **extra)
    assert page.status_code == 303
    assert page.headers["Location"] == target

    for headers in (WIDGET, {"Accept": "*/*"}):  # the widget, and a script
        answer = uploader(field, name, headers, **extra)
        assert (answer.status_code, answer.get_json()) == (200, {"location": target})
