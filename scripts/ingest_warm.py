# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""Runs the ingest processor without loading the app again for every book.

``python ingest_warm.py FILE`` behaves like ``python ingest_processor.py FILE``:
same output, same exit code, and a TERM (from ``timeout``) stops the import and
everything it started. Loading the app takes far longer than importing a book,
so the first call starts a helper that loads it once. The helper forks one
fresh process per book and leaves after IDLE_SECONDS without work.

The helper only loads code. It opens no database and reads no settings, so each
book sees the settings of that moment, and nothing is shared across the fork.
When the helper can't be used, the processor runs in this process, as before.
"""

import array
import json
import os
import select
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

IDLE_SECONDS = 30
START_SECONDS = 60
TERM_GRACE_SECONDS = 5
_MAX_REQUEST = 1024 * 1024


def _socket_path() -> Path:
    """The helper's socket, in a folder only this user can enter."""
    folder = Path(tempfile.gettempdir()) / f"cwng-ingest-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise OSError(f"{folder} is not private to this user")
    return folder / "helper.sock"


# --- the caller -------------------------------------------------------------

def _connect(path: Path):
    link = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        link.connect(str(path))
        return link
    except OSError:
        link.close()
        return None


def _start_helper(path: Path):
    helper = subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--serve"],
        stdin=subprocess.DEVNULL, start_new_session=True,
    )
    give_up = time.monotonic() + START_SECONDS
    while time.monotonic() < give_up:
        link = _connect(path)
        if link:
            return link
        if helper.poll() is not None:
            return None
        time.sleep(0.05)
    helper.kill()
    return None


def _run_directly(argv) -> int:
    import ingest_processor
    sys.argv = [ingest_processor.__file__, *argv]
    return ingest_processor.main() or 0


def _send_request(link, argv) -> None:
    body = json.dumps({"argv": argv, "env": dict(os.environ), "cwd": os.getcwd()}).encode()
    outputs = array.array("i", [1, 2])
    link.sendmsg([len(body).to_bytes(4, "big")],
                 [(socket.SOL_SOCKET, socket.SCM_RIGHTS, outputs)])
    link.sendall(body)


def run(argv) -> int:
    if not hasattr(os, "waitid"):  # macOS with an older Python
        return _run_directly(argv)
    try:
        path = _socket_path()
        link = _connect(path) or _start_helper(path)
    except OSError as error:
        print(f"[ingest-warm] No helper: {error}", file=sys.stderr, flush=True)
        link = None
    if link is None:
        return _run_directly(argv)

    stopped = []

    def stop(signum, _frame):
        stopped.append(signum)
        try:
            link.shutdown(socket.SHUT_WR)  # The helper stops the import and answers.
        except OSError:
            pass

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, stop)
    sys.stdout.flush()
    try:
        _send_request(link, argv)
        answer = link.recv(4)
    except OSError:
        answer = b""
    if stopped:
        return 128 + stopped[0]
    # Without an answer the import may have got anywhere: 1 keeps the file for a retry.
    return int.from_bytes(answer, "big") if len(answer) == 4 else 1


# --- the helper -------------------------------------------------------------

def _read_exactly(link, size: int) -> bytes:
    data = b""
    while len(data) < size:
        part = link.recv(size - len(data))
        if not part:
            raise EOFError("caller left")
        data += part
    return data


def _receive_request(link):
    head, ancillary, _flags, _address = link.recvmsg(4, socket.CMSG_SPACE(2 * array.array("i").itemsize))
    outputs = array.array("i")
    for level, kind, data in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            outputs.frombytes(data[:len(data) - len(data) % outputs.itemsize])
    try:
        head += _read_exactly(link, 4 - len(head))
        size = int.from_bytes(head, "big")
        if len(outputs) != 2 or size > _MAX_REQUEST:
            raise ValueError("not an ingest request")
        return json.loads(_read_exactly(link, size)), outputs
    except BaseException:
        for fd in outputs:
            os.close(fd)
        raise


def _import_in_child(request, outputs) -> None:
    """One book, in a process of its own. Never returns."""
    code = 1
    try:
        os.setpgid(0, 0)  # So that a stop reaches calibre and converters too.
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_DFL)
        os.dup2(outputs[0], 1)
        os.dup2(outputs[1], 2)
        for fd in outputs:
            os.close(fd)
        os.environ.clear()
        os.environ.update(request["env"])
        os.chdir(request["cwd"])
        if "gevent" in sys.modules:
            sys.modules["gevent"].reinit()
        import ingest_processor
        # The conversion budget counts from the start of this book.
        ingest_processor._PROCESS_START_MONOTONIC = time.monotonic()
        code = _run_directly(request["argv"])
    except SystemExit as leaving:
        code = leaving.code if isinstance(leaving.code, int) else int(leaving.code is not None)
    except BaseException:
        import traceback
        traceback.print_exc()
    finally:
        try:
            import atexit
            import threading
            threading._shutdown()  # Waits for non-daemon threads, as a normal exit does.
            atexit._run_exitfuncs()
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            os._exit(code & 0xFF)


def _stop_import(pid: int) -> None:
    for signum in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, signum)
        except (ProcessLookupError, PermissionError):
            return
        give_up = time.monotonic() + TERM_GRACE_SECONDS
        while time.monotonic() < give_up:
            # Peek, so the process stays there for the caller to collect.
            if os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                break
            time.sleep(0.02)
        # The rest of the group goes with it, whether or not it reacted.


def _handle(link, listener, woken) -> None:
    request, outputs = _receive_request(link)
    pid = os.fork()
    if pid == 0:
        listener.close()
        link.close()
        _import_in_child(request, outputs)
    for fd in outputs:
        os.close(fd)
    try:
        os.setpgid(pid, pid)  # Also here: whichever of the two comes first.
    except OSError:
        pass
    while not os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
        ready, _, _ = select.select([link, woken], [], [], 1)
        if woken in ready:
            woken.recv(4096)
        if link in ready:  # The caller sends nothing more, so this is its end.
            _stop_import(pid)
            break
    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    try:
        link.sendall((code if code >= 0 else 128 - code).to_bytes(4, "big"))
    except OSError:
        pass


def serve() -> int:
    path = _socket_path()
    # One helper at a time: the lock goes with the process, a stale socket doesn't.
    import fcntl
    lock = open(path.with_suffix(".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0

    import ingest_processor
    ingest_processor.preload()

    # A finished child wakes the select below at once.
    woken, waker = socket.socketpair()
    waker.setblocking(False)
    signal.set_wakeup_fd(waker.fileno(), warn_on_full_buffer=False)
    signal.signal(signal.SIGCHLD, lambda *_: None)

    path.unlink(missing_ok=True)
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(8)
    try:
        while True:
            listener.settimeout(IDLE_SECONDS)
            try:
                link, _ = listener.accept()
            except TimeoutError:
                return 0
            with link:
                link.settimeout(10)
                try:
                    _handle(link, listener, woken)
                except (OSError, EOFError, ValueError) as error:
                    print(f"[ingest-warm] Request dropped: {error}", file=sys.stderr, flush=True)
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(serve() if sys.argv[1:] == ["--serve"] else run(sys.argv[1:]))
