"""A fetched page count goes into the admin's own whole-number column (#2605)."""
import inspect
from types import SimpleNamespace

import pytest

from cps import constants, db, ub
from cps.services import page_counts
from cps.services.Metadata import parse_page_count
from tests.unit.koreader_library_world import LibraryWorld

# High ids: SQLAlchemy can't un-map a column class, so these stay for the process.
PAGES, WORDS = 912605, 912606


@pytest.fixture
def world(monkeypatch, tmp_path):
    from cps import admin, editbooks, search_metadata
    from cps.api import admin as api_admin, edit

    new = [SimpleNamespace(id=i, datatype=kind) for i, kind in ((PAGES, "int"), (WORDS, "text"))
           if i not in db.cc_classes]
    if new:
        db.CalibreDB.setup_db_cc_classes(new)
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    world.add_user("admin").role |= constants.ROLE_ADMIN | constants.ROLE_EDIT
    ub.session.commit()
    world.add_book(1, "Dune")
    for column_id, label, kind in ((PAGES, "pages", "int"), (WORDS, "words", "text")):
        world.session.add(db.CustomColumns(
            id=column_id, label=label, name=label.title(), datatype=kind, mark_for_delete=False,
            editable=True, display="{}", is_multiple=False, normalized=kind == "text"))
    world.session.commit()
    for module in (admin, api_admin, edit, editbooks, search_metadata):
        monkeypatch.setattr(module, "calibre_db", world.cdb)
    monkeypatch.setattr(page_counts.config, "config_columns_to_ignore", None, raising=False)
    world.choose = lambda column: monkeypatch.setattr(
        page_counts.config, "config_page_count_column", column, raising=False)
    world.choose(PAGES)
    yield world
    world.close()


def saved(world):
    return [row.value for row in world.session.query(db.cc_classes[PAGES]).filter_by(book=1)]


def test_an_import_fills_an_empty_count_once(world):
    book = world.session.get(db.Books, 1)
    assert page_counts.fill_if_empty(world.cdb, book, 412)
    world.session.commit()
    world.session.expire_all()
    assert not page_counts.fill_if_empty(world.cdb, book, 999)
    world.session.commit()
    assert saved(world) == [412]


@pytest.mark.parametrize("column,pages", [(0, 412), (WORDS, 412), (77, 412), (PAGES, None)])
def test_an_import_writes_nothing_without_a_usable_column_and_count(world, column, pages):
    world.choose(column)
    assert not page_counts.fill_if_empty(world.cdb, world.session.get(db.Books, 1), pages)
    world.session.commit()
    assert saved(world) == []


def test_the_editor_is_told_which_field_to_fill(world):
    editor = world.browser("admin")
    key = editor.get("/api/v1/books/1/metadata").get_json()["page_count_column"]
    assert key == f"custom_column_{PAGES}"
    world.choose(WORDS)
    assert editor.get("/api/v1/books/1/metadata").get_json()["page_count_column"] is None


@pytest.mark.parametrize("value,expected", [
    (412, 412), ("412", 412), (" 412 ", 412), (None, None), (0, None), (-3, None), ("about 400", None), (10 ** 9, None)])
def test_only_a_believable_count_is_taken(value, expected):
    assert parse_page_count(value) == expected


def test_sources_pass_their_page_count_on():
    from cps.metadata_provider.goodreads import Goodreads
    from cps.metadata_provider.google import Google
    from cps.metadata_provider.openlibrary import OpenLibrary

    google = Google()._parse_search_result(
        {"id": "x", "volumeInfo": {"title": "Dune", "authors": ["Frank Herbert"], "pageCount": 541}}, "", "en")
    library = OpenLibrary()._parse_doc(
        {"key": "/works/OL893414W", "title": "Dune", "number_of_pages_median": 605}, "", "en")
    goodreads = Goodreads._parse_book(
        '<script type="application/ld+json">{"@type": "Book", "name": "Dune", "numberOfPages": 658}</script>',
        "https://www.goodreads.com/book/show/44767458")
    assert [record.page_count for record in (google, library, goodreads)] == [541, 605, 658]


def test_hardcover_passes_on_the_count_of_a_book_and_of_each_edition():
    from cps.metadata_provider.hardcover import Hardcover

    source = Hardcover()
    book = source._parse_title_result({"document": {"id": "1", "title": "Dune", "pages": 704}}, "", "en")
    editions = source._parse_edition_results(
        {"id": 1, "slug": "dune", "editions": [{"id": 5, "title": "Dune", "pages": 896}, {"id": 6, "title": "Dune"}]},
        "", "en")
    assert [record.page_count for record in (book, *editions)] == [704, 896, None]


def _save_admin(world, monkeypatch, body):
    from cps.api import admin as mod
    from cps.api import options

    config = SimpleNamespace(
        config_theme=1, config_books_per_page=20, config_random_books=4, config_authors_max=0,
        config_calibre_web_title="t", config_default_language="all", config_default_locale="en",
        config_server_announcement="", config_page_count_column=PAGES, save=lambda: None)
    monkeypatch.setattr(mod, "config", config)
    monkeypatch.setattr(mod, "current_user", SimpleNamespace(
        is_authenticated=True, is_anonymous=False, role_admin=lambda: True, id=1))
    monkeypatch.setattr(mod, "locale_options", lambda: [])
    monkeypatch.setattr(mod, "book_language_options", lambda: [])
    with world.app.test_request_context("/api/v1/admin/config", method="POST", json=body):
        answer = inspect.unwrap(mod.admin_update_config)()
    return config, answer


def test_the_admin_page_offers_and_saves_only_whole_number_columns(world, monkeypatch):
    config, answer = _save_admin(world, monkeypatch, {"config_page_count_column": 0})
    assert config.config_page_count_column == 0
    assert answer.get_json()["page_count_columns"] == [{"id": PAGES, "name": "Pages"}]
    config, answer = _save_admin(world, monkeypatch, {"config_page_count_column": WORDS})
    assert (config.config_page_count_column, answer[1]) == (PAGES, 400)


def test_a_column_deleted_in_calibre_does_not_block_the_admin_page(world, monkeypatch):
    world.session.query(db.CustomColumns).delete()
    world.session.commit()
    # The page sends every setting back, the dead column included.
    config, answer = _save_admin(world, monkeypatch, {
        "config_books_per_page": 30, "config_page_count_column": PAGES})
    assert config.config_books_per_page == 30
    assert answer.get_json()["page_count_columns"] == []


def test_a_library_that_cannot_be_read_offers_no_columns_instead_of_failing():
    """The admin settings page asks for this list; it must open all the same."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    session = sessionmaker(bind=create_engine("sqlite://"))()      # no Calibre tables in it
    assert page_counts.whole_number_columns(SimpleNamespace(session=session)) == []
