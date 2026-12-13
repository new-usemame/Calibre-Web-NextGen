# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux rlimit and fd-inheritance regressions (run on Linux only)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="Linux rlimits are Linux-only"),
]

REPO_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_PATH = REPO_ROOT / "cps" / "services" / "isbn_extract_platform_linux.py"

if sys.platform.startswith("linux"):
    # Load by path so this regression does not need the whole application's
    # dependencies; the worker loads the same file the same way.
    _spec = importlib.util.spec_from_file_location("isbn_extract_platform_linux", PLATFORM_PATH)
    platform = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(platform)
else:  # pragma: no cover - the module-level skip above prevents execution
    platform = None


def test_ensure_sandbox_applies_the_documented_limits():
    """Run in a child: installing these limits in pytest would cap pytest."""
    script = (
        "import importlib.util, json, resource, sys\n"
        "spec = importlib.util.spec_from_file_location('linuxplat', sys.argv[1])\n"
        "module = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(module)\n"
        "module.ensure_sandbox()\n"
        "memory = getattr(resource, 'RLIMIT_AS', getattr(resource, 'RLIMIT_VMEM', None))\n"
        "print(json.dumps({\n"
        "    'cpu': resource.getrlimit(resource.RLIMIT_CPU),\n"
        "    'memory': resource.getrlimit(memory),\n"
        "    'core': resource.getrlimit(resource.RLIMIT_CORE),\n"
        "}))\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script,
         str(REPO_ROOT / "cps" / "services" / "isbn_extract_platform_linux.py")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=False)

    assert completed.returncode == 0, completed.stderr.decode()
    limits = json.loads(completed.stdout)
    assert limits["cpu"] == [6, 7]
    assert limits["memory"] == [768 * 1024 * 1024, 768 * 1024 * 1024]
    assert limits["core"] == [0, 0]


def test_only_the_passed_fd_is_inherited(tmp_path):
    worker = tmp_path / "fd_worker.py"
    worker.write_text(
        "import json, os, sys\n"
        "request = json.loads(sys.stdin.buffer.read())\n"
        "fd = request['formats'][0]['fd']\n"
        "visible = []\n"
        "own = f'/proc/{os.getpid()}/fd'\n"
        "for name in os.listdir('/proc/self/fd'):\n"
        "    try:\n"
        "        target = os.readlink(f'/proc/self/fd/{name}')\n"
        "    except OSError:\n"
        "        continue\n"
        "    if target != own:\n"
        "        visible.append(int(name))\n"
        "data = os.read(fd, 64).decode('ascii', 'replace')\n"
        "print(json.dumps({'visible': sorted(visible), 'data': data}))\n",
        encoding="utf-8")
    book = tmp_path / "Book.txt"
    book.write_text("ISBN 978-0-306-40615-7", encoding="utf-8")
    fd = os.open(book, os.O_RDONLY)
    try:
        returncode, output = platform.run_worker(
            worker, [{"fd": fd, "format": "TXT"}], 1024,
            timeout=10, max_output=65536)
    finally:
        os.close(fd)

    assert returncode == 0
    result = json.loads(output)
    assert set(result["visible"]) == {0, 1, 2, fd}
    assert result["data"].startswith("ISBN 978-0-306-40615-7")


def test_timeout_terminates_the_worker_and_leaves_no_zombie(tmp_path):
    psutil = pytest.importorskip("psutil")
    worker = tmp_path / "sleep_worker.py"
    worker.write_text("import sys, time\nsys.stdin.buffer.read()\ntime.sleep(60)\n",
                      encoding="utf-8")
    before = {process.pid for process in psutil.process_iter()}

    with pytest.raises(subprocess.TimeoutExpired):
        platform.run_worker(worker, [], 1024, timeout=2, max_output=65536)

    leaked = [
        process for process in psutil.process_iter(["cmdline"])
        if process.pid not in before
        and "sleep_worker.py" in " ".join(process.info["cmdline"] or [])
    ]
    assert not leaked
