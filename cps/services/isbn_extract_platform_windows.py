# SPDX-License-Identifier: GPL-3.0-or-later
"""Windows Job Object isolation for the standalone ISBN parser child.

This module is standalone: it must not import ``cps`` or any other application
package because the worker loads it by file path before the package is on
``sys.path``.

The Job Object is a resource boundary, not a sandbox. It bounds committed
memory, user-mode CPU time and child processes, and kills the process tree when
the job is closed. It does not isolate the filesystem, registry or network.
"""
from __future__ import annotations

import ctypes
import json
import msvcrt
import os
import subprocess
import sys
from ctypes import wintypes

MEMORY_LIMIT_BYTES = 768 * 1024 * 1024
CPU_USER_TIME_100NS = 6 * 10_000_000  # 6 seconds in 100 ns units
MAX_CHILD_PROCESSES = 2  # a venv python.exe redirector needs a slot of its own
CREATE_SUSPENDED = 0x00000004
CREATE_NO_WINDOW = 0x08000000

JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x00000800
JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x00001000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
JOB_OBJECT_QUERY = 0x0004

_REQUIRED_FLAGS = (
    JOB_OBJECT_LIMIT_PROCESS_TIME
    | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    | JOB_OBJECT_LIMIT_PROCESS_MEMORY
    | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
)
_FORBIDDEN_FLAGS = JOB_OBJECT_LIMIT_BREAKAWAY_OK | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_ntdll = ctypes.WinDLL("ntdll")


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_kernel32.CreateJobObjectW.restype = wintypes.HANDLE
_kernel32.SetInformationJobObject.argtypes = [
    wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
]
_kernel32.SetInformationJobObject.restype = wintypes.BOOL
_kernel32.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryInformationJobObject.restype = wintypes.BOOL
_kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.DuplicateHandle.argtypes = [
    wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE,
    ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD, wintypes.BOOL, wintypes.DWORD,
]
_kernel32.DuplicateHandle.restype = wintypes.BOOL
_kernel32.IsProcessInJob.argtypes = [
    wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL),
]
_kernel32.IsProcessInJob.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
_ntdll.NtResumeProcess.restype = ctypes.c_long


def _active_process_limit():
    # A venv python.exe is a redirector that starts the base interpreter as a
    # child, so the job needs one extra slot before the parser can run.
    return MAX_CHILD_PROCESSES if sys.prefix != getattr(sys, "base_prefix", sys.prefix) else 1


def _query_job(job, info):
    if not _kernel32.QueryInformationJobObject(
            job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(info), ctypes.sizeof(info), None):
        raise OSError(ctypes.get_last_error(), "QueryInformationJobObject failed")


