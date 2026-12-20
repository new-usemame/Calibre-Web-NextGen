"""Discover case with a dedicated real-app process and catalog."""

import pytest


pytestmark = pytest.mark.integration


def seed_discover_books(real_app):
    from cps import calibre_db, db, ub

    with real_app.app_context():
        calibre_db.ensure_session()
        calibre_db.session.execute(db.Authors.__table__.insert().values(
            id=101, name="Discover Fixture Author", sort="Discover Fixture Author"))
        for id_, title, number in (
            (101, "Series A: First", 1), (102, "Series A: Second", 2),
            (103, "Series A: Third", 3), (201, "Series B: Second", 2),
            (202, "Series B: Interlude", 2.5), (203, "Series B: Tenth", 10),
            (301, "Standalone one", 1), (302, "Standalone two", 1),
        ):
            calibre_db.session.execute(db.Books.__table__.insert().values(
                id=id_, title=title, sort=title, series_index=number, path=f"Fixture/{id_}",
            ))
            calibre_db.session.execute(db.books_authors_link.insert().values(book=id_, author=101))
        for id_, books in ((101, (101, 102, 103)), (102, (201, 202, 203))):
            calibre_db.session.execute(db.Series.__table__.insert().values(id=id_, name=f"Series {id_}"))
            calibre_db.session.execute(db.books_series_link.insert(), [
                {"book": book, "series": id_} for book in books
            ])
        calibre_db.session.commit()

        admin = ub.session.query(ub.User).filter_by(name="admin").one()
        shelf = ub.Shelf(name="Discover test source", user_id=admin.id)
        ub.session.add(shelf)
        ub.session.flush()
        for order, book in enumerate((101, 102, 103, 202, 203, 301, 302)):
            ub.session.add(ub.BookShelf(book_id=book, ub_shelf=shelf, order=order))
        ub.session.add(ub.ReadBook(user_id=admin.id, book_id=101, read_status=ub.ReadBook.STATUS_FINISHED))
        ub.session.add(ub.UserHiddenBook(user_id=admin.id, book_id=102))
        ub.session.commit()
        return shelf.id


def test_discover_picks_the_first_available_unread_volume(real_app):
    from cps import ub

    shelf_id = seed_discover_books(real_app)
    client = real_app.test_client()
    token = client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                       headers={"X-CSRFToken": token}).status_code == 200
    token = client.get("/api/v1/auth/csrf").get_json()["csrf_token"]
    response = client.put("/api/v1/account/discover-source", json={"source": f"shelf:{shelf_id}"},
                          headers={"X-CSRFToken": token})
    assert response.status_code == 200
    response = client.get("/api/v1/books?filter=discover&per_page=24")
    assert response.status_code == 200
    assert {item["id"] for item in response.get_json()["items"]} == {103, 202, 301, 302}
    response = client.get("/api/v1/books?filter=discover&select_all=1")
    assert response.status_code == 200
    assert set(response.get_json()["ids"]) == {103, 202, 301, 302}

    with real_app.app_context():
        admin = ub.session.query(ub.User).filter_by(name="admin").one()
        ub.session.add(ub.ReadBook(user_id=admin.id, book_id=202, read_status=ub.ReadBook.STATUS_FINISHED))
        ub.session.commit()
    response = client.get("/api/v1/books?filter=discover&per_page=24")
    assert response.status_code == 200
    assert {item["id"] for item in response.get_json()["items"]} == {103, 203, 301, 302}
