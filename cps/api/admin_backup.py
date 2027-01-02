# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuration backups for administrators (#2957).

``cps/services/config_backup.py`` makes and reads the archives; this module is
the administrator-only door to it. Restoring one is a separate step.
"""
from functools import partial
import os

from flask import copy_current_request_context, jsonify, request, send_from_directory
from flask_babel import gettext as _

from . import api_v1
from .. import config, logger, ub
from ..cwa_db_loader import load_cwa_db
from ..services import config_backup, parallel
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin

log = logger.create()


def _where():
    cwa = load_cwa_db()
    app_db = ub.app_DB_path
    return config_backup.locations(
        app_db=app_db,
        cwa_db=os.path.join(cwa.default_db_dir(), cwa.DB_FILE),
        metadata_db=os.path.join(config.config_calibre_dir, "metadata.db") if config.config_calibre_dir else None,
        key_dir=os.path.dirname(app_db) if app_db else None,
    )


def _library():
    return {"dir": config.config_calibre_dir, "split": bool(config.config_calibre_split),
            "split_dir": config.config_calibre_split_dir}


def _failed(error):
    return _err(error.code, str(error), error.status)


def _state():
    where = _where()
    return {
        "backups": config_backup.listing(), "free": config_backup.free_bytes(),
        "options": config_backup.options_summary(where),
        "has_sensitive": any((where["key_dir"] / name).is_file() for name in config_backup.SENSITIVE_FILES)
        or bool(where["plugins"]),
        "passphrase": {"min": config_backup.MIN_PASSPHRASE, "max": config_backup.MAX_PASSPHRASE},
    }


@api_v1.route("/admin/backups", methods=["GET", "POST"])
@login_required_if_no_ano
def admin_backups():
    guard = _require_admin()
    if guard:
        return guard
    if request.method == "GET":
        return jsonify(_state())
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _err("bad_request", _("That did not work. Check the log."), 400)
    passphrase = body.get("passphrase") or None
    flags = {key: body.get(key, True) for key in ("fonts", "annotations")}
    if (passphrase is not None and not isinstance(passphrase, str)) or not all(isinstance(v, bool) for v in flags.values()):
        return _err("bad_request", _("That did not work. Check the log."), 400)
    try:
        # Copying and packing a large library takes a while; other people's pages must not wait for it.
        entry = parallel.run_blocking(copy_current_request_context(partial(
            config_backup.create, _where(), _library(), passphrase=passphrase, **flags)))
    except config_backup.BackupError as error:
        return _failed(error)
    except Exception:  # noqa: BLE001 - say it failed; the log has the reason
        log.exception("Configuration backup failed")
        return _err("backup_failed", _("The backup could not be made. Check the log."), 500)
    log.info("Configuration backup %s made by an administrator", entry["name"])
    return jsonify(entry), 201


@api_v1.route("/admin/backups/<name>", methods=["GET", "DELETE"])
@login_required_if_no_ano
def admin_backup(name):
    """GET downloads the archive; DELETE removes it."""
    guard = _require_admin()
    if guard:
        return guard
    try:
        path = config_backup.resolve(name)
        if request.method == "DELETE":
            config_backup.delete(name)
            log.info("Configuration backup %s deleted by an administrator", name)
            return jsonify({"deleted": name})
    except config_backup.BackupError as error:
        return _failed(error)
    response = send_from_directory(str(path.parent), path.name, mimetype="application/zip", as_attachment=True)
    response.headers["Cache-Control"] = "no-store"
    return response
