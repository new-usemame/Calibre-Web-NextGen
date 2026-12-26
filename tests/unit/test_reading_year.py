"""A year in books: what this reader finished, on their own calendar, and correcting a date."""

from datetime import datetime

import pytest

from cps import ub
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    monkeypatch.setattr("cps.api.reading_year.calibre_db", w.cdb)
    w.anna, w.ben = w.add_user("anna"), w.add_user("ben")
    for book_id, title in enumerate(("Emma", "Persuasion", "Dracula"), 1):
        w.add_book(book_id, title)
    yield w
    w.close()


def _finish(world, user, book_id, moment, status=ub.ReadBook.STATUS_FINISHED):
    row = ub.ReadBook(user_id=user.id, book_id=book_id, read_status=status)
    world.session.add(row)
    world.session.commit()
    row.read_finished_at = moment
    row.last_modified = datetime(2026, 3, 1)
    world.session.commit()


def _year(client, year, tz="America/New_York"):
    answer = client.get(f"/api/v1/reading-year?year={year}&tz={tz}")
    assert answer.status_code == 200
    return answer.get_json()


def test_new_years_eve_belongs_to_the_readers_own_year(world):
    _finish(world, world.anna, 1, datetime(2026, 1, 1, 3))  # still 31 December in New York
    _finish(world, world.anna, 2, datetime(2026, 5, 4, 12))
    _finish(world, world.anna, 3, None, ub.ReadBook.STATUS_IN_PROGRESS)
    _finish(world, world.ben, 3, datetime(2026, 5, 4, 12))
    anna = world.browser("anna")

    now, before = _year(anna, 2026), _year(anna, 2025)
    assert [(book["title"], book["finished_on"]) for book in now["books"]] == [("Persuasion", "2026-05-04")]
    assert [(book["title"], book["finished_on"]) for book in before["books"]] == [("Emma", "2025-12-31")]
    assert now["years"] == [2026, 2025]
    assert _year(anna, 2026, "UTC")["books"][0]["finished_on"] == "2026-01-01"
    assert world.browser().get("/api/v1/reading-year?year=2026").status_code == 401


def test_a_wrong_date_can_be_corrected_without_telling_the_e_readers(world):
    _finish(world, world.anna, 1, datetime(2026, 5, 4, 12))
    _finish(world, world.ben, 1, datetime(2026, 5, 4, 12))
    told = world.read_row(world.anna, 1).last_modified
    anna = world.browser("anna")

    def put(book_id, day):
        return anna.put("/api/v1/reading-year/finished-on",
                        json={"ids": [book_id], "date": day, "tz": "America/New_York"}).status_code

    assert put(1, "2024-02-29") == 200
    assert [book["finished_on"] for book in _year(anna, 2024)["books"]] == ["2024-02-29"]
    assert world.read_row(world.anna, 1).last_modified == told
    assert put(1, None) == 200
    assert _year(anna, 2024)["books"] == []
    assert world.read_row(world.anna, 1).read_status == ub.ReadBook.STATUS_FINISHED
    assert [put(1, "2999-01-01"), put(1, "soon"), put("1", None), put(2, "2024-02-29")] == [400, 400, 400, 409]
    assert [book["title"] for book in _year(world.browser("ben"), 2026)["books"]] == ["Emma"]
