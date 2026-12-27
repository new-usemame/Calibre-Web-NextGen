# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the Calibre library is (#584, admin only).

Another library means that everything people stored with their books goes, so the
page first shows what is at a path, and saving another library has to say so.
"""
import os
import re
import sqlite3
from contextlib import closing
from urllib.parse import quote

from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import config, constants, content_server
from ..admin import feature_support, save_library_location
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin


def _look(path):
    """What is at ``path``. Read-only: looking at a library must not change it."""
    file = os.path.join(path, "metadata.db")
    if not path or not os.path.isfile(file):
        return {"found": False}
    try:
        with closing(sqlite3.connect("file:%s?mode=ro" % quote(file), uri=True, timeout=5)) as library:
            books = library.execute("SELECT COUNT(*) FROM books").fetchone()[0]
            uuid = library.execute("SELECT uuid FROM library_id").fetchone()[0]
    except (sqlite3.Error, TypeError):
        return {"found": True, "readable": False}
    return {"found": True, "readable": True, "books": books, "in_use": uuid == (config.config_calibre_uuid or uuid),
            "writable": os.access(file, os.W_OK)}


def _folder(value):
    return re.sub(r"[\\/]+(metadata\.db)?$", "", str(value or "").strip(), flags=re.IGNORECASE)


def _location():
    path = config.config_calibre_dir or ""
    return {
        "path": path, "library": _look(path),
        "locked": constants.library_location_is_automounted(),
        "books_elsewhere": bool(config.config_calibre_split), "books_path": config.config_calibre_split_dir or "",
        "content_server": bool(content_server.setting("config_calibre_server_enabled")),
        "google_drive": bool(feature_support["gdrive"]),
    }


@api_v1.route("/admin/library-location")
@login_required_if_no_ano
def admin_library_location():
    guard = _require_admin()
    return guard or jsonify(_location())


@api_v1.route("/admin/library-location/check", methods=["POST"])
@login_required_if_no_ano
def admin_check_library_location():
    guard = _require_admin()
    if guard:
        return guard
    path = _folder((request.get_json(silent=True) or {}).get("path"))
    return jsonify({"path": path, **_look(path)})


@content_server.configuration_update(on_busy=lambda: _("Library maintenance is running; try again when it finishes."))
def _save(values, another):
    return save_library_location(values, another, True)


@api_v1.route("/admin/library-location", methods=["POST"])
@login_required_if_no_ano
def admin_save_library_location():
    guard = _require_admin()
    if guard:
        return guard
    data = request.get_json(silent=True) or {}
    path = config.config_calibre_dir if constants.library_location_is_automounted() else _folder(data.get("path"))
    elsewhere, books_path = bool(data.get("books_elsewhere")), str(data.get("books_path") or "").strip()
    if elsewhere and content_server.setting("config_calibre_server_enabled"):
        return _err("content_server", _("Disable the Calibre content server before enabling split library mode."), 409)
    if elsewhere and not os.path.isdir(books_path):
        return _err("books_path", _("Books path not valid"), 400)
    found = _look(path)
    if not found.get("readable"):
        return _err("path", _("DB Location is not Valid, Please Enter Correct Path"), 400)
    if not found["in_use"] and data.get("another_library") is not True:
        return _err("another_library", "This is another library. Confirm that everything stored with the books goes.", 409)
    error = _save({"config_calibre_dir": path, "config_calibre_split": "on" if elsewhere else "",
                   "config_calibre_split_dir": books_path}, not found["in_use"])
    if error:
        config.load()
        return _err("not_saved", error, 400)
    return jsonify(_location())
