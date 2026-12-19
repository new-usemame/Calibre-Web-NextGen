# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""CWA_LOG_DIR moves every log, and the app and the scripts agree where (#3121)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]

# The paths are resolved when the app starts, so each case is a fresh process.
PROBE = """
import json, logging, os, sys
sys.path[:0] = [%r, %r]
from cps import constants, cwa_functions, logger
from cps.services import library_jobs
import app_paths, convert_library, kindle_epub_fixer
config = constants.CONFIG_DIR
logger.setup("", logging.INFO)
_, access = logger.create_access_log(os.path.join(config, "access.log"), "probe.access", logger.FORMATTER)
custom = os.path.join(config, "mine", "access.log")
print("RESULT" + json.dumps({
    "main": logger.get_logfile(""),
    "written": [h.baseFilename for h in logging.root.handlers if hasattr(h, "maxBytes")],
    "access": access,
    "custom access": logger.get_accesslogfile(custom) == custom,
    "archive": constants.LOG_ARCHIVE,
    "shown": [cwa_functions._service_log_path(n) for n in ("convert-library.log", "epub-fixer.log")],
    "by scripts": [convert_library.convert_library_log_file, kindle_epub_fixer.epub_fixer_log_file],
}))
"""


def resolve(tmp_path, value):
    config = tmp_path / "config"
    config.mkdir()
    env = {**os.environ, "CALIBRE_DBPATH": str(config)}
    env.pop("CWA_LOG_DIR", None)
    if value is not None:
        env["CWA_LOG_DIR"] = value
    run = subprocess.run(
        [sys.executable, "-c", PROBE % (str(ROOT), str(ROOT / "scripts"))],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120)
    line = [x for x in run.stdout.splitlines() if x.startswith("RESULT")]
    assert line, run.stderr[-2000:]
    return config, json.loads(line[0][len("RESULT"):]), run.stderr


def assert_all_in(folder, found):
    folder = str(folder)
    assert found == {
        "main": folder + "/calibre-web.log",
        "written": [folder + "/calibre-web.log"],
        "access": folder + "/access.log",
        "custom access": True,
        "archive": folder + "/log_archive",
        "shown": [folder + "/convert-library.log", folder + "/epub-fixer.log"],
        "by scripts": [folder + "/convert-library.log", folder + "/epub-fixer.log"],
    }


def test_every_log_moves_to_the_folder(tmp_path):
    # The access log setting is stored as <config>/access.log, untouched.
    config, found, _ = resolve(tmp_path, str(tmp_path / "logs") + "/")
    assert_all_in(tmp_path / "logs", found)
    assert not list(config.glob("*.log"))


@pytest.mark.parametrize("value", [None, "  "])
def test_without_the_setting_logs_stay_in_the_config_dir(tmp_path, value):
    config, found, stderr = resolve(tmp_path, value)
    assert_all_in(config, found)
    assert "CWA_LOG_DIR" not in stderr


@pytest.mark.parametrize("bad", ["relative/logs", "taken"])
def test_an_unusable_folder_falls_back_and_says_so(tmp_path, bad):
    if bad == "taken":
        (tmp_path / "taken").write_text("a file is in the way")
        bad = str(tmp_path / "taken")
    config, found, stderr = resolve(tmp_path, bad)
    assert_all_in(config, found)
    assert "CWA_LOG_DIR" in stderr
