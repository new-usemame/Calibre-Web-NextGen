# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A book without a cover, imported by the image's own Calibre (#1664)."""

import json
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.docker_integration
PROBE = Path(__file__).with_name("no_made_up_cover_probe.py")


def test_a_book_without_a_cover_can_stay_without_one(cwa_container, container_name):
    subprocess.run(["docker", "cp", str(PROBE), f"{container_name}:/tmp/{PROBE.name}"], check=True)
    done = subprocess.run(
        ["docker", "exec", container_name, "cwa-as-abc", "calibre-debug", "-e", f"/tmp/{PROBE.name}", "--",
         "/app/calibre-web-automated/scripts/calibre_ingest_transaction.py"],
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    line = next(row for row in done.stdout.splitlines() if row.startswith("CWNG_COVERS="))
    assert json.loads(line.split("=", 1)[1]) == {"usual": True, "left_bare": False}
