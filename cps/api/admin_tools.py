# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Jobs that go through the whole library, and whether the server's own services run (#584).

The jobs are the ones behind the classic pages (cps/services/library_jobs.py).
Restart, reconnect, thumbnails and backup are the classic page's own addresses.
"""
import os
import re
import subprocess
from datetime import datetime, timezone

from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import config, constants, logger
from ..cwa_db_loader import load_cwa_db
from ..services import library_jobs
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin

log = logger.create()

JOBS = {
    "convert": library_jobs.convert_library,
    "repair": library_jobs.epub_fixer,
    "embed": library_jobs.cover_enforcer,
}


_PREFIX = re.compile(r"^\[cwa-[a-z-]+\] ?", re.M)   # the script's name before every line


def _state(key, job):
    seen = job.status()
    text = _PREFIX.sub("", seen["status"]).strip()
    try:
        at = datetime.fromtimestamp(os.path.getmtime(job.log_path()), timezone.utc).isoformat()
    except OSError:
        at = None
    return {"key": key, "running": job.is_running(), "log": text,
            "at": at if text else None, **seen["progress"]}


def _payload():
    settings = load_cwa_db().CWA_DB().cwa_settings
    return jsonify({
        "jobs": [_state(key, job) for key, job in JOBS.items()],
        "format": str(settings["auto_convert_target_format"]).upper(),
        "keeps_repaired": bool(settings["auto_backup_epub_fixes"]),
        "backup": bool(config.schedule_metadata_backup),
        "hardcover": bool(config.hardcover_sync_enabled() and config.resolved_hardcover_token()),
    })


@api_v1.route("/admin/tools")
@login_required_if_no_ano
def admin_tools():
    refused = _require_admin()
    return refused or _payload()


@api_v1.route("/admin/tools/<key>", methods=["POST"])
@login_required_if_no_ano
def run_admin_tool(key):
    refused = _require_admin()
    if refused:
        return refused
    job = JOBS.get(key)
    if job is None:
        return _err("not_found", _("There is no such job."), 404)
    if (request.get_json(silent=True) or {}).get("cancel"):
        if not job.cancel():
            return _err("not_running", _("No run is in progress."), 409)
        return _payload()
    try:
        started = job.start()
    except Exception as e:
        log.error("Could not start %s: %s", job.service, e)
        return _err("not_started", _("Could not start the run."), 500)
    if started is None:
        return _err("running", _("A run is already in progress. Cancel it or wait for it to finish."), 409)
    return _payload()


@api_v1.route("/admin/tools/services")
@login_required_if_no_ano
def admin_tool_services():
    """Whether the import and the metadata watcher run; null when that can't be told."""
    refused = _require_admin()
    if refused:
        return refused
    try:
        code = subprocess.run([os.path.join(constants.SCRIPTS_DIR, "check-cwa-services.sh")],
                              stdout=subprocess.DEVNULL, timeout=20).returncode
    except (OSError, subprocess.SubprocessError):
        code = None
    known = code in range(4)
    return jsonify({"import": code in (0, 1) if known else None, "metadata": code in (0, 2) if known else None})
