# SPDX-License-Identifier: GPL-3.0-or-later
"""One run per library-wide job, and the run owns its log and its cancel (#3097).

A second Start on Convert Library used to truncate the live run's log, spawn a child
that failed on the first run's lock, and let both watchers stop on that failure, so
the page showed a failed run while the first kept converting and Cancel no longer
reached it. Convert Library, EPUB Fixer and Cover & Metadata Enforcement now share
cps/services/library_jobs.py; these tests pin its claim, watcher and cancel, and the
content-server hold Convert Library takes for its run (#2210).
"""

import subprocess
import threading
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


def test_cancel_leaves_cleanup_and_the_library_alone_while_the_child_lives(env, monkeypatch):
    """A child that outlives SIGKILL may still hold its lock and the library."""
    events = []
    process = FakeProcess(events, ignores_sigterm=True, survives_sigkill=True)
    released = []
    monkeypatch.setattr(library_jobs.content_server, "hold_library",
                        lambda: SimpleNamespace(release=lambda: released.append(True)))
    monkeypatch.setattr(library_jobs.subprocess, "Popen", lambda *_a, **_k: process)
    job = _job(cancel_wait=0, holds_library=True, after_cancel=lambda p: events.append("cleanup"))
    run = job.start()
    job.cancel()

    assert _finish(run) == CANCELLED
    assert "cleanup" not in events
    assert released == [], "the library was given back while the child may still use it"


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
def test_cancel_clears_the_script_lock_left_by_a_killed_child(tmp_path, monkeypatch, job, lock):
    monkeypatch.setattr(library_jobs.tempfile, "gettempdir", lambda: str(tmp_path))
    (tmp_path / lock).write_text("4242")
    job.after_cancel(FakeProcess([]))
    assert not (tmp_path / lock).exists()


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
