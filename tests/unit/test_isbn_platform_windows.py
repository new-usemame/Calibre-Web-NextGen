# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows Job Object isolation tests (run on Windows only)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows Job Object isolation is Windows-only")

if sys.platform == "win32":
    from cps.services import isbn_extract_platform_windows as win
else:  # pragma: no cover - the module-level skip above prevents execution
    win = None


def _run(tmp_path, body, timeout=15):
    worker = tmp_path / "worker.py"
    worker.write_text(
        "import sys\nsys.stdin.buffer.read()\n" + body, encoding="utf-8")
    return win.run_worker(worker, [], 1024, timeout=timeout, max_output=65536)


@pytest.mark.unit
def test_memory_bomb_is_killed(tmp_path):
    returncode, output = _run(tmp_path, "x = bytearray(2 * 1024 ** 3)\nprint('survived')\n")

    assert returncode != 0
    assert b"survived" not in output


@pytest.mark.unit
def test_cpu_spin_is_killed(tmp_path):
    returncode, output = _run(tmp_path, "while True:\n    pass\n", timeout=20)

    assert returncode != 0
    assert b"survived" not in output


@pytest.mark.unit
def test_child_spawn_is_blocked(tmp_path):
    _, output = _run(tmp_path, (
        "import subprocess, sys\n"
        "try:\n"
        "    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "    print('spawned')\n"
        "except OSError:\n"
        "    print('blocked')\n"))

    assert b"blocked" in output


@pytest.mark.unit
def test_closing_the_job_kills_the_process_tree(tmp_path):
    """KILL_ON_JOB_CLOSE is the backstop when the parent disappears."""
    psutil = pytest.importorskip("psutil")
    worker = tmp_path / "kill_on_close_worker.py"
    worker.write_text(
        "import sys, time\nsys.stdin.buffer.read()\ntime.sleep(60)\n",
        encoding="utf-8")
    job = win._create_job()
    proc = None
    try:
        proc = subprocess.Popen(
            [sys.executable, str(worker)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            env={
                "PYTHONIOENCODING": "utf-8",
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            },
            creationflags=win.CREATE_SUSPENDED | win.CREATE_NO_WINDOW,
        )
        assert win._kernel32.AssignProcessToJobObject(job, win._process_handle(proc))
        assert win._ntdll.NtResumeProcess(win._process_handle(proc)) == 0
        proc.stdin.write(b"{}")
        proc.stdin.close()
        time.sleep(0.2)
        assert proc.poll() is None

        # Do not call proc.kill(): closing the last job handle must terminate it.
        win._kernel32.CloseHandle(job)
        job = None
        # A venv redirector can report its own zero status when the job kills
        # the interpreter, so only require prompt termination, not a code.
        proc.wait(timeout=10)
        assert proc.poll() is not None
    finally:
        if job:
            win._kernel32.CloseHandle(job)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()

    deadline = time.time() + 5
    leaked = []
    while time.time() < deadline:
        leaked = [
            process for process in psutil.process_iter(["cmdline"])
            if "kill_on_close_worker.py" in " ".join(process.info["cmdline"] or [])
        ]
        if not leaked:
            break
        time.sleep(0.1)
    assert not leaked


@pytest.mark.unit
def test_timeout_kills_tree_and_leaves_no_orphans(tmp_path):
    psutil = pytest.importorskip("psutil")
    before = {process.pid for process in psutil.process_iter()}

    with pytest.raises(subprocess.TimeoutExpired):
        _run(tmp_path, "import time\ntime.sleep(60)\n", timeout=2)

    leaked = [
        process for process in psutil.process_iter(["cmdline"])
        if process.pid not in before
        and "worker.py" in " ".join(process.info["cmdline"] or [])
    ]
    assert not leaked


@pytest.mark.unit
def test_assignment_failure_never_runs_worker(tmp_path, monkeypatch):
    marker = tmp_path / "ran.txt"

    def deny(*_args):
        raise OSError("denied")

    monkeypatch.setattr(win._kernel32, "AssignProcessToJobObject", deny)

    with pytest.raises(RuntimeError, match="sandbox_unavailable"):
        _run(tmp_path, f"open(r'{marker}', 'w').write('x')\n")

    assert not marker.exists()


@pytest.mark.unit
def test_no_handle_leak(tmp_path):
    psutil = pytest.importorskip("psutil")
    me = psutil.Process()
    _run(tmp_path, "print('ok')\n")
    before = me.num_handles()

    for _ in range(25):
        _run(tmp_path, "print('ok')\n")

    assert me.num_handles() - before <= 2


@pytest.mark.unit
def test_worker_refuses_to_parse_without_a_job(tmp_path):
    worker = Path(__file__).resolve().parents[2] / "cps" / "services" / "isbn_extract_worker.py"
    environment = {
        "PYTHONIOENCODING": "utf-8",
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
    }

    completed = subprocess.run(
        [sys.executable, str(worker)],
        input=b"{}",
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=30,
        env=environment,
    )

    output = json.loads(completed.stdout)
    assert output["sandboxed"] is False
    assert output["candidates"] == []