def _create_job():
    job = _kernel32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObjectW failed")
    info = _EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = (
        _REQUIRED_FLAGS | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
    )
    info.BasicLimitInformation.PerProcessUserTimeLimit = CPU_USER_TIME_100NS
    info.BasicLimitInformation.ActiveProcessLimit = _active_process_limit()
    info.ProcessMemoryLimit = MEMORY_LIMIT_BYTES
    try:
        if not _kernel32.SetInformationJobObject(
                job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    except Exception:
        _kernel32.CloseHandle(job)
        raise
    return job


def _duplicate_job_handle(job):
    """Return an inheritable, query-only job handle for child attestation.

    The worker cannot rely on QueryInformationJobObject(None) because a venv
    python.exe redirector nests its own job, and Windows then reports that
    inner job instead of ours. Passing a query-only handle also keeps the
    worker from changing the limits it is verifying.
    """
    current = _kernel32.GetCurrentProcess()
    duplicate = wintypes.HANDLE()
    if not _kernel32.DuplicateHandle(
            current, job, current, ctypes.byref(duplicate),
            JOB_OBJECT_QUERY, True, 0):
        raise OSError(ctypes.get_last_error(), "DuplicateHandle failed")
    return duplicate.value


def _process_handle(proc):
    handle = getattr(proc, "_handle", None)
    if handle is None:
        raise RuntimeError("sandbox_unavailable")
    return int(handle)


def run_worker(worker_path, formats, max_input_bytes, *, timeout, max_output):
    """Run the parser in a suspended process assigned to a limited Job Object."""
    handles = [msvcrt.get_osfhandle(item["fd"]) for item in formats]
    wire = [{"handle": handle, "format": item["format"]}
            for handle, item in zip(handles, formats)]
    job = None
    job_query = None
    proc = None
    inheritable = []
    try:
        try:
            job = _create_job()
            job_query = _duplicate_job_handle(job)
        except Exception:
            raise RuntimeError("sandbox_unavailable") from None
        payload = json.dumps(
            {"formats": wire, "job_handle": job_query,
             "max_input_bytes": max_input_bytes},
            separators=(",", ":"),
        ).encode("ascii")
        inherit_handles = handles + [job_query]
        for handle in inherit_handles:
            os.set_handle_inheritable(handle, True)
            inheritable.append(handle)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": list(inherit_handles)}
        environment = {
            "PYTHONIOENCODING": "utf-8",
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        }
        proc = subprocess.Popen(
            [sys.executable, str(worker_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            startupinfo=startup,
            env=environment,
            creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW,
        )
        # The worker must never execute before it belongs to the job. Assign
        # while still suspended; on any failure the process is killed below.
        try:
            assigned = _kernel32.AssignProcessToJobObject(job, _process_handle(proc))
        except Exception:
            assigned = False
        if not assigned:
            raise RuntimeError("sandbox_unavailable")
        if _ntdll.NtResumeProcess(_process_handle(proc)) != 0:
            raise RuntimeError("sandbox_unavailable")
        stdout, _ = proc.communicate(payload, timeout=timeout)
        return proc.returncode, stdout
    finally:
        for handle in inheritable:
            try:
                os.set_handle_inheritable(handle, False)
            except OSError:
                pass
        if job_query:
            _kernel32.CloseHandle(job_query)
        if job:
            _kernel32.CloseHandle(job)
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass


def ensure_sandbox(job_handle=None):
    """Verify this process belongs to the expected Job Object with the limits.

    The query-only handle is inherited from the parent. It is deliberately not
    opened by this process: a venv launcher nests its own job, so querying the
    caller's current job would report the wrong object.

    The inherited handle is closed before this function returns, whether the
    checks pass or fail. A handle held by a process inside the job counts as an
    open handle, so keeping it would stop JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    from firing when the parent exits unexpectedly.
    """
    if type(job_handle) is not int:
        raise RuntimeError("sandbox_unavailable")
    try:
        info = _EXTENDED_LIMIT_INFORMATION()
        _query_job(job_handle, info)
        basic = info.BasicLimitInformation
        flags = basic.LimitFlags
        if (flags & _REQUIRED_FLAGS) != _REQUIRED_FLAGS or flags & _FORBIDDEN_FLAGS:
            raise RuntimeError("sandbox_unavailable")
        if not 0 < info.ProcessMemoryLimit <= MEMORY_LIMIT_BYTES:
            raise RuntimeError("sandbox_unavailable")
        if not 0 < basic.PerProcessUserTimeLimit <= CPU_USER_TIME_100NS:
            raise RuntimeError("sandbox_unavailable")
        if not 0 < basic.ActiveProcessLimit <= MAX_CHILD_PROCESSES:
            raise RuntimeError("sandbox_unavailable")
        in_job = wintypes.BOOL()
        if not _kernel32.IsProcessInJob(
                _kernel32.GetCurrentProcess(), job_handle, ctypes.byref(in_job)):
            raise RuntimeError("sandbox_unavailable")
        if not in_job.value:
            raise RuntimeError("sandbox_unavailable")
    finally:
        _kernel32.CloseHandle(job_handle)


def adopt_inputs(formats):
    """Turn inherited handle values into CRuntime file descriptors."""
    if not isinstance(formats, list):
        raise ValueError("invalid_formats")
    adopted = []
    for item in formats:
        if not isinstance(item, dict) or type(item.get("handle")) is not int:
            raise ValueError("invalid_format")
        try:
            fd = msvcrt.open_osfhandle(
                item["handle"], os.O_RDONLY | getattr(os, "O_BINARY", 0))
        except OSError:
            raise ValueError("invalid_format") from None
        adopted.append({"fd": fd, "format": item.get("format")})
    return adopted
