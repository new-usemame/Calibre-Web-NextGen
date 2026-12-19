# SPDX-License-Identifier: GPL-3.0-or-later
"""One run at a time for each library-wide job.

Convert Library, EPUB Fixer and Cover & Metadata Enforcement each rewrite the
whole library. The classic admin pages and the scheduled tasks start, cancel
and check them here and nowhere else (#3097).

A run is claimed under a lock BEFORE its log is truncated or anything is
spawned. A second start is refused, so it cannot wipe the live run's log,
start a second child that fails on the first one's lock, or leave the first
run without a watcher. The claimed run owns its log and its cancel event; one
watcher thread owns its process and releases the claim on every exit path.

An admin Restart replaces this process with os.execv: the watcher and the claim
are gone, but the process id and its children are not, so the job keeps running.
Each run therefore records its child's pid, and main() adopts what it finds there.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from cps import constants, content_server, logger

log = logger.create()

# Bytes of log returned to a service page's status poller. The full log stays
# downloadable; this is only the live view, and the poller replaces its contents on
# every tick, so anything above the visible scrollback is re-sent for nothing. An
# unbounded f.read() grows for the length of the run and is re-paid once a second by
# every open page - and this app runs gevent WITHOUT monkey.patch_all(), so a blocking
# read in a request handler stalls every other request, not just this one.
SERVICE_STATUS_TAIL_BYTES = 64 * 1024

# Seconds between the watcher's checks of its process and its cancel event.
POLL_SECONDS = 0.5

FINISHED, FAILED, CANCELLED = "finished", "failed", "cancelled"


def read_log_tail(log_path: str, limit: int = SERVICE_STATUS_TAIL_BYTES) -> str:
    """Return at most the last `limit` bytes of `log_path` ("" when absent).

    The one reader behind every service status poll and run-finished check. A service
    writes its log on its first run, so before then the file does not exist and "" is
    the honest answer: extract_progress("") is 0/0 and no end marker is present (#2227).

    Seeks to the end and reads backwards rather than reading the whole file, so the
    cost is constant in the log's size instead of growing for the length of the run.
    """
    try:
        with open(log_path, 'rb') as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            start = max(0, size - limit)
            f.seek(start)
            # read(limit), not read(). The child appends to this file continuously, so a
            # bare read() keeps consuming whatever arrives after the seek and is bounded
            # by the child's output rate rather than by `limit`.
            chunk = f.read(limit)
    except FileNotFoundError:
        return ""
    if start > 0:
        # The seek landed at an arbitrary byte, usually mid-line and possibly
        # mid-character. Start at the next full line: a cut through the last "n/total"
        # token would otherwise hand extract_progress() a smaller n, and the view would
        # open on a replacement glyph. A tail whose only newline ends it (one line longer
        # than the window) is kept as it is, rather than emptied.
        newline = chunk.find(b'\n')
        if -1 < newline < len(chunk) - 1:
            chunk = chunk[newline + 1:]
    return chunk.decode('utf-8', errors='replace')


def extract_progress(log_content: str) -> dict[str, int]:
    """The last "n/total" in a log, as the run's progress."""
    matches = re.findall(r'(\d+)/(\d+)', log_content)
    if matches:
        current, total = map(int, matches[-1])
        return {"current": current, "total": total}
    return {"current": 0, "total": 0}


def archive_run_log(log_path: str) -> None:
    try:
        log_name = Path(log_path).stem + f"-{datetime.now().strftime('%Y-%m-%d-%H%M%S')}.log"
        os.makedirs(constants.LOG_ARCHIVE, exist_ok=True)
        shutil.copy2(log_path, f"{constants.LOG_ARCHIVE}/{log_name}")
        log.info(f"Run log '{log_path}' archived as {log_name}")
    except Exception as e:
        log.error(f"Could not archive run log {log_path}: {e}")


class AdoptedProcess:
    """The child of a run that was started before this process restarted itself.

    The part of subprocess.Popen the watcher uses. Once the child is gone and its
    exit code can't be read, the code is 0: its log says how the run ended.
    """

    def __init__(self, pid: int, script: str):
        self.pid = pid
        self.script = script
        self.returncode = None

    def _is_ours(self) -> bool:
        """Whether the pid is still that child (a finished one has no command line)."""
        try:
            command = Path(f"/proc/{self.pid}/cmdline").read_bytes()
        except OSError:
            return False
        return not command or self.script.encode() in command

    def poll(self):
        if self.returncode is None:
            if not self._is_ours():
                self.returncode = 0
                return self.returncode
            try:
                pid, status = os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                # Running, but not a child of this process.
                return None
            if pid:
                self.returncode = os.waitstatus_to_exitcode(status)
        return self.returncode

    def wait(self, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.poll() is None:
            if deadline is not None and time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(self.script, timeout)
            time.sleep(0.05)
        return self.returncode

    def _signal(self, number) -> None:
        if self.poll() is None:
            try:
                os.kill(self.pid, number)
            except ProcessLookupError:
                pass

    def terminate(self) -> None:
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        self._signal(signal.SIGKILL)


class Run:
    """One claimed run. Only its own watcher and its own cancel touch it."""

    def __init__(self):
        self.cancel_requested = threading.Event()
        self.done = threading.Event()
        self.outcome = None
        self.process = None


class LibraryJob:
    """A library-wide job that can have at most one run in this process.

    Parameters
    ----------
    service : str
        The name the script writes in its markers, e.g. "NextGen Convert Library
        Service". "<service> - Run Ended: " ends every run.
    log_name : str
        The run log, under the config directory.
    script : str
        The script under SCRIPTS_DIR the run executes.
    args : list[str]
        Its arguments for a full-library run.
    cancel_marker : str
        Appended to the log on cancel; the page stops polling when it sees it.
    cancel_wait : float
        Seconds a cancelled child gets to exit on SIGTERM before SIGKILL.
    holds_library : bool
        Pause the content server for the length of the run.
    log_stdout : bool
        Send the child's output into the log (for a script that does not write one).
    after_cancel : callable, optional
        Cleanup given the cancelled process once it is gone.
    legacy_cancel_trigger : str, optional
        Old web cancellation file to clear before this job starts.
    """

    def __init__(self, service, log_name, script, args, cancel_marker, cancel_wait,
                 holds_library=False, log_stdout=False, after_cancel=None,
                 legacy_cancel_trigger=None):
        self.service = service
        self.log_name = log_name
        self.script = script
        self.args = args
        self.cancel_marker = cancel_marker
        self.cancel_wait = cancel_wait
        self.holds_library = holds_library
        self.log_stdout = log_stdout
        self.after_cancel = after_cancel
        self.legacy_cancel_trigger = legacy_cancel_trigger
        self.end_marker = f"{service} - Run Ended: "
        self._lock = threading.Lock()
        self._run = None

    # ------------------------------------------------------------------ public

    def log_path(self) -> str:
        return constants.log_path(self.log_name)

    def start(self, args=None) -> Run | None:
        """Claim and start a run; None when one is already running.

        The claim comes first, so a refused start changes nothing: not the live
        run's log, its process or its cancel.
        """
        with self._lock:
            if self._run is not None:
                return None
            run = self._run = Run()
        try:
            if self.legacy_cancel_trigger:
                Path(tempfile.gettempdir(), self.legacy_cancel_trigger).unlink(missing_ok=True)
            open(self.log_path(), 'w').close()
            threading.Thread(target=self._watch,
                             args=(run, lambda: self._run_to_end(run, args or self.args)),
                             daemon=False).start()
        except Exception:
            # Nothing is watching, so nothing else would ever release the claim.
            self._release(run)
            raise
        return run

    def adopt(self) -> Run | None:
        """Take over the run this app was watching when it restarted, if there is one.

        Call it before the content server starts: the library hold is taken here, not
        in the watcher, so the server can't come back in the middle of the run.
        """
        try:
            pid = int(self._record_path().read_text())
        except (OSError, ValueError):
            return None
        if not os.path.isdir("/proc"):
            # Nothing here can tell whose pid that is now.
            self._record(None)
            return None
        with self._lock:
            if self._run is not None:
                return None
            run = self._run = Run()
        hold = None
        try:
            run.process = AdoptedProcess(pid, self.script)
            if self.holds_library and run.process.poll() is None:
                hold = content_server.hold_library()
            threading.Thread(target=self._watch, args=(run, lambda: self._follow(run, hold)),
                             daemon=False).start()
        except Exception:
            if hold is not None:
                hold.release()
            self._release(run)
            raise
        return run

    def cancel(self, run: Run | None = None) -> bool:
        """Ask the active run to stop; False when there is none.

        Given a run, cancel only that one: a scheduled task must not stop a run
        it did not start.
        """
        with self._lock:
            active = self._run
        if active is None or (run is not None and run is not active):
            return False
        active.cancel_requested.set()
        return True

    def is_running(self) -> bool:
        with self._lock:
            return self._run is not None

    def is_finished(self) -> bool:
        return self.end_marker in read_log_tail(self.log_path())

    def status(self) -> dict:
        """What a page or task shows: the log's tail and the progress in it."""
        tail = read_log_tail(self.log_path())
        return {'status': tail, 'progress': extract_progress(tail)}

    # ----------------------------------------------------------------- watcher

    def _release(self, run: Run) -> None:
        with self._lock:
            if self._run is run:
                self._run = None

    def _append(self, text: str) -> None:
        try:
            with open(self.log_path(), 'a') as f:
                f.write(text)
        except Exception as e:
            log.error(f"Could not write to {self.log_name}: {e}")

    def _watch(self, run: Run, to_end) -> None:
        # The claim is released on EVERY exit path. A claim that outlives its run
        # refuses every later start until a restart: a gate that disables its repair.
        try:
            run.outcome = to_end()
        except Exception as e:
            log.error(f"{self.service}: watcher failed: {e}")
            run.outcome = FAILED
        finally:
            self._record(None)
            self._release(run)
            run.done.set()

    def _record_path(self) -> Path:
        return Path(constants.config_path(f"{Path(self.log_name).stem}.pid"))

    def _record(self, pid: int | None) -> None:
        """Write down the running child for adopt(), or clear it."""
        try:
            if pid is None:
                self._record_path().unlink(missing_ok=True)
            else:
                self._record_path().write_text(str(pid))
        except OSError as e:
            log.error(f"{self.service}: could not update {self._record_path().name}: {e}")

    def _spawn(self, args):
        command = [sys.executable, os.path.join(constants.SCRIPTS_DIR, self.script), *args]
        if not self.log_stdout:
            return subprocess.Popen(command)
        # Append mode: the watcher appends the cancel marker to the same file, and with
        # 'w' each writer keeps its own offset, so the dying child's output overwrote
        # the marker and the page polled forever. Popen dups the descriptor into the
        # child, so the parent's copy is closed straight away.
        out = open(self.log_path(), 'a')
        try:
            return subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT)
        finally:
            try:
                out.close()
            except OSError as e:
                log.error(f"Could not close {self.log_name}: {e}")

    def _run_to_end(self, run: Run, args) -> str:
        hold = None
        try:
            if self.holds_library:
                # The job works on the format files on disk, so it needs the library
                # to itself (#2210).
                hold = content_server.hold_library()
            run.process = self._spawn(args)
            self._record(run.process.pid)
        except Exception as e:
            # A run that never started still ends, so the page and the task stop
            # waiting and the admin sees why.
            log.error(f"{self.service}: cannot start: {e}")
            self._append(f"\nCannot start {self.service}: {e}\n"
                         f"{self.service} - Run Failed: {datetime.now()}\n"
                         f"{self.end_marker}{datetime.now()}\n")
            if hold is not None:
                hold.release()
            return FAILED
        return self._follow(run, hold)

    def _follow(self, run: Run, hold) -> str:
        process = run.process
        try:
            while True:
                # Exit is checked before cancel, so a cancel landing just after a clean
                # finish does not report the finished run as cancelled.
                if process.poll() is not None:
                    return self._ended(process)
                # A child that exited during the wait is left to the check above.
                if run.cancel_requested.wait(POLL_SECONDS) and process.poll() is None:
                    return self._cancel(process)
        finally:
            # Keep ownership if signalling the child raised while it was still alive.
            if process.poll() is None:
                process.wait()
            if hold is not None:
                hold.release()

    def _ended(self, process) -> str:
        if not self.is_finished():
            # An import error, a fatal signal or a full disk exits without the marker.
            code = f" (exit code {process.returncode})" if process.returncode else ""
            self._append(f"\n{self.service} stopped unexpectedly{code}.\n"
                         f"{self.end_marker}{datetime.now()}\n")
            archive_run_log(self.log_path())
            return FAILED
        archive_run_log(self.log_path())
        tail = read_log_tail(self.log_path())
        if (process.returncode != 0 or f"{self.service} - Run Failed:" in tail
                or f"{self.service} - Run Cancelled:" in tail):
            return FAILED
        return FINISHED

    def _cancel(self, process) -> str:
        # Wait for the child before anything else: until it is reaped it can still
        # write to the log, after the marker, and it is left defunct otherwise.
        process.terminate()
        try:
            process.wait(timeout=self.cancel_wait)
        except subprocess.TimeoutExpired:
            process.kill()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                log.warning(f"{self.service}: waiting for the process to exit after a forced stop")
                process.wait()
        if self.after_cancel is not None and process.poll() is not None:
            self.after_cancel(process)
        self._append(f"\n{self.cancel_marker} {datetime.now()}")
        archive_run_log(self.log_path())
        return CANCELLED


# --------------------------------------------------------------------- the jobs


def tmp_conversion_dir() -> str:
    return f"{constants.tmp_conversion_dir()}/"


def remove_convert_library_tmp_dirs(conversion_dir: str, pid: int) -> None:
    """Remove the working dirs of one Convert Library run inside the shared conversion dir.

    Only the run with this PID is touched, so a run that started since keeps its own
    dir, and nothing else in the shared dir is: an ingest may be converting a book in
    it. The name matches make_private_tmp_dir() in scripts/convert_library.py.
    """
    for path in Path(conversion_dir).glob(f".cwa_convert_library_{pid}_*"):
        shutil.rmtree(path, ignore_errors=True)


convert_library = LibraryJob(
    service="NextGen Convert Library Service",
    log_name="convert-library.log",
    script="convert_library.py",
    args=[],
    cancel_marker="CONVERT LIBRARY PROCESS TERMINATED BY USER AT",
    # On SIGTERM the script lets a running calibredb add_format finish, up to 300s.
    # Its lock is left alone: the next run clears a stale one.
    cancel_wait=330,
    holds_library=True,
    after_cancel=lambda process: remove_convert_library_tmp_dirs(tmp_conversion_dir(), process.pid),
)

epub_fixer = LibraryJob(
    service="NextGen Kindle EPUB Fixer Service",
    log_name="epub-fixer.log",
    script="kindle_epub_fixer.py",
    args=["--all"],
    cancel_marker="NextGen EPUB FIXER PROCESS TERMINATED BY USER AT",
    cancel_wait=30,
    legacy_cancel_trigger=".kill_epub_fixer_trigger",
)

cover_enforcer = LibraryJob(
    service="NextGen Cover & Metadata Enforcement Service",
    log_name="cover-enforcer.log",
    script="cover_enforcer.py",
    args=["-all"],
    cancel_marker="NextGen COVER & METADATA ENFORCEMENT PROCESS TERMINATED BY USER AT",
    # Enforcement spends most of its time in calibredb/ebook-polish, so a SIGTERM can
    # take a moment to surface.
    cancel_wait=15,
    log_stdout=True,
)


def adopt_running_jobs() -> None:
    """After a restart, go back to watching the jobs that kept running through it."""
    for job in (convert_library, epub_fixer, cover_enforcer):
        try:
            if job.adopt() is not None:
                log.info(f"{job.service}: picked up the run from before the restart")
        except Exception as e:
            log.error(f"{job.service}: could not pick up the run from before the restart: {e}")
