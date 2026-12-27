# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Open Library and archive.org limiters are independent and non-blocking.

Timing tolerances are generous: the point is that one limiter never waits on
the other's lock, not that the host clock is precise.
"""
from __future__ import annotations

import threading
import time

import pytest

from cps.services import openlibrary_edition as ol

pytestmark = pytest.mark.unit


def test_limiter_spaces_successive_calls():
    limiter = ol._Limiter(lambda: 0.05)
    started = time.monotonic()
    limiter.wait()
    limiter.wait()
    assert time.monotonic() - started >= 0.04


def test_a_sleeping_limiter_does_not_block_the_other_service():
    slow = ol._Limiter(lambda: 0.25)
    fast = ol._Limiter(lambda: 0.0)
    slow.wait()                      # first slot is free
    thread = threading.Thread(target=slow.wait)   # this one has to sleep
    thread.start()
    try:
        time.sleep(0.05)
        started = time.monotonic()
        fast.wait()
        assert time.monotonic() - started < 0.1
    finally:
        thread.join()


def test_interval_is_read_on_every_reservation():
    intervals = iter([0.0, 0.0, 0.0])
    limiter = ol._Limiter(lambda: next(intervals))
    limiter.wait()
    limiter.wait()
    limiter.wait()
