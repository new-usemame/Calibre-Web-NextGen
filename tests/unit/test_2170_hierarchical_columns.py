# SPDX-License-Identifier: GPL-3.0-or-later
"""Hierarchical custom columns against a real library schema (#2170).

The detection scan runs on every advanced search that names a text custom
column, so it has to survive the libraries people actually have: ones that
also carry numeric, rating or yes/no columns, whose values are not strings.
"""
import itertools
import random

import flask
import pytest
from sqlalchemy import Column, Integer, String, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from cps import db, hierarchy


pytestmark = pytest.mark.unit


@pytest.fixture()
def mixed_library(monkeypatch):
    """A text column holding a hierarchy beside an int and a bool column."""
    base = declarative_base()

    class Subjects(base):
        __tablename__ = "custom_column_2"
        id = Column(Integer, primary_key=True)
        value = Column(String)

    class Pages(base):
        __tablename__ = "custom_column_3"
        id = Column(Integer, primary_key=True)
        book = Column(Integer)
        value = Column(Integer)

    class Finished(base):
        __tablename__ = "custom_column_4"
        id = Column(Integer, primary_key=True)
        book = Column(Integer)
        value = Column(Integer)

    engine = create_engine("sqlite://")
    db.CustomColumns.__table__.create(engine)
    for table in (Subjects, Pages, Finished):
        table.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO custom_columns (id, label, name, datatype, is_multiple) VALUES "
            "(2, 'subjects', 'Subjects', 'text', 1), (3, 'pages', 'Pages', 'int', 0), "
            "(4, 'finished', 'Finished', 'bool', 0)"))
        connection.execute(Subjects.__table__.insert(), [
            {"id": 1, "value": "Computers"}, {"id": 2, "value": "Computers.DB"}])
        connection.execute(Pages.__table__.insert(), [{"id": 1, "book": 1, "value": 320}])
        connection.execute(Finished.__table__.insert(), [{"id": 1, "book": 1, "value": 1}])

    monkeypatch.setattr(db, "cc_classes", {2: Subjects, 3: Pages, 4: Finished})
    calibre = db.CalibreDB.__new__(db.CalibreDB)
    session = sessionmaker(bind=engine)()
    calibre.session = session
    try:
        yield calibre
    finally:
        session.close()
        engine.dispose()


def test_detection_ignores_non_text_columns_instead_of_crashing(mixed_library):
    assert mixed_library.get_hierarchical_column_ids() == {2}


def _pairwise(values):
    vset = {v.strip() for v in values if v}
    return any(other.startswith(v + ".") for v in vset for other in vset)


def test_linear_detection_agrees_with_the_pairwise_definition():
    """Every small value set over an alphabet that exercises the separator,
    spaces, near-miss prefixes and empty segments gives the same answer."""
    atoms = ["A", "A.B", "A B", "AB", "A.", ".A", "A..B", "B.A", " A", "A.B.C", "778.3", "778"]
    for size in range(0, 4):
        for combo in itertools.combinations(atoms, size):
            assert hierarchy.is_hierarchical_value_set(combo) == _pairwise(combo), combo
    rng = random.Random(2170)
    for _ in range(300):
        combo = rng.sample(atoms, rng.randint(1, len(atoms)))
        assert hierarchy.is_hierarchical_value_set(combo) == _pairwise(combo), combo


def test_a_pagination_link_names_its_own_page_not_the_current_one():
    """Views that take ?page= (the custom-column tree among them) must not have
    every numbered link rewritten back to the page being shown."""
    from cps.jinjia import url_for_other_page

    app = flask.Flask(__name__)
    app.add_url_rule("/custom_column/<int:column_id>/<path:category_path>",
                     "cc", lambda column_id, category_path: "")
    with app.test_request_context("/custom_column/5/Computers.DB?page=2&sort_param=abc"):
        link = url_for_other_page(3)
    assert "page=3" in link
    assert "page=2" not in link
    assert "sort_param=abc" in link


def test_every_node_lists_exactly_the_books_the_tree_counts(monkeypatch):
    """The tree counts and the node's book list come from one definition, so
    oddly spelled values (empty segments, spaces around dots, a slash, a
    different case) are listed where they are counted, and a book filed at
    two depths is counted once."""
    base = declarative_base()

    class Subjects(base):
        __tablename__ = "custom_column_9"
        id = Column(Integer, primary_key=True)
        book = Column(Integer)
        value = Column(String)

    rows = [(1, "Computers"), (2, "Computers.DB"), (3, "Computers..DB"),
            (4, " Fiction . Mystery "), (5, "AC/DC.Live"), (6, "computers.DB"),
            (7, "Computers.DB"), (7, "Computers.DB.SQL"), (8, "ComputersX"),
            (9, "Science.")]
    engine = create_engine("sqlite://")
    Subjects.__table__.create(engine)
    with engine.begin() as connection:
        connection.execute(Subjects.__table__.insert(), [
            {"id": i, "book": book, "value": value} for i, (book, value) in enumerate(rows, 1)])
    monkeypatch.setitem(db.cc_classes, 9, Subjects)
    calibre = db.CalibreDB.__new__(db.CalibreDB)
    session = sessionmaker(bind=engine)()
    try:
        tree = hierarchy.parse_tag_hierarchy(rows)

        def walk(nodes):
            for node in nodes:
                yield node
                yield from walk(node["children"])

        for node in walk(tree):
            listed = {book for (book,) in session.query(Subjects.book).filter(
                calibre.hierarchical_cc_filter(9, node)).distinct()}
            assert len(listed) == node["total_count"], node["path"]

        by_path = {node["path"]: node for node in walk(tree)}
        assert by_path["Computers.DB"]["total_count"] == 3      # books 2, 3, 7
        assert by_path["Computers"]["total_count"] == 4         # + book 1, not 6 or 8
        assert by_path["Fiction.Mystery"]["total_count"] == 1
        assert by_path["AC/DC.Live"]["total_count"] == 1
        assert by_path["Science"]["total_count"] == 1
    finally:
        session.close()
        engine.dispose()


