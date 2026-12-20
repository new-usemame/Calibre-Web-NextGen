# SPDX-License-Identifier: GPL-3.0-or-later
"""#2646 -- the library can be sorted by series name.

Books are grouped by series, in reading order inside each series. Books in no
series follow all the others, by title, whichever way the series names run.
"""
import pytest

from tests.unit.koreader_library_world import LibraryWorld


@pytest.fixture()
def world(monkeypatch, tmp_path):
    from cps import db
    from cps.unicode_collation import unicode_sort_key

    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    raw = world.session.connection().connection.driver_connection
    raw.create_function("ng_sort_key", 1, unicode_sort_key)
    raw.create_function("ng_sort_key", 2, unicode_sort_key)

    books = [("Zorro", None, 1.0), ("Emma", None, 9.0), ("Last Dune", "Dune", 10.0),
             ("Second Dune", "Dune", 2.0), ("A Hobbit", "middle-earth", 1.0),
             ("Between Dune", "Dune", 2.5), ("Études", "Élan", 1.0),
             ("Leviathan Wakes", "The Expanse", 1.0)]
    for book_id, (title, series, number) in enumerate(books, 1):
        world.add_book(book_id, title, series=series, series_index=number)
    # Calibre files a series under its sort name; other tools may leave it empty.
    for series in world.session.query(db.Series):
        series.sort = {"The Expanse": "Expanse, The", "Dune": None}.get(series.name, series.name)
    world.session.commit()
    yield world
    world.close()


BY_NAME = ["Second Dune", "Between Dune", "Last Dune", "Études", "Leviathan Wakes",
           "A Hobbit", "Emma", "Zorro"]
REVERSED = ["A Hobbit", "Leviathan Wakes", "Études", "Second Dune", "Between Dune", "Last Dune",
            "Emma", "Zorro"]


@pytest.mark.unit
@pytest.mark.parametrize("sort, expected", [("seriesaz", BY_NAME), ("seriesza", REVERSED)])
@pytest.mark.parametrize("joined", [False, True])
def test_series_by_name_then_number_and_the_rest_by_title(world, sort, expected, joined):
    """With and without the caller joining Series: both kinds of list exist."""
    from cps import db
    from cps.sort_orders import book_sort_order

    query = world.session.query(db.Books.title)
    if joined:
        query = (query.outerjoin(db.books_series_link, db.Books.id == db.books_series_link.c.book)
                 .outerjoin(db.Series))
    assert [title for (title,) in query.order_by(*book_sort_order(sort))] == expected


@pytest.mark.unit
def test_classic_category_pages_keep_the_whole_order():
    """They cut other sorts to one term, which would lose the reading order."""
    from cps import web
    from cps.sort_orders import book_sort_order

    order = book_sort_order("seriesaz")
    assert len(web._category_order((order, "seriesaz", ()))) == len(order)


@pytest.mark.unit
@pytest.mark.parametrize("visitor, saves", [("owner", True), ("guest", False)])
def test_only_someone_who_can_edit_a_shelf_changes_its_saved_order(world, monkeypatch, visitor, saves):
    """Anyone else who sorts it in the classic UI gets that order for themselves."""
    from cps import db, shelf as shelves, ub

    people = {name: world.add_user(name) for name in ("owner", "guest")}
    shelf = ub.Shelf(name="Shared", user_id=people["owner"].id, is_public=1)
    world.session.add(shelf)
    world.session.flush()
    saved = [3, 5, 4]  # Last Dune, A Hobbit, Second Dune
    for place, book_id in enumerate(saved):
        row = ub.BookShelf(shelf=shelf.id, book_id=book_id, order=place)
        row.ub_shelf = shelf
        world.session.add(row)
    world.session.commit()

    for module in (shelves, db):
        monkeypatch.setattr(module, "current_user", people[visitor])
    monkeypatch.setattr(shelves, "calibre_db", world.cdb)
    monkeypatch.setattr(world.cdb.config, "config_books_per_page", 60, raising=False)
    monkeypatch.setattr(world.cdb.config, "config_random_books", 0, raising=False)
    monkeypatch.setattr(shelves, "render_title_template", lambda _page, **shown: shown["entries"])

    with world.app.test_request_context("/"):
        shown = [entry.Books.id for entry in shelves.render_show_shelf(1, shelf.id, 1, "seriesaz")]

    by_series = [4, 3, 5]
    assert shown == by_series
    after = [book_id for (book_id,) in world.session.query(ub.BookShelf.book_id)
             .filter(ub.BookShelf.shelf == shelf.id).order_by(ub.BookShelf.order)]
    assert after == (by_series if saves else saved)
