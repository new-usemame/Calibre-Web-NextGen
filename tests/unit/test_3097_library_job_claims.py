# SPDX-License-Identifier: GPL-3.0-or-later
"""One run per library-wide job, and the run owns its log and its cancel (#3097).

A second Start on Convert Library used to truncate the live run's log, spawn a child
that failed on the first run's lock, and let both watchers stop on that failure, so
the page showed a failed run while the first kept converting and Cancel no longer
reached it. Convert Library, EPUB Fixer and Cover & Metadata Enforcement now share
cps/services/library_jobs.py; these tests pin its claim, watcher and cancel, and the
content-server hold Convert Library takes for its run (#2210).
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from cps import constants
from cps.services import library_jobs
from cps.services.library_jobs import CANCELLED, FAILED, FINISHED, LibraryJob

pytestmark = pytest.mark.unit

SERVICE = "Test Service"
END = f"{SERVICE} - Run Ended: "
CANCEL_MARKER = "TEST PROCESS TERMINATED BY USER AT"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(constants, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(constants, "SCRIPTS_DIR", str(tmp_path))
    archive = tmp_path / "log_archive"
    archive.mkdir()
    monkeypatch.setattr(constants, "LOG_ARCHIVE", str(archive))
    monkeypatch.setattr(library_jobs, "POLL_SECONDS", 0.01)
    return tmp_path


def _job(**kw):
    options = dict(service=SERVICE, log_name="test.log", script="job.py", args=["--all"],
                   cancel_marker=CANCEL_MARKER, cancel_wait=5)
    options.update(kw)
    return LibraryJob(**options)


def _finish(run, timeout=10):
    assert run.done.wait(timeout), "the watcher never ended the run"
    return run.outcome


class FakeProcess:
    """A child that exits when told to, and records what the watcher did to it."""

    pid = 4242

    def __init__(self, events, ignores_sigterm=False, survives_sigkill=False):
        self.events = events
        self.returncode = None
        self.ignores_sigterm = ignores_sigterm
        self.survives_sigkill = survives_sigkill

    def poll(self):
        return self.returncode

    def terminate(self):
        self.events.append("terminate")
        if not self.ignores_sigterm:
            self.returncode = -15

    def kill(self):
        self.events.append("kill")
        if not self.survives_sigkill:
            self.returncode = -9

    def wait(self, timeout=None):
        self.events.append("wait")
        if self.returncode is None:
            raise subprocess.TimeoutExpired("job", timeout)
        return self.returncode


# ------------------------------------------------------------ the reported bug


def test_a_second_start_is_refused_and_cancel_still_reaches_the_first_run(env):
    """The maintainer's regression: reject a second Start, then Cancel the first run."""
    (env / "job.py").write_text(
        "import sys, time\n"
        "print('first run: 1/100', flush=True)\n"
        "time.sleep(60)\n")
    job = _job(log_stdout=True)

    first = job.start()
    assert first is not None
    log = env / "test.log"
    for _ in range(500):
        if "first run: 1/100" in log.read_text():
            break
        threading.Event().wait(0.01)
    assert "first run: 1/100" in log.read_text()

    assert job.start() is None, "a second start was not refused"
    assert "first run: 1/100" in log.read_text(), "the refused start wiped the live run's log"

    assert job.cancel() is True
    assert _finish(first) == CANCELLED
    assert first.process.poll() is not None, "cancel did not stop the first run"
    text = log.read_text()
    assert "first run: 1/100" in text and CANCEL_MARKER in text
    assert not job.is_running(), "the claim outlived its run"


def test_cancel_only_reaches_the_run_it_names(env, monkeypatch):
    job = _job()
    assert job.cancel() is False, "cancel with nothing running reported success"
    release = threading.Event()
    monkeypatch.setattr(job, "_run_to_end", lambda run, args: release.wait(5) and FINISHED)
    run = job.start()
    assert job.cancel(library_jobs.Run()) is False, "a stale task cancelled another run"
    assert not run.cancel_requested.is_set()
    release.set()
    assert _finish(run) == FINISHED


