# SPDX-License-Identifier: GPL-3.0-or-later
"""#2728: last run and last failure of each scheduled job."""

import json
import time

import pytest

from cps.support_pack_counters import JobOutcomes, job_outcomes


@pytest.mark.unit
def test_counts_by_code_name_without_ids_or_messages():
    outcomes = JobOutcomes()

    def send_job():
        pass

    outcomes.register("send-book-41-user-7", send_job, False)
    outcomes.record("send-book-41-user-7", "ran")
    outcomes.record("send-book-41-user-7", "failed", ValueError("alice@example.org"))
    out = outcomes.snapshot()
    (name, entry), = out["jobs"].items()
    assert name.endswith("send_job")
    assert (entry["ran"], entry["failed"], entry["missed"]) == (1, 1, 0)
    assert entry["last_failure_type"] == "ValueError" and entry["last_failure_utc"]
    text = json.dumps(out)
    assert "alice" not in text and "41" not in name


@pytest.mark.unit
def test_real_scheduler_reports_a_failing_job():
    from apscheduler.triggers.date import DateTrigger
    from cps.services.background_scheduler import BackgroundScheduler

    def exploding_support_pack_job():
        raise KeyError("private")

    BackgroundScheduler().schedule(exploding_support_pack_job, DateTrigger())

    def entry():
        return next((e for n, e in job_outcomes.snapshot()["jobs"].items()
                     if n.endswith("exploding_support_pack_job")), None)

    deadline = time.monotonic() + 5
    while entry() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    assert entry()["failed"] == 1 and entry()["last_failure_type"] == "KeyError"
