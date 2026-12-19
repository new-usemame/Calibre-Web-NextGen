# SPDX-License-Identifier: GPL-3.0-or-later
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cps import gdriveutils


@pytest.mark.parametrize("target_id", ["source", "destination"])
def test_moving_one_book_keeps_its_original_author_folder(monkeypatch, target_id):
    service = Mock()
    drive = SimpleNamespace(auth=SimpleNamespace(service=service))
    monkeypatch.setattr(gdriveutils.Gdrive, "Instance", lambda: SimpleNamespace(drive=drive))
    monkeypatch.setattr(gdriveutils, "getDrive", lambda _: drive)
    monkeypatch.setattr(gdriveutils, "deleteDatabaseEntry", Mock())
    monkeypatch.setattr(gdriveutils, "getEbooksFolderId", lambda _: "library")
    target = {"id": target_id, "title": "Existing Author"}
    monkeypatch.setattr(gdriveutils, "getFolderInFolder", lambda *_: target)
    monkeypatch.setattr(gdriveutils, "getFileFromEbooksFolder", lambda *_, **__: target)
    service.children.return_value.list.return_value.execute.return_value = {
        "items": [{"id": "book"}], "nextPageToken": "more-books",
    }

    book_folder = {"id": "book", "parents": [{"id": "source"}]}
    resolved = gdriveutils.moveGdriveFolderRemote(book_folder, "EXISTING AUTHOR", single_book=True)
    service.files.return_value.delete.assert_not_called()
    update = service.files.return_value.update
    if target_id == "source":
        update.assert_not_called()
    else:
        update.assert_called_once_with(fileId="book", addParents="destination",
                                       removeParents="source", fields="id, parents")
        update.return_value.execute.assert_called_once()
    assert resolved == "Existing Author"
