"""The Statistics page counts what is done in the new interface too, and "All time" is all time."""

import json
from types import SimpleNamespace

import pytest

from cps.services.activity import record_search
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path, temp_cwa_db):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    monkeypatch.setattr("cps.api.actions.calibre_db", w.cdb)
    monkeypatch.setattr("cps.config.standard_login_disabled", lambda: False, raising=False)
    monkeypatch.setattr("cps.cwa_db_loader.load_cwa_db", lambda: SimpleNamespace(CWA_DB=lambda: temp_cwa_db))
    w.stats = temp_cwa_db
    yield w
    w.close()


def _events(world, kind):
    return world.stats.execute_read(
        "SELECT user_name, item_title, extra_data FROM cwa_user_activity WHERE event_type = ?", (kind,))


def test_reading_and_a_wrong_password_are_counted(world):
    world.add_user("anna")
    world.add_book(1, "Emma")
    anna = world.browser("anna")

    assert anna.post("/api/v1/books/1/reader-open", json={"format": "epub"}).status_code == 200
    assert world.browser().post("/api/v1/auth/login", json={"username": "anna", "password": "wrong"}).status_code == 401

    (read,), (refused,) = _events(world, "READ"), _events(world, "LOGIN_FAILED")
    assert read[:2] == ("anna", "Emma") and '"EPUB"' in read[2]
    assert '"username_attempted": "anna"' in refused[2]
    assert world.stats.get_dashboard_stats(days=7)["totals"]["total_reads"] == 1


def test_a_search_asked_for_again_counts_once(world):
    anna = world.add_user("anna")
    for term in ("emma", "emma ", "persuasion", "emma"):
        record_search(anna, term)

    assert [json.loads(extra)["format"] for _, _, extra in _events(world, "SEARCH")] == ["emma", "persuasion"]


def test_all_time_reaches_back_further_than_a_month(temp_cwa_db):
    temp_cwa_db.execute_write(
        "INSERT INTO cwa_user_activity (user_id, user_name, event_type, item_id, timestamp) "
        "VALUES (1, 'anna', 'READ', 5, '2023-02-03 10:00:00')")

    assert temp_cwa_db.get_dashboard_stats(days=None)["totals"]["total_reads"] == 1
    assert temp_cwa_db.get_dashboard_stats(days=30)["totals"]["total_reads"] == 0
    assert temp_cwa_db.get_dashboard_stats(start_date="2023-02-03", end_date="2023-02-03")["totals"]["total_reads"] == 1