# ------------------------------------------------------- every run ends exactly once


def test_a_child_that_cannot_start_ends_the_run_and_releases_everything(env, monkeypatch):
    released = []
    monkeypatch.setattr(library_jobs.content_server, "hold_library",
                        lambda: SimpleNamespace(release=lambda: released.append(True)))

    def fail(*_a, **_k):
        raise OSError("python3 not found")
    monkeypatch.setattr(library_jobs.subprocess, "Popen", fail)
    job = _job(holds_library=True)

    assert _finish(job.start()) == FAILED
    text = (env / "test.log").read_text()
    assert f"{SERVICE} - Run Failed:" in text and END in text
    assert released == [True], "a run that never launched kept the content server stopped"
    assert not job.is_running()


def test_a_library_that_cannot_be_held_never_starts_a_child(env, monkeypatch):
    def busy():
        raise TimeoutError("restore owns metadata gate")
    monkeypatch.setattr(library_jobs.content_server, "hold_library", busy)
    monkeypatch.setattr(library_jobs.subprocess, "Popen",
                        lambda *_a, **_k: pytest.fail("unowned conversion launched"))
    job = _job(holds_library=True)

    assert _finish(job.start()) == FAILED
    assert END in (env / "test.log").read_text()


def test_a_log_that_cannot_be_opened_still_ends_the_run(env, monkeypatch):
    job = _job(log_stdout=True)
    real_open = open

    def no_append(path, mode="r", *a, **k):
        if mode == "a" and str(path).endswith("test.log"):
            raise OSError("disk full")
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", no_append)
    monkeypatch.setattr(library_jobs.subprocess, "Popen",
                        lambda *_a, **_k: pytest.fail("spawned without a log"))

    assert _finish(job.start()) == FAILED
    assert not job.is_running(), "a log failure wedged every later start"


def test_a_child_that_dies_without_the_marker_is_reported_and_ended(env, monkeypatch):
    process = FakeProcess([])
    process.returncode = 3
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job()

    assert _finish(job.start()) == FAILED
    text = (env / "test.log").read_text()
    assert "exit code 3" in text and END in text, "the page would poll forever"


def test_a_watcher_that_crashes_still_releases_the_claim(env, monkeypatch):
    job = _job()

    def crash(run, args):
        raise RuntimeError("bug")
    monkeypatch.setattr(job, "_run_to_end", crash)

    assert _finish(job.start()) == FAILED
    assert job.start() is not None, "a crashed watcher left every later start refused"


def test_a_clean_finish_is_not_reported_as_cancelled(env, monkeypatch):
    """A cancel landing just after the run finished used to show it as cancelled, in red."""
    process = FakeProcess([])
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job()
    run = job.start()
    (env / "test.log").write_text(f"done 9/9\n{END}now\n")
    process.returncode = 0
    run.cancel_requested.set()

    assert _finish(run) == FINISHED
    assert CANCEL_MARKER not in (env / "test.log").read_text()


@pytest.mark.parametrize("failure", ["Run Failed", "Run Cancelled"])
def test_a_run_the_script_reports_as_failed_is_not_a_success(env, monkeypatch, failure):
    process = FakeProcess([])
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job()
    run = job.start()
    (env / "test.log").write_text(f"{SERVICE} - {failure}: busy\n{END}now\n")
    process.returncode = 2
    assert _finish(run) == FAILED


# ----------------------------------------------------------------------- cancel


def test_cancel_reaps_the_child_before_cleanup_and_the_marker(env, monkeypatch):
    """terminate() alone left a zombie that could still write over the marker."""
    events = []
    process = FakeProcess(events, ignores_sigterm=True)
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job(cancel_wait=0, after_cancel=lambda p: events.append("cleanup"))
    run = job.start()
    job.cancel()

    assert _finish(run) == CANCELLED
    assert events == ["terminate", "wait", "kill", "wait", "cleanup"]
    assert (env / "test.log").read_text().rstrip().split("\n")[-1].startswith(CANCEL_MARKER)