def test_the_tree_page_shows_every_level_with_its_distinct_book_count():
    """The column overview renders get_hierarchical_tree's nodes as they are:
    every level shows its distinct-book count, and value text is escaped."""
    import os
    import re
    from jinja2 import Environment, FileSystemLoader

    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, os.pardir)
    env = Environment(loader=FileSystemLoader(root), autoescape=True)
    env.globals["url_for"] = lambda endpoint, **kw: "/%s/%s" % (kw.get("column_id"), kw.get("category_path"))
    # The macros file is compiled as a whole, so filters used by any macro must
    # exist even when this test renders only render_details_tree.
    env.filters["breadcrumb_trail"] = hierarchy.breadcrumb_trail
    env.filters["classic_hierarchy_route_path"] = hierarchy.classic_route_path
    template = env.from_string(
        "{% from 'cps/templates/macros/hierarchy.html' import render_details_tree %}"
        "{{ render_details_tree(tree, 10) }}")
    tree = hierarchy.parse_tag_hierarchy(
        [(1, "Computers"), (2, "Computers.DB"), (2, "Computers.DB.SQL"), (3, "Fiction.<b>")])
    html = template.render(tree=tree)
    counts = dict(re.findall(r'data-path="([^"]+)".*?badge badge-sm">(\d+)<', html, re.S))
    assert counts == {"Computers": "2", "Computers.DB": "1", "Computers.DB.SQL": "1",
                      "Fiction": "1", "Fiction.&lt;b&gt;": "1"}
    assert "<b>" not in html


def test_configured_empty_hierarchy_and_atomic_dewey_do_not_depend_on_values(mixed_library):
    session = mixed_library.session
    session.execute(text("CREATE TABLE preferences (key TEXT PRIMARY KEY, val TEXT)"))
    session.execute(text("INSERT INTO preferences VALUES ('categories_using_hierarchy', '[\"#subjects\"]')"))
    session.execute(text("DELETE FROM custom_column_2"))
    session.commit()
    assert mixed_library.get_hierarchical_column_ids(ttl=0) == {2}
    session.execute(text("INSERT INTO custom_column_2 (id,value) VALUES (1,'778'),(2,'778.3')"))
    session.execute(text("UPDATE preferences SET val='[]' WHERE key='categories_using_hierarchy'"))
    session.commit()
    assert mixed_library.get_hierarchical_column_ids(ttl=0) == set()
    assert mixed_library.is_flat_cc_column(2)


def test_missing_calibre_hierarchy_preference_defaults_flat(mixed_library):
    mixed_library.session.execute(text("CREATE TABLE preferences (key TEXT PRIMARY KEY, val TEXT)"))
    mixed_library.session.commit()
    assert mixed_library.get_hierarchical_column_ids(ttl=0) == set()


def test_calibre_hierarchy_setting_change_is_visible_without_cache_expiry(mixed_library):
    session = mixed_library.session
    session.execute(text("CREATE TABLE preferences (key TEXT PRIMARY KEY, val TEXT)"))
    session.execute(text("INSERT INTO preferences VALUES ('categories_using_hierarchy', '[]')"))
    session.commit()
    assert mixed_library.get_hierarchical_column_ids() == set()
    session.execute(text("UPDATE preferences SET val='[\"#subjects\"]' WHERE key='categories_using_hierarchy'"))
    session.commit()
    assert mixed_library.get_hierarchical_column_ids() == {2}


def test_hierarchy_preference_comes_from_attached_calibre_library(mixed_library):
    session = mixed_library.session
    session.execute(text("ATTACH DATABASE ':memory:' AS calibre"))
    session.execute(text("CREATE TABLE calibre.preferences (key TEXT PRIMARY KEY, val TEXT)"))
    session.execute(text("INSERT INTO calibre.preferences VALUES ('categories_using_hierarchy', '[\"#subjects\"]')"))
    session.execute(text("DELETE FROM custom_column_2"))
    session.commit()
    assert mixed_library.get_hierarchical_column_ids() == {2}


def test_unreadable_preference_is_not_an_invented_hierarchy(mixed_library, monkeypatch):
    from sqlalchemy.exc import OperationalError
    def unavailable(*args, **kwargs):
        raise OperationalError('SELECT preference', {}, Exception('unavailable'))
    monkeypatch.setattr(mixed_library.session, 'execute', unavailable)
    assert mixed_library.get_hierarchical_column_ids() == set()
