"""The helper that spares every import a fresh start of the app (#3425)."""

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.unit, pytest.mark.skipif(not hasattr(os, "waitid"), reason="needs waitid")]

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ingest_warm.py"
PROCESSOR = '''
import os, subprocess, sys, time
print("loaded", flush=True)
seen = []
def preload():
    pass
def main():
    book = sys.argv[1]
    seen.append(book)
    print(book, os.environ.get("BUDGET"), len(seen), flush=True)
    if book == "slow":
        subprocess.run(["sh", "-c", "while :; do echo tick; sleep 0.1; done"])
    if book == "broken":
        raise RuntimeError("boom")
    if book == "killed":
        os.kill(os.getpid(), 9)
    return {"busy": 2, "kept": 3}.get(book, 0)
'''


@pytest.fixture
def warm(tmp_path):
    shutil.copy(SCRIPT, tmp_path / "ingest_warm.py")
    text = (tmp_path / "ingest_warm.py").read_text().replace("IDLE_SECONDS = 30", "IDLE_SECONDS = 3")
    (tmp_path / "ingest_warm.py").write_text(text)
    (tmp_path / "ingest_processor.py").write_text(PROCESSOR)
    # A socket's path may be about 100 characters, and pytest's folders are long.
    folder = Path("/tmp") / f"cwng-warm-{os.getpid()}-{time.monotonic_ns() % 10**6}"
    folder.mkdir()
    log = tmp_path / "log"

    def start(book, **env):
        with open(log, "a") as out:
            return subprocess.Popen([sys.executable, str(tmp_path / "ingest_warm.py"), book],
                                    stdout=out, stderr=out, env={**os.environ, "TMPDIR": str(folder), **env})

    start.log = log
    yield start
    shutil.rmtree(folder, ignore_errors=True)


def test_books_share_one_start_and_keep_their_own_state_and_exit_code(warm):
    codes = [warm(book, BUDGET=str(i)).wait(30)
             for i, book in enumerate(["fine", "busy", "kept", "broken", "killed", "last"])]
    assert codes == [0, 2, 3, 1, 137, 0]
    log = warm.log.read_text()
    assert log.count("loaded") == 1
    assert "fine 0 1" in log and "busy 1 1" in log and "last 5 1" in log
    assert "boom" in log


def test_a_stop_ends_the_import_and_what_it_started(warm):
    running = warm("slow")
    for _ in range(200):
        if "tick" in warm.log.read_text():
            break
        time.sleep(0.05)
    running.send_signal(signal.SIGTERM)
    assert running.wait(15) == 143
    ticks = warm.log.read_text().count("tick")
    time.sleep(0.5)
    assert 0 < warm.log.read_text().count("tick") == ticks
    assert warm("next").wait(15) == 0
