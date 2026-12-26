# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Choosing another library deletes what readers stored with their books: never without a yes."""
import inspect
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import flask
import pytest


def _library(folder, uuid):
    folder.mkdir()
    with sqlite3.connect(folder / "metadata.db") as db:
        db.execute("CREATE TABLE books (id INTEGER)")
        db.execute("CREATE TABLE library_id (uuid TEXT)")
        db.execute("INSERT INTO library_id VALUES (?)", (uuid,))
    db.close()
    return str(folder)


@pytest.mark.unit
def test_another_library_needs_a_yes_and_the_same_one_does_not(tmp_path):
    from cps.api import admin_library_location as mod
    here, moved, other = (_library(tmp_path / n, u) for n, u in (("here", "a"), ("moved", "a"), ("other", "b")))
    saved = []

    def post(**body):
        with flask.Flask(__name__).test_request_context("/", method="POST", json=body), \
                patch.object(mod, "_require_admin", lambda: None), patch.object(mod, "_", lambda s: s), \
                patch.object(mod.constants, "library_location_is_automounted", lambda: False), \
                patch.object(mod.content_server, "setting", lambda _key: False), \
                patch.object(mod, "config", SimpleNamespace(config_calibre_uuid="a", config_calibre_dir=here)), \
                patch.object(mod, "_location", dict), \
                patch.object(mod, "_save", lambda values, another: saved.append((values["config_calibre_dir"], another))):
            answer = inspect.unwrap(mod.admin_save_library_location)()
        return answer[1] if isinstance(answer, tuple) else json.loads(answer.get_data()) or 200

    assert post(path=other) == 409
    assert post(path=str(tmp_path)) == 400
    assert saved == []
    assert post(path=moved + "/metadata.db") == 200
    assert post(path=other, another_library=True) == 200
    assert saved == [(moved, False), (other, True)]
