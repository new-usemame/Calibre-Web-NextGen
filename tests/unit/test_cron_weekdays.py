# SPDX-License-Identifier: GPL-3.0-or-later
"""A schedule in crontab notation counts its weekdays from Sunday."""
from datetime import datetime, timedelta, timezone

import pytest

from cps.schedule import cron_trigger


def _days(text):
    trigger = cron_trigger(text, timezone.utc)
    now, days = datetime(2026, 12, 27, tzinfo=timezone.utc), []  # a Sunday
    for _ in range(7):
        now = trigger.get_next_fire_time(None, now)
        days.append(now.strftime("%a"))
        now += timedelta(minutes=1)
    return list(dict.fromkeys(days))


@pytest.mark.parametrize("weekdays, expected", [
    ("0", "Sun"), ("7", "Sun"), ("1,3", "Mon Wed"), ("5-7", "Sun Fri Sat"), ("*/2", "Sun Tue Thu Sat"),
    ("1-5/2", "Mon Wed Fri"), ("mon", "Mon"), ("*", "Sun Mon Tue Wed Thu Fri Sat"),
])
def test_weekdays(weekdays, expected):
    assert _days(f"0 3 * * {weekdays}") == expected.split()


@pytest.mark.parametrize("text", ["0 3 * * 8", "0 3 * * 5-1", "0 3 * *", "every day"])
def test_not_a_schedule(text):
    with pytest.raises(ValueError):
        cron_trigger(text)
