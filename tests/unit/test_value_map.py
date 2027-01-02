# -*- coding: utf-8 -*-
"""Value map for list metadata (#2438, Discussion #2481): matching and plan."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import db, ub
from cps.services import value_map as vm
from tests.unit.value_map_world import app_db  # noqa: F401

pytestmark = pytest.mark.unit


def _map(field, raw):
    rules, errors = vm.clean_rules(field, raw)
    assert errors == []
    return vm.ValueMap.from_rules(rules)


def test_fold_ignores_case_accents_and_spacing():
    assert vm.fold("  Ésotérisme ") == vm.fold("esoterisme")
    assert vm.fold("Fiction /  Thrillers") == vm.fold("fiction / thrillers")


def test_rename_split_drop_and_untouched():
    tags = _map("tags", {
        "Fiction / Thrillers": ["Thriller"],
        "Action & Adventure": ["Action", "Adventure"],
        "General": [],
    })
    assert tags.map_values(["fiction / thrillers", "Action & Adventure", "General", "Dragons"]) == [
        "Thriller", "Action", "Adventure", "Dragons"]


def test_target_is_the_canonical_spelling_and_duplicates_collapse():
    tags = _map("tags", {"Suspense": ["Thriller"]})
    assert tags.map_values(["thriller", "Suspense"]) == ["Thriller"]


def test_values_no_rule_covers_stay_as_they_are():
    # Two spellings that fold alike are only merged by a rule. With no rule they
    # are left alone; the page promises values no rule covers stay as they are.
    assert vm.ValueMap().map_values(["Montreal (Quebec)", "Montréal (Québec)"]) == [
        "Montreal (Quebec)", "Montréal (Québec)"]
    assert vm.ValueMap().map_values(["Dragons", "Dragons"]) == ["Dragons"]


def test_clean_rules_rejects_bad_input():
    rules, errors = vm.clean_rules("tags", [
        {"incoming": "", "targets": []},
        {"incoming": "A, B", "targets": ["A"]},
        {"incoming": "Crime", "targets": ["Thriller"]},
        {"incoming": "crime", "targets": ["Mystery"]},
    ])
    assert [r["incoming"] for r in rules] == ["Crime"]
    assert len(errors) == 3


@pytest.mark.parametrize("raw", [
    [{"incoming": "Penguin", "targets": ["Penguin Books", "Viking"]}],  # what Save sends
    {"Penguin": ["Penguin Books", "Viking"]},                          # an export or tag_map.json import
])
def test_single_valued_field_refuses_split_at_save_and_import(raw):
    rules, errors = vm.clean_rules("publishers", raw)
    assert rules == [] and errors == ["rule 1: a single-valued field maps to one value or none"]
    # The same rule is a split for a multi-valued field.
    rules, errors = vm.clean_rules("tags", raw)
    assert errors == [] and rules[0]["targets"] == ["Penguin Books", "Viking"]
    # Spellings of one value are one target, not a split.
    rules, errors = vm.clean_rules("publishers", {"Zebra Books": ["Zebra", "zebra"]})
    assert errors == [] and rules[0]["targets"] == ["Zebra"]


def test_clean_rules_accepts_the_export_and_legacy_map_shapes():
    rules, errors = vm.clean_rules("tags", {"Suspense": "Thriller"})
    assert errors == [] and rules[0]["targets"] == ["Thriller"]


@pytest.fixture
def library():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS calibre")
    db.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    session.execute(db.Books.__table__.insert(), [
        {"id": i, "title": f"Book {i}", "sort": f"Book {i}", "path": f"b{i}", "author_sort": ""}
        for i in (1, 2, 3)
    ])
    session.execute(db.Tags.__table__.insert(), [
        {"id": 1, "name": "Fiction / Thrillers"}, {"id": 2, "name": "thriller"},
        {"id": 3, "name": "General"}, {"id": 4, "name": "Dragons"},
    ])
    session.execute(db.books_tags_link.insert(), [
        {"book": 1, "tag": 1}, {"book": 1, "tag": 3},
        {"book": 2, "tag": 2},
        {"book": 3, "tag": 4},
    ])
    session.execute(db.Publishers.__table__.insert(), [
        {"id": 1, "name": "Zebra Books", "sort": "Zebra Books"}, {"id": 2, "name": "Zebra", "sort": "Zebra"},
    ])
    session.execute(db.books_publishers_link.insert(), [
        {"book": 1, "publisher": 1}, {"book": 2, "publisher": 2},
    ])
    session.commit()
    return session


def _tags(session):
    session.expire_all()
    return {b.id: [t.name for t in b.tags] for b in session.query(db.Books).order_by(db.Books.id)}


def test_plan_lists_only_books_that_change(library):
    tags = _map("tags", {"Fiction / Thrillers": ["Thriller"], "General": []})
    changes = vm.plan(library, tags, "tags")
    assert [(c["book_id"], c["old"], c["new"]) for c in changes] == [
        (1, ["Fiction / Thrillers", "General"], ["Thriller"]),
        (2, ["thriller"], ["Thriller"]),
    ]
    assert _tags(library)[1] == ["Fiction / Thrillers", "General"]  # nothing written


def test_library_values_counts_books(library):
    values = vm.library_values(library, "tags")
    assert {v["name"]: v["count"] for v in values} == {
        "Fiction / Thrillers": 1, "thriller": 1, "General": 1, "Dragons": 1}


def _rules(raw, in_use=None):
    return vm.IncomingRules(vm.ValueMap.from_rules(vm.clean_rules("tags", raw)[0]), in_use)


def test_new_values_follow_the_rules_and_the_rest_is_kept():
    rules = _rules({"General": [], "Suspense": ["Thriller"], "Fiction / Horror": ["Horror", "Fiction"]})
    assert rules.apply(["general", " Suspense ", "THRILLER", "Fiction / Horror", "Dragons", "", None]) == (
        ["Thriller", "Horror", "Fiction", "Dragons"], [])


def test_unknown_values_are_left_out_only_when_asked():
    rules = _rules({"General": [], "Suspense": ["Thriller"]}, ["Dragons", "Ésotérisme"])
    # Dropped by a rule: not reported as left out. A rule's target is known even
    # though no book carries it, and a near match takes the library's spelling.
    assert rules.apply(["General", "Suspense", "dragons", "FIC030000", "Esoterisme"]) == (
        ["Thriller", "Dragons", "Ésotérisme"], ["FIC030000"])


def test_a_fault_in_the_rules_costs_a_book_no_tags(monkeypatch):
    def broken(*_args):
        raise RuntimeError("app.db is locked")
    monkeypatch.setattr(vm, "load_map", broken)
    assert vm.map_incoming("tags", ["Anything"], object(), {}) == ["Anything"]


def _save(app_db, raw):
    for rule in vm.clean_rules("tags", raw)[0]:
        app_db.add(ub.MetadataValueRule(field="tags", **rule))
    app_db.commit()


@pytest.fixture
def imported(library):
    """``library`` as the importer meets it: a plain sqlite3 connection."""
    library.execute(db.Metadata_Dirtied.__table__.delete())
    library.commit()
    return library.connection().connection.driver_connection


def _names(con, book_id):
    return [name for (name,) in con.execute(
        "SELECT t.name FROM tags t JOIN books_tags_link l ON l.tag = t.id WHERE l.book = ? ORDER BY l.rowid",
        (book_id,))]


def test_an_imported_book_gets_its_tags_tidied(imported, app_db):
    _save(app_db, {"Fiction / Thrillers": ["Thriller", "Fiction"], "General": []})
    assert vm.tidy_new_books(imported, "tags", [1], {}, app_db) == [1]
    # Book 2 already uses "thriller": calibre keeps one row for both spellings,
    # and another book's tag is not an import's to rename.
    assert _names(imported, 1) == ["thriller", "Fiction"]
    assert _names(imported, 2) == ["thriller"]
    assert {n for (n,) in imported.execute("SELECT name FROM tags")} == {"thriller", "Fiction", "Dragons"}
    assert imported.execute("SELECT book FROM metadata_dirtied").fetchall() == [(1,)]
    # Running it again finds nothing to do.
    assert vm.tidy_new_books(imported, "tags", [1], {}, app_db) == []


def test_an_imported_books_own_tag_takes_the_rules_spelling(imported, app_db):
    _save(app_db, {"Suspense": ["Thriller"]})
    assert vm.tidy_new_books(imported, "tags", [2], {}, app_db) == [2]
    assert _names(imported, 2) == ["Thriller"]


@pytest.mark.parametrize("mode, expected", [
    ("off", ["Dragons"]), ("rules", ["Dragons"]), ("known", [])])
def test_the_setting_decides_about_a_new_books_unknown_tags(imported, app_db, mode, expected):
    vm.tidy_new_books(imported, "tags", [3], {vm.NEW_VALUES_SETTINGS["tags"]: mode}, app_db)
    assert _names(imported, 3) == expected


def test_switched_off_the_rules_leave_new_books_alone(imported, app_db):
    _save(app_db, {"General": []})
    assert vm.tidy_new_books(imported, "tags", [1], {vm.NEW_VALUES_SETTINGS["tags"]: "off"}, app_db) == []
    assert _names(imported, 1) == ["Fiction / Thrillers", "General"]


@pytest.mark.parametrize("raw", [
    {"A": ["Thriller"], "B": ["thriller"]},
    {"A": [" "]},
])
def test_rules_reject_ambiguous_spelling_and_accidental_blank_drops(raw):
    """Imports must neither disagree on canonical spelling nor turn blanks into drops."""
    _, errors = vm.clean_rules("tags", raw)
    assert errors


@pytest.mark.parametrize("mode, expected", [("off", "Penguin Books Ltd"), ("rules", "Penguin"), ("known", "Penguin")])
def test_an_imported_book_gets_its_publisher_tidied(imported, app_db, mode, expected):
    """calibre sorts publishers by their own column, so a new row needs it too."""
    app_db.add(ub.MetadataValueRule(field="publishers", incoming="Penguin Books Ltd",
                                    incoming_key="penguin books ltd", targets=["Penguin"]))
    app_db.commit()
    imported.execute("INSERT INTO publishers (id, name, sort) VALUES (9, 'Penguin Books Ltd', 'Penguin Books Ltd')")
    imported.execute("INSERT INTO books_publishers_link (book, publisher) VALUES (3, 9)")
    # The tags setting says nothing about publishers, and the other way round.
    settings = {vm.NEW_VALUES_SETTINGS["tags"]: "off", vm.NEW_VALUES_SETTINGS["publishers"]: mode}
    assert vm.tidy_new_books(imported, "publishers", [3], settings, app_db) == ([] if mode == "off" else [3])
    assert imported.execute("SELECT p.name, p.sort FROM publishers p JOIN books_publishers_link l"
                            " ON l.publisher = p.id WHERE l.book = 3").fetchall() == [(expected, expected)]
    assert vm.tidy_new_books(imported, "tags", [3], settings, app_db) == []


def test_unknown_publishers_are_left_out_only_when_asked(imported, app_db):
    imported.execute("INSERT INTO publishers (id, name, sort) VALUES (9, 'Nobody', 'Nobody')")
    imported.execute("UPDATE books_publishers_link SET publisher = 1 WHERE book = 2")
    imported.execute("INSERT INTO books_publishers_link (book, publisher) VALUES (3, 9)")
    known = {vm.NEW_VALUES_SETTINGS["publishers"]: "known"}
    assert vm.tidy_new_books(imported, "publishers", [2, 3], {}, app_db) == []
    assert vm.tidy_new_books(imported, "publishers", [2, 3], known, app_db) == [3]
    assert imported.execute("SELECT book, publisher FROM books_publishers_link ORDER BY book").fetchall() == [(1, 1), (2, 1)]
