# SPDX-License-Identifier: GPL-3.0-or-later
"""A server running directly on Windows (#2233, #2601). CI also runs this file on Windows."""
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "scripts"))

import app_paths  # noqa: E402
from cps import constants, embed_helper  # noqa: E402

pytestmark = pytest.mark.unit
windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows paths")

_CHILD = """
import sys, time
end = time.time() + 60
while time.time() < end:
    open(sys.argv[1], "a").write("x")
    time.sleep(0.1)
"""
_PARENT = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', sys.argv[2], sys.argv[1]]).wait()"


def test_timed_out_export_takes_its_worker_down(tmp_path):
    beat = tmp_path / "beat"
    export = subprocess.Popen([sys.executable, "-c", _PARENT, str(beat), _CHILD],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              start_new_session=os.name != "nt")
    deadline = time.time() + 20
    while not (beat.exists() and beat.stat().st_size) and time.time() < deadline:
        time.sleep(0.1)
    assert beat.stat().st_size, "the worker never started"

    embed_helper._kill_export_tree(export)

    assert export.poll() is not None
    time.sleep(0.5)
    stopped_at = beat.stat().st_size
    time.sleep(1)
    assert beat.stat().st_size == stopped_at, "the worker outlived the export"


@windows_only
@pytest.mark.parametrize("module", [constants, app_paths], ids=["cps", "scripts"])
def test_windows_folders(module, monkeypatch, tmp_path):
    monkeypatch.setenv("CWA_INGEST_FOLDER", str(tmp_path) + "\\in\\")
    assert module.ingest_folder() == str(tmp_path) + "\\in"
    monkeypatch.setenv("CWA_INGEST_FOLDER", "/cwa-book-ingest")
    drive = os.path.splitdrive(os.getcwd())[0]
    assert module.ingest_folder() == drive + "\\cwa-book-ingest"
    for unsafe in ("C:\\", "/", "C:books", "books", "C:\\books\\..\\.."):
        monkeypatch.setenv("CWA_INGEST_FOLDER", unsafe)
        with pytest.raises(module.RuntimePathError):
            module.ingest_folder()
