# SPDX-License-Identifier: GPL-3.0-or-later
"""In-memory counters for the support pack (fork issue #2728).

Nothing is written to disk, so a restart starts them again, and each section
says when counting started.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

# First match wins, so app names come before the generic browser token.
_OPDS_APPS = (
    ("koreader", "KOReader"),
    ("readest", "Readest"),
    ("moon+", "Moon+ Reader"),
    ("moonreader", "Moon+ Reader"),
    ("librera", "Librera"),
    ("fbreader", "FBReader"),
    ("thorium", "Thorium"),
    ("kybook", "KyBook"),
    ("panels", "Panels"),
    ("chunky", "Chunky"),
    ("marvin", "Marvin"),
    ("aldiko", "Aldiko"),
    ("pocketbook", "PocketBook"),
    ("mozilla/", "web browser"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def opds_app_family(user_agent) -> str:
    """One of a fixed list of names; the User-Agent itself is never kept."""
    agent = (user_agent or "").lower()
    return next((family for token, family in _OPDS_APPS if token in agent), "other")


class OpdsCounter:
    def __init__(self):
        self._lock = threading.Lock()
        self._since = _now()
        self._apps = {}

    def record(self, user_agent):
        family = opds_app_family(user_agent)
        with self._lock:
            count = self._apps.get(family, {}).get("requests", 0)
            self._apps[family] = {"requests": count + 1, "last_request_utc": _now()}

    def snapshot(self) -> dict:
        with self._lock:
            return {"counting_since_utc": self._since,
                    "apps": {name: dict(entry) for name, entry in self._apps.items()}}


opds_clients = OpdsCounter()


class JobOutcomes:
    """Last run and last failure of each scheduled job.

    Jobs are grouped by a name taken from the code, never by job id or job
    name, which can hold book and user ids. An exception is kept as its type.
    """

    _MAX_PENDING = 1000

    def __init__(self):
        self._lock = threading.Lock()
        self._since = _now()
        self._jobs = {}  # job id -> (func, runs once)
        self._outcomes = {}

    def register(self, job_id, func, one_off):
        with self._lock:
            self._jobs[job_id] = (func, one_off)
            while len(self._jobs) > self._MAX_PENDING:  # removed before running
                stale = next((key for key, (_f, once) in self._jobs.items() if once), None)
                if stale is None:
                    break
                del self._jobs[stale]

    def record(self, job_id, outcome, exception=None):
        """``outcome`` is "ran", "failed" or "missed"."""
        with self._lock:
            func, one_off = self._jobs.get(job_id, (None, False))
            if one_off:
                del self._jobs[job_id]
            entry = self._outcomes.setdefault(
                _job_label(func), {"ran": 0, "failed": 0, "missed": 0})
            entry[outcome] += 1
            now = _now()
            if outcome != "missed":
                entry["last_run_utc"] = now
            if outcome == "failed":
                entry["last_failure_utc"] = now
                entry["last_failure_type"] = type(exception).__name__

    def snapshot(self) -> dict:
        with self._lock:
            return {"counting_since_utc": self._since,
                    "jobs": {name: dict(entry) for name, entry in self._outcomes.items()}}


def _job_label(func) -> str:
    if func is None:
        return "unknown"
    label = getattr(func, "support_label", None)
    if label:
        return label
    name = getattr(func, "__qualname__", None) or type(func).__name__
    return f"{getattr(func, '__module__', None) or 'unknown'}:{name}"


def code_label(func) -> str:
    """Where a lambda was written, to tell scheduled lambdas apart."""
    code = getattr(func, "__code__", None)
    line = f":{code.co_firstlineno}" if code else ""
    return f"{getattr(func, '__module__', None) or 'unknown'}{line}"


job_outcomes = JobOutcomes()