def test_cancel_keeps_the_claim_until_the_child_is_reaped(env, monkeypatch):
    events = []
    released = []
    waiting_for_exit = threading.Event()
    child_exits = threading.Event()

    class SlowExit(FakeProcess):
        def wait(self, timeout=None):
            if timeout is not None:
                return super().wait(timeout)
            waiting_for_exit.set()
            assert child_exits.wait(5)
            self.returncode = -9
            return self.returncode

    process = SlowExit(events, ignores_sigterm=True, survives_sigkill=True)
    monkeypatch.setattr(library_jobs.content_server, "hold_library",
                        lambda: SimpleNamespace(release=lambda: released.append(True)))
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job(cancel_wait=0, holds_library=True, after_cancel=lambda p: events.append("cleanup"))
    run = job.start()

    try:
        assert job.cancel(run)
        assert waiting_for_exit.wait(1)
        assert job.start() is None
        assert "cleanup" not in events
        assert released == []
        assert CANCEL_MARKER not in (env / "test.log").read_text()
    finally:
        child_exits.set()

    assert _finish(run) == CANCELLED
    assert released == [True]
    assert "cleanup" in events
    assert CANCEL_MARKER in (env / "test.log").read_text()
    assert not job.is_running()


def test_the_library_comes_back_only_after_the_run_ends(env, monkeypatch):
    process = FakeProcess([])
    released = []
    monkeypatch.setattr(library_jobs.content_server, "hold_library",
                        lambda: SimpleNamespace(release=lambda: released.append(True)))
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job(holds_library=True)
    run = job.start()
    assert not run.done.wait(0.1)
    assert released == []
    (env / "test.log").write_text(f"{END}now\n")
    process.returncode = 0
    assert _finish(run) == FINISHED
    assert released == [True]


def test_the_child_writes_to_the_log_in_append_mode(env, monkeypatch):
    """With 'w', the dying child's output overwrote the cancel marker."""
    modes = []
    monkeypatch.setattr(library_jobs.subprocess, "Popen",
                        lambda *_a, stdout=None, **_k: modes.append(stdout.mode) or FakeProcess([]))
    job = _job(log_stdout=True)
    job._spawn(["--all"])
    assert modes == ["a"]


@pytest.mark.parametrize("job,lock", [
    (library_jobs.epub_fixer, "kindle_epub_fixer.lock"),
    (library_jobs.cover_enforcer, "cover_enforcer.lock"),
])
def test_cancel_preserves_another_process_lock(env, monkeypatch, job, lock):
    monkeypatch.setattr(library_jobs.tempfile, "gettempdir", lambda: str(env))
    monkeypatch.setattr(job, "_spawn", lambda _args: FakeProcess([]))
    lock_path = env / lock
    lock_path.write_text("1234")

    run = job.start()
    assert job.cancel(run)
    assert _finish(run) == CANCELLED
    assert lock_path.read_text() == "1234"


def test_epub_fixer_clears_a_legacy_cancel_before_starting(env, monkeypatch):
    monkeypatch.setattr(library_jobs.tempfile, "gettempdir", lambda: str(env))
    trigger = env / ".kill_epub_fixer_trigger"
    trigger.touch()

    def spawn(_args):
        process = FakeProcess([])
        process.returncode = 2 if trigger.exists() else 0
        Path(library_jobs.epub_fixer.log_path()).write_text(library_jobs.epub_fixer.end_marker)
        return process

    monkeypatch.setattr(library_jobs.epub_fixer, "_spawn", spawn)
    assert _finish(library_jobs.epub_fixer.start()) == FINISHED
    assert not trigger.exists()


def test_a_nonzero_exit_with_an_end_marker_is_a_failure(env, monkeypatch):
    job = _job()
    process = FakeProcess([])
    monkeypatch.setattr(job, "_spawn", lambda _args: process)
    run = job.start()
    (env / "test.log").write_text(f"script lock is busy\n{END}now\n")
    process.returncode = 2
    assert _finish(run) == FAILED


# ------------------------------------------------------------------ admin Restart

