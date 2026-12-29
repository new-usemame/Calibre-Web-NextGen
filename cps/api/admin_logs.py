# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The server's log for administrators, newest first (#584).

``clean=1`` gives the same entries as one text without names, addresses and
tokens, to paste into a bug report. The support pack's scrubber does that.
"""
import os
import re

from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import config, constants, debug_info, logger
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin

log = logger.create()

READ_BYTES = 4 * 1024 * 1024   # from the end of the log, over its rotated files
ENTRIES = 300
ENTRY_CHARS = 20_000           # a traceback is far shorter, a dumped page isn't
PROBLEMS = {"WARN", "WARNING", "ERROR", "CRIT", "CRITICAL"}
_HEADER = re.compile(r"^\[(?P<time>[^\]]+)\] +(?P<level>[A-Z]+) \{(?P<source>[^}]*)\} ?(?P<text>.*)$")


def _files():
    """The logs that are files, by the name the page uses for them."""
    found = {}
    if config.config_logfile != logger.LOG_TO_STDOUT:
        found["app"] = logger.get_logfile(config.config_logfile)
    if config.config_access_log:
        found["access"] = logger.get_accesslogfile(config.config_access_logfile)
    return found


def _tail(path):
    """The last READ_BYTES of a log as lines, going back into its rotated files."""
    parts, left = [], READ_BYTES
    for name in (path, *("%s.%d" % (path, number) for number in range(1, 10))):
        if left <= 0 or not os.path.isfile(name):
            break
        with open(name, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            handle.seek(max(0, size - left))
            part = handle.read(left)
        if size > left:
            part = part[part.find(b"\n") + 1:]
        left -= len(part)
        parts.insert(0, part)
    return b"".join(parts).decode("utf-8", errors="replace").split("\n")


def _entries(lines):
    """Log records; the lines of a traceback belong to the record above them."""
    entries = []
    for line in lines:
        header = _HEADER.match(line)
        if header:
            entries.append({**header.groupdict(), "raw": line})
        elif not line.strip():
            continue
        elif entries and entries[-1]["level"]:
            entries[-1]["text"] += "\n" + line
            entries[-1]["raw"] += "\n" + line
        else:  # an access log has no levels: every line stands alone
            entries.append({"time": "", "level": "", "source": "", "text": line, "raw": line})
    return entries


@api_v1.route("/admin/logs")
@login_required_if_no_ano
def admin_logs():
    guard = _require_admin()
    if guard:
        return guard
    files = _files()
    which = request.args.get("file") or next(iter(files), "app")
    words = request.args.get("q", "").casefold().split()
    problems = request.args.get("level") == "problems"
    answer = {
        "files": [{"key": key, "name": os.path.basename(path)} for key, path in files.items()],
        "file": which, "entries": [], "more": False,
        "level": logger.get_level_name(
            10 if logger.reproduce_status()["active"] else config.config_log_level),
    }
    if which not in files:
        return jsonify(answer)
    try:
        entries = _entries(_tail(files[which]))
    except OSError as error:
        return _err("log_unreadable", _("The log could not be read: %(error)s", error=str(error)), 500)
    entries = [entry for entry in entries
               if (not problems or entry["level"] in PROBLEMS or not entry["level"])
               and all(word in entry["raw"].casefold() for word in words)]
    answer["more"] = len(entries) > ENTRIES
    entries = entries[-ENTRIES:]
    if request.args.get("clean"):
        text = debug_info.clean_log_text("".join(entry["raw"] + "\n" for entry in entries))
        if text is None:
            return _err("not_cleaned", _("The names of your accounts could not be removed from the log. Try again."), 500)
        return jsonify({"text": "Calibre-Web NextGen %s, log level %s\n%s" % (
            constants.INSTALLED_VERSION, answer["level"], text)})
    answer["entries"] = [{"time": entry["time"], "level": entry["level"], "source": entry["source"],
                          "text": entry["text"][:ENTRY_CHARS]} for entry in reversed(entries)]
    return jsonify(answer)


@api_v1.route("/admin/reproduce", methods=["GET", "POST"])
@login_required_if_no_ano
def admin_reproduce():
    """Reproduce mode (#3429): DEBUG logging that ends by itself."""
    guard = _require_admin()
    if guard:
        return guard
    if request.method == "POST":
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
            return _err("bad_request", _("That did not work. Check the log."), 400)
        if not body["on"]:
            logger.stop_reproduce()
        elif not logger.start_reproduce():
            return _err("already_debug", _("The log level is already DEBUG."), 409)
    return jsonify(logger.reproduce_status())
