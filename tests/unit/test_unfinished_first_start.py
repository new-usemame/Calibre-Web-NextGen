# SPDX-License-Identifier: GPL-3.0-or-later
"""An app.db left by an interrupted first start is moved aside; any other is never touched."""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import unfinished_first_start  # noqa: E402

pytestmark = pytest.mark.unit


def _db(path, *, settings=None, users=2, shelves=0):
    con = sqlite3.connect(path)
    con.execute("create table user (id integer)")
    con.execute("create table shelf (id integer)")
    con.executemany("insert into user values (?)", [(n,) for n in range(users)])
    con.executemany("insert into shelf values (?)", [(n,) for n in range(shelves)])
    if settings is not None:
        con.execute("create table settings (id integer)")
        con.executemany("insert into settings values (?)", [(n,) for n in range(settings)])
    con.commit()
    con.close()


@pytest.mark.parametrize("state", [{}, {"settings": 0}, {"users": 0}, None])
def test_an_unfinished_database_makes_way_and_is_kept(tmp_path, state):
    path = tmp_path / "app.db"
    path.touch() if state is None else _db(path, **state)
    before = path.read_bytes()

    kept = unfinished_first_start.set_aside(str(path))

    assert not path.exists()
    assert Path(kept).read_bytes() == before


@pytest.mark.parametrize("state", [{"settings": 1}, {"users": 3}, {"shelves": 1}, None])
def test_anything_else_stays_as_it_is(tmp_path, state):
    path = tmp_path / "app.db"
    path.write_bytes(b"not a database" * 99) if state is None else _db(path, **state)
    before = path.read_bytes()

    assert unfinished_first_start.set_aside(str(path)) is None
    assert path.read_bytes() == before