# The app's own restart: the same process id runs a new program, and the job it
# started goes on. Prints what the restarted app can see and do.
RESTARTING_APP = """
import json, os, pathlib, sys, time
from types import SimpleNamespace
from cps import constants
from cps.services import library_jobs
folder, phase = sys.argv[1:3]
constants.CONFIG_DIR = constants.SCRIPTS_DIR = constants.LOG_ARCHIVE = folder
holds = []
library_jobs.content_server.hold_library = lambda: (
    holds.append("held"), SimpleNamespace(release=lambda: holds.append("released")))[1]
job = library_jobs.LibraryJob(service="Test Service", log_name="test.log", script="job.py", args=[],
                              cancel_marker="CANCELLED AT", cancel_wait=10, holds_library=True,
                              log_stdout=True)
log = pathlib.Path(folder, "test.log")
def wait_for(text):
    deadline = time.monotonic() + 20
    while text not in log.read_text():
        assert time.monotonic() < deadline, log.read_text()
        time.sleep(0.02)
if phase == "before":
    job.start()
    wait_for("1/100")
    os.execv(sys.executable, [sys.executable, "-c", os.environ["APP"], folder, "after"])
run = job.adopt()
seen = {"adopted": run is not None, "held": list(holds), "refused": job.start() is None,
        "log_kept": "1/100" in log.read_text()}
if run is not None:
    if os.environ["THEN"] == "cancel":
        job.cancel()
    else:
        pathlib.Path(folder, "go").touch()
    run.done.wait(20)
    seen["outcome"] = run.outcome
    seen["child_gone"] = not os.path.exists(f"/proc/{run.process.pid}")
seen["holds"] = holds
seen["running"] = job.is_running()
seen["again"] = job.adopt() is not None
print("SEEN" + json.dumps(seen), flush=True)
os._exit(0)
"""


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="a run is only adopted where /proc names its process")
@pytest.mark.parametrize("then,outcome", [("cancel", CANCELLED), ("finish", FINISHED)])
def test_a_run_that_outlives_a_restart_is_still_watched(tmp_path, then, outcome):
    (tmp_path / "job.py").write_text(
        "import pathlib, time\n"
        "print('1/100', flush=True)\n"
        "while not pathlib.Path(__file__).with_name('go').exists(): time.sleep(0.02)\n"
        f"print('{END}now', flush=True)\n")
    result = subprocess.run(
        [sys.executable, "-c", RESTARTING_APP, str(tmp_path), "before"],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=120,
        env={**os.environ, "APP": RESTARTING_APP, "THEN": then})
    assert "SEEN" in result.stdout, result.stderr[-2000:]
    seen = json.loads(result.stdout.split("SEEN", 1)[1])
    assert seen == {"adopted": True, "held": ["held"], "refused": True, "log_kept": True,
                    "outcome": outcome, "child_gone": True, "holds": ["held", "released"],
                    "running": False, "again": False}


@pytest.mark.skipif(not os.path.isdir("/proc"), reason="a run is only adopted where /proc names its process")
def test_a_run_that_died_with_the_container_ends_its_log(env):
    """Its recorded pid now belongs to another program, or to nothing."""
    (env / "test.log").write_text("first run: 1/100\n")
    (env / "test.pid").write_text(str(os.getpid()))
    job = _job()
    assert _finish(job.adopt()) == FAILED
    text = (env / "test.log").read_text()
    assert text.startswith("first run: 1/100") and END in text
    assert job.adopt() is None, "the ended run was picked up again"


# ------------------------------------------------------------------------ routes


JOB_ROUTES = [
    ("convert_library", "/cwa-convert-library-start", "/convert-library-cancel",
     "/cwa-convert-library/schedule/5", "/cwa-convert-library-overview"),
    ("epub_fixer", "/cwa-epub-fixer-start", "/epub-fixer-cancel",
     "/cwa-epub-fixer/schedule/5", "/cwa-epub-fixer-overview"),
    ("cover_enforcer", "/cwa-cover-enforcer-start", "/cover-enforcer-cancel",
     None, "/cwa-cover-enforcer-overview"),
]


