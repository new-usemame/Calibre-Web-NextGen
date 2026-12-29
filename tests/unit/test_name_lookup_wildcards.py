# -*- coding: utf-8 -*-
"""Adding a name with "_" or "%" must not rename another one that it matches as a pattern."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import calibre_db, db, editbooks

pytestmark = pytest.mark.unit


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS calibre")
    db.Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


@pytest.mark.parametrize("db_object, db_type, make", [
    (db.Tags, "tags", lambda name: db.Tags(name)),
    (db.Series, "series", lambda name: db.Series(name, name)),
    (db.Publishers, "publisher", lambda name: db.Publishers(name, None)),
    (db.Authors, "author", lambda name: db.Authors(name, name)),
])
@pytest.mark.parametrize("existing, added", [("to-read", "to_read"), ("100 things", "100%"), ("a\\b", "a_b")])
def test_a_similar_name_is_kept_and_the_new_one_added(session, db_object, db_type, make, existing, added):
    session.add(make(existing))
    session.commit()
    on_book = []
    editbooks.add_objects(on_book, db_object, session, db_type, [added])
    session.commit()
    assert {row.name for row in session.query(db_object)} == {existing, added}
    assert [row.name for row in on_book] == [added]


@pytest.mark.parametrize("existing, added", [("to_read", "To_Read"), ("a\\b%", "A\\B%")])
def test_the_same_name_in_another_case_is_still_the_same(session, existing, added):
    session.add(db.Tags(existing))
    session.commit()
    editbooks.add_objects([], db.Tags, session, "tags", [added])
    session.commit()
    assert [row.name for row in session.query(db.Tags)] == [added]


def test_an_author_name_is_not_a_pattern(session, monkeypatch):
    session.add(db.Authors("J-K", "J-K"))
    session.commit()
    monkeypatch.setattr(calibre_db, "session", session)
    names, renamed = editbooks.prepare_authors("J_K")
    assert names == ["J_K"] and not renamed
    assert [row.name for row in session.query(db.Authors)] == ["J-K"]
