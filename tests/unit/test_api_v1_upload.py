# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for /api/v1 upload — role/auth gating and per-file queue/error
collection. The ingest helpers + worker are mocked; this pins the endpoint's
own gating and result aggregation."""
import inspect
import io
import json
import flask
import pytest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock, mock_open


def _ctx(files=None, **fields):
    app = flask.Flask(__name__)
    app.config["WTF_CSRF_ENABLED"] = False
    data = fields
    if files:
        data["file"] = files
    return app.test_request_context(
        "/api/v1/upload", method="POST", data=data, content_type="multipart/form-data")


def _uploader(role_upload=True, anon=False):
    return SimpleNamespace(is_authenticated=True, is_anonymous=anon,
                           role_upload=lambda: role_upload, role_download=lambda: True, id=1,
                           name="uploader", has_own_library=True)


def _cfg(uploading=1):
    """A config with the admin's "Enable Uploads" switch ON (#1288).

    ``uploads_enabled`` fails closed on an absent ``config_uploading`` (see
    ``config_sql.uploads_enabled`` — a config object without it is a defect, not
    consent), so every test below that means to exercise something *past* the
    switch has to say so explicitly. Without it the endpoint 403s before it ever
    reaches the no-files, per-file-validation or ingest-writability paths these
    tests are actually about. The switch itself is pinned in
    ``test_1288_upload_config_gate.py``.

    Patched per-test rather than read off the module: ``cps.api.upload.config``
    is a shared object, so leaving it unpatched makes the outcome depend on
    whatever ran earlier in the same xdist worker.
    """
    return SimpleNamespace(config_uploading=uploading,
                           config_upload_formats="epub,pdf")


@pytest.mark.unit
def test_upload_anonymous_401():
    from cps.api import upload as mod
    with _ctx(files=[(io.BytesIO(b"x"), "a.epub")]):
        with patch.object(mod, "current_user", _uploader(anon=True)):
            resp = inspect.unwrap(mod.upload_books)()
    assert resp[1] == 401


@pytest.mark.unit
def test_upload_requires_upload_role():
    from cps.api import upload as mod
    with _ctx(files=[(io.BytesIO(b"x"), "a.epub")]):
        with patch.object(mod, "current_user", _uploader(role_upload=False)):
            resp = inspect.unwrap(mod.upload_books)()
    assert resp[1] == 403


@pytest.mark.unit
def test_upload_no_files_400():
    from cps.api import upload as mod
    with _ctx(files=None):
        with patch.object(mod, "current_user", _uploader()), \
             patch.object(mod, "config", _cfg()), \
             patch.object(mod, "_ensure_ingest_dir_writable", return_value=None):
            resp = inspect.unwrap(mod.upload_books)()
    assert resp[1] == 400


@pytest.mark.unit
@pytest.mark.parametrize("fields,tag_uploads,tags,expected_tags", [
    ({}, False, None, None),
    ({"kindle_owner_id": "1"}, False, "", None),
    ({}, True, "", ["user/Doe Jane"]),
    ({}, False, " To  review, new,, NEW ", ["To review", "new"]),
    ({}, True, "To review", ["To review", "user/Doe Jane"]),
])
def test_upload_valid_file_queued(fields, tag_uploads, tags, expected_tags):
    from cps import editbooks
    from cps.api import upload as mod

    cfg = _cfg()
    cfg.config_kindle_usb_enabled = True
    cfg.config_upload_user_tag = tag_uploads
    cfg.config_upload_tags = tags
    uploader = _uploader()
    uploader.name = "Doe, Jane"  # a comma would split the tag in two
    with _ctx(files=[(io.BytesIO(b"data"), "book.epub")], **fields):
        with patch.object(mod, "current_user", uploader), \
             patch.object(editbooks, "current_user", uploader), \
             patch.object(editbooks, "config", cfg), \
             patch.object(mod, "_ensure_ingest_dir_writable", return_value=None), \
             patch.object(mod, "_validate_uploaded_file", return_value=True), \
             patch.object(mod, "_get_ingest_path", return_value="/ingest/new/book.epub"), \
             patch.object(mod, "_save_to_ingest_atomic_rename",
                          return_value=("/ingest/tmp", "/ingest/new/book.epub")), \
             patch("builtins.open", mock_open()) as manifest_open, \
             patch.object(mod, "os") as mock_os, \
             patch.object(mod, "WorkerThread") as worker, \
             patch.object(mod, "config", cfg):
            resp = inspect.unwrap(mod.upload_books)()
    body = json.loads(resp.get_data())
    assert body["queued"] == ["book.epub"]
    assert body["errors"] == []
    assert mock_os.replace.called and worker.add.called
    manifest_open.assert_called_once_with("/ingest/new/book.epub.cwa.json", "w", encoding="utf-8")
    manifest = json.loads("".join(
        call.args[0] for call in manifest_open().write.call_args_list
    ))
    assert manifest["uploader_user_id"] == 1
    assert manifest["uploader_personal_library"] is True
    assert manifest.get("tags") == expected_tags


@pytest.mark.unit
def test_upload_invalid_file_reported_not_queued():
    from cps.api import upload as mod
    with _ctx(files=[(io.BytesIO(b"data"), "book.exe")]):
        with patch.object(mod, "current_user", _uploader()), \
             patch.object(mod, "_ensure_ingest_dir_writable", return_value=None), \
             patch.object(mod, "_validate_uploaded_file", return_value=False), \
             patch.object(mod, "WorkerThread") as worker, \
             patch.object(mod, "config", _cfg()):
            resp = inspect.unwrap(mod.upload_books)()
    body = json.loads(resp.get_data())
    assert body["queued"] == []
    assert body["errors"][0]["filename"] == "book.exe"
    assert not worker.add.called


@pytest.mark.unit
def test_upload_ingest_unwritable_500():
    from cps.api import upload as mod
    with _ctx(files=[(io.BytesIO(b"x"), "a.epub")]):
        with patch.object(mod, "current_user", _uploader()), \
             patch.object(mod, "config", _cfg()), \
             patch.object(mod, "_ensure_ingest_dir_writable", side_effect=PermissionError("ro")):
            resp = inspect.unwrap(mod.upload_books)()
    assert resp[1] == 500
    assert json.loads(resp[0].get_data())["error"]["code"] == "ingest_unwritable"



@pytest.mark.unit
@pytest.mark.parametrize(("owner", "enabled", "download", "code"), [
    ("2", True, True, "kindle_account_changed"),
    ("1", False, True, "kindle_usb_disabled"),
    ("1", True, False, "forbidden"),
])
def test_kindle_import_refuses_revoked_or_changed_account(owner, enabled, download, code):
    from cps.api import upload as mod

    user = _uploader()
    user.role_download = lambda: download
    cfg = _cfg()
    cfg.config_kindle_usb_enabled = enabled
    with _ctx(files=[(io.BytesIO(b"book"), "book.epub")], kindle_owner_id=owner):
        with patch.object(mod, "current_user", user), patch.object(mod, "config", cfg), \
             patch.object(mod, "_ensure_ingest_dir_writable", side_effect=PermissionError()) as ingest:
            resp = inspect.unwrap(mod.upload_books)()

    assert resp[0].get_json()["error"]["code"] == code
    ingest.assert_not_called()