@pytest.fixture
def admin_client(monkeypatch):
    from cps import cwa_functions as cwa, usermanagement
    config = SimpleNamespace(config_anonbrowse=1, config_allow_reverse_proxy_header_login=False)
    monkeypatch.setattr(usermanagement, "config", config)
    monkeypatch.setattr(cwa, "_", lambda message: message)
    calls = []
    for name in ("convert_library", "epub_fixer", "cover_enforcer"):
        monkeypatch.setattr(library_jobs, name, SimpleNamespace(
            service=name,
            start=lambda args=None, n=name: calls.append(("start", n)),
            cancel=lambda n=name: calls.append(("cancel", n)) or True))
    monkeypatch.setattr(cwa, "schedule_library_job",
                        lambda job_type, delay, user: calls.append(("schedule", job_type)) or {})
    from tests.unit.library_jobs_world import build_job_pages_app
    client, token = build_job_pages_app()
    return client, token, calls


@pytest.mark.parametrize("name,start,cancel,schedule,page", JOB_ROUTES)
def test_a_get_or_a_cross_site_post_changes_nothing(admin_client, name, start, cancel, schedule, page):
    """A link an admin follows lands on the job's page instead of starting a run."""
    client, _token, calls = admin_client
    for route in filter(None, (start, cancel, schedule)):
        response = client.get(route)
        assert response.status_code == 302 and response.location.endswith(page), route
        assert client.post(route).status_code == 400, f"{route} accepted a POST without CSRF"
    assert calls == []


@pytest.mark.parametrize("name,start,cancel,schedule,page", JOB_ROUTES)
def test_the_page_actions_reach_the_shared_service(admin_client, name, start, cancel, schedule, page):
    client, token, calls = admin_client
    headers = {"X-CSRFToken": token}
    assert client.post(start, headers=headers).status_code == 409, \
        "a refused start (service returned no run) was not reported as already running"
    assert client.post(cancel, headers=headers).json == {"cancelling": True}
    expected = [("start", name), ("cancel", name)]
    if schedule:
        assert client.post(schedule, headers=headers).json["scheduled"] is True
        expected.append(("schedule", name))
    assert calls == expected


# ------------------------------------------------------------------ scheduled runs


def test_a_scheduled_run_that_finds_one_active_fails_without_touching_it(monkeypatch):
    from cps.services.worker import STAT_FAIL
    from cps.tasks import ops

    cancelled = []
    monkeypatch.setattr(ops.TaskConvertLibraryRun, "job", SimpleNamespace(
        start=lambda: None, cancel=lambda run=None: cancelled.append(run)))
    task = ops.TaskConvertLibraryRun()
    task.run(None)
    assert task.stat == STAT_FAIL
    assert "already running" in task.error
    assert cancelled == []


@pytest.mark.parametrize("outcome,succeeded", [(FINISHED, True), (FAILED, False)])
def test_a_scheduled_run_reports_its_own_outcome(monkeypatch, outcome, succeeded):
    from cps.services.worker import STAT_FAIL, STAT_FINISH_SUCCESS
    from cps.tasks import ops

    run = library_jobs.Run()
    run.outcome = outcome
    run.done.set()
    monkeypatch.setattr(ops.TaskEpubFixerRun, "job", SimpleNamespace(start=lambda: run))
    task = ops.TaskEpubFixerRun()
    task.run(None)
    assert task.stat == (STAT_FINISH_SUCCESS if succeeded else STAT_FAIL)


def test_a_scheduled_run_cannot_replace_a_stopped_state(monkeypatch):
    from cps.services.worker import STAT_ENDED
    from cps.tasks import ops

    task = ops.TaskEpubFixerRun()
    cancelled = []

    def stopped_during_wait(_timeout):
        task.stat = STAT_ENDED
        return True

    run = SimpleNamespace(outcome=FINISHED, done=SimpleNamespace(wait=stopped_during_wait))
    monkeypatch.setattr(task, "job", SimpleNamespace(start=lambda: run, cancel=cancelled.append))
    task.run(None)
    assert task.stat == STAT_ENDED
    assert cancelled == [run]
