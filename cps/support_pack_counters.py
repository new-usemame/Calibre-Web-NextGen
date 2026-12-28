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
