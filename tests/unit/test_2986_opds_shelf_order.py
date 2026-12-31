from datetime import datetime, timezone
from xml.etree import ElementTree

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from cps import db, opds, ub
from tests.unit.opds_feed_world import opds_route_app
from tests.unit.test_1939_public_shelf_listing import opds_library


def test_shelf_order_across_pages(opds_library, monkeypatch):
    session, cdb, user, shelf, _ = opds_library
    shelf.books[0].date_added = datetime(2025, 1, 1, tzinfo=timezone.utc)
    shelf.books.extend([
        ub.BookShelf(book_id=1, order=2, date_added=datetime(2025, 3, 1, tzinfo=timezone.utc)),
        ub.BookShelf(book_id=3, order=3, date_added=datetime(2025, 2, 1, tzinfo=timezone.utc)),
    ])
    session.commit()
    monkeypatch.setattr(db, "current_user", user)
    monkeypatch.setattr(opds, "calibre_db", cdb)
    monkeypatch.setattr(opds.auth, "current_user", lambda: user)
    monkeypatch.setattr(opds.config, "config_books_per_page", 1, raising=False)
    monkeypatch.setattr(opds.config, "config_read_column", 0, raising=False)
    monkeypatch.setattr(opds.config, "config_calibre_web_title", "Test", raising=False)
    monkeypatch.setattr(opds, "_entry_shared_places", lambda _entries: {})
    client = opds_route_app().test_client()
    index = ElementTree.fromstring(client.get("/opds/shelfindex").data)
    path = index.find("{*}entry/{*}link[@rel='subsection']").get("href")

    def pages(query=""):
        first = ElementTree.fromstring(client.get(path + query).data)
        second = ElementTree.fromstring(client.get(first.find("{*}link[@rel='next']").get("href")).data)
        book_id = "{*}entry/{http://calibre.kovidgoyal.net/2009/metadata}id"
        return [page.findtext(book_id) for page in (first, second)]

    assert pages() == ["2", "1"]
    assert pages("?sort=new") == ["1", "3"]
    user.opds_shelves_newest_first = 1
    session.commit()
    assert pages() == ["1", "3"]
    assert pages("?sort=order") == ["2", "1"]


def test_existing_account_keeps_shelf_order_across_upgrades(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    ub.Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(ub.User(name="reader", email="reader@example.invalid", password=""))
        session.commit()
        session.execute(text("ALTER TABLE user DROP COLUMN opds_shelves_newest_first"))
        session.commit()
        ub.migrate_user_table(engine, session)
        user = session.query(ub.User).one()
        assert user.opds_shelves_newest_first == 0
        user.opds_shelves_newest_first = 1
        session.commit()
        ub.migrate_user_table(engine, session)
        assert user.opds_shelves_newest_first == 1
    engine.dispose()
