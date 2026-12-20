# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SPA comic byte paths obey the same viewer role as /show and /read."""
from io import BytesIO
from tarfile import SYMTYPE, TarInfo, open as open_tar
from types import SimpleNamespace
from zipfile import ZipFile
from unittest.mock import patch
import inspect

import flask
import pytest
from werkzeug.exceptions import Forbidden


@pytest.fixture
def comic_app():
    return flask.Flask(__name__)


@pytest.mark.unit
@pytest.mark.parametrize(("endpoint", "args"), [
    ("comic_info", (197,)),
    ("comic_page", (197, 0)),
])
@pytest.mark.parametrize(("viewer", "download", "allowed"), [
    pytest.param(False, True, False, id="download-only"),
    pytest.param(True, False, True, id="viewer-only"),
    pytest.param(True, True, True, id="viewer-and-download"),
])
def test_comic_content_uses_viewer_not_download_role(
        comic_app, endpoint, args, viewer, download, allowed):
    from cps.api import comic

    with comic_app.test_request_context("/api/v1/books/197/comic"):
        user = SimpleNamespace(
            role_viewer=lambda: viewer,
            role_download=lambda: download,
        )
        with patch.object(comic, "current_user", user), \
                patch.object(comic, "_comic_file", return_value=("/books/197.cbz", "cbz")) as comic_file, \
                patch.object(comic.os.path, "isfile", return_value=True), \
                patch.object(comic, "_list_pages", return_value=["001.jpg"]), \
                patch.object(comic, "_read_entry", return_value=b"page"):
            if allowed:
                response = inspect.unwrap(getattr(comic, endpoint))(*args)
                status = response.status_code if hasattr(response, "status_code") else response[1]
                assert status == 200
                comic_file.assert_called_once_with(197, None)
            else:
                with pytest.raises(Forbidden):
                    inspect.unwrap(getattr(comic, endpoint))(*args)
                comic_file.assert_not_called()


@pytest.mark.unit
def test_comic_metadata_and_images_use_the_selected_archive(comic_app, tmp_path, monkeypatch):
    from cps.api import comic

    with ZipFile(tmp_path / "comic.cbz", "w") as archive:
        archive.writestr("1.jpg", b"cbz page")
    with open_tar(tmp_path / "comic.cbt", "w") as archive:
        for number, image in enumerate((b"cbt first", b"cbt second"), 1):
            member = TarInfo(f"{number}.jpg")
            member.size = len(image)
            archive.addfile(member, BytesIO(image))
        link = TarInfo("1.jpg")
        link.type = SYMTYPE
        link.linkname = "2.jpg"
        archive.addfile(link)

    book = SimpleNamespace(path="", data=[
        SimpleNamespace(format="CBZ", name="comic"),
        SimpleNamespace(format="CBT", name="comic"),
    ])
    monkeypatch.setattr(comic.calibre_db, "get_filtered_book", lambda *args, **kwargs: book)
    monkeypatch.setattr(comic.config, "get_book_path", lambda: str(tmp_path))
    monkeypatch.setattr(comic, "current_user", SimpleNamespace(role_viewer=lambda: True))

    comic_app.add_url_rule("/comic", view_func=inspect.unwrap(comic.comic_info),
                           defaults={"book_id": 197})
    comic_app.add_url_rule("/comic/<int:page>", view_func=inspect.unwrap(comic.comic_page),
                           defaults={"book_id": 197})
    client = comic_app.test_client()

    assert client.get("/comic").json == {"pages": 1, "format": "cbz"}
    assert client.get("/comic/0").data == b"cbz page"
    assert client.get("/comic?format=cbt").json == {"pages": 2, "format": "cbt"}
    assert client.get("/comic/0?format=cbt").data == b"cbt first"
    assert client.get("/comic/1?format=cbt").data == b"cbt second"
    assert client.get("/comic/1?format=cbz").status_code == 404
    for suffix in ("cbr", "pdf", ""):
        assert client.get("/comic", query_string={"format": suffix}).status_code == 404
        assert client.get("/comic/0", query_string={"format": suffix}).status_code == 404
