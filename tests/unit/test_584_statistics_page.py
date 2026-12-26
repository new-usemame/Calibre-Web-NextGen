"""The Statistics page of the new interface: who used what, on the reader's own calendar, for admins only."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from cps import constants
from cps.api.admin_statistics import _columns, _first_day
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path, temp_cwa_db):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    for module in ("admin_statistics", "reading_year"):
        monkeypatch.setattr(f"cps.api.{module}.calibre_db", w.cdb)
    monkeypatch.setattr("cps.api.admin_statistics.load_cwa_db", lambda: SimpleNamespace(CWA_DB=lambda: temp_cwa_db))
    w.stats = temp_cwa_db
    w.anna, w.ben, root = w.add_user("anna"), w.add_user("ben"), w.add_user("root")
    root.role |= constants.ROLE_ADMIN
    w.session.commit()
    yield w
    w.close()


def _did(world, user, event, item=None, title=None, days_ago=1, extra=None):
    at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    world.stats.execute_write(
        "INSERT INTO cwa_user_activity (user_id, user_name, event_type, item_id, item_title, extra_data, timestamp) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (user and user.id, user.name if user else "Anonymous", event, item, title, extra, at.strftime("%Y-%m-%d %H:%M:%S")))


def test_the_period_and_the_person_decide_what_is_counted(world):
    world.add_book(1, "Emma")
    for _ in range(3):
        _did(world, world.anna, "READ", 7, "A deleted book")
    _did(world, world.anna, "READ", 1, "Emma")
    _did(world, world.ben, "DOWNLOAD", 1, "Emma")
    _did(world, world.ben, "READ", 1, "Emma", days_ago=100)
    _did(world, None, "LOGIN_FAILED", extra='{"username_attempted": "root", "ip": "10.0.0.9"}')
    root = world.browser("root")

    def ask(**query):
        answer = root.get("/api/v1/admin/statistics", query_string=query)
        assert answer.status_code == 200, answer.data
        return answer.get_json()

    month = ask(period="month")
    assert month["events"] == {"READ": 4, "DOWNLOAD": 1, "LOGIN_FAILED": 1, "LOGIN": 1}   # root, just now
    assert len(month["used"]["points"]) == 30 and sum(count for _, count in month["used"]["points"]) == 5
    # A book two people used comes before one that a single reader opened more often.
    assert [(book["id"], book["title"], book["people"]) for book in month["books"]] == [(1, "Emma", 2), (None, "A deleted book", 1)]
    assert [(one["name"], one["address"], one["times"]) for one in month["failed"]["latest"]] == [("root", "10.0.0.9", 1)]
    assert month["library"]["books"] == 1
    assert ask(period="all")["events"]["READ"] == 5

    ben = ask(period="month", user=world.ben.id)
    assert ben["events"] == {"DOWNLOAD": 1} and [one["name"] for one in ben["people"]] == ["ben"]
    assert "failed" not in ben

    lines = root.get(f"/api/v1/admin/statistics/activity.csv?period=month&user={world.ben.id}").get_data(as_text=True).splitlines()
    assert len(lines) == 2 and ",ben,DOWNLOAD,1,Emma," in lines[1]


def test_only_admins_see_it(world):
    for address in ("statistics", "statistics/activity.csv"):
        assert world.browser("anna").get(f"/api/v1/admin/{address}").status_code == 403


def test_a_late_evening_counts_for_that_day_where_the_admin_lives():
    from datetime import date
    from zoneinfo import ZoneInfo
    today = date(2026, 3, 2)
    week = _columns([("2026-03-02 03", 2)], _first_day("week", today), today, ZoneInfo("America/New_York"))
    assert week["points"][-2:] == [("2026-03-01", 2), ("2026-03-02", 0)]
    assert _first_day("year", date(2026, 12, 25)) == date(2026, 1, 1)
    assert _first_day("year", today) == date(2025, 4, 1)
