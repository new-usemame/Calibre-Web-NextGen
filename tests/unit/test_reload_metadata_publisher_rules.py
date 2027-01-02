# SPDX-License-Identifier: GPL-3.0-or-later
"""The clean-up rules apply to a publisher read from the file again (#2438)."""
from contextlib import nullcontext
import inspect
from types import SimpleNamespace
import zipfile

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from cps import db, editbooks, ub
from cps.services import value_map
from tests.unit.value_map_world import app_db  # noqa: F401

pytestmark = pytest.mark.unit

CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
OPF = ('<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
       '<dc:title>Book</dc:title>%s</metadata><manifest/><spine/></package>')


@pytest.fixture(scope="module")
def reload_client(babel_request_app):
    babel_request_app.add_url_rule(
        "/admin/book/<int:book_id>/reload_metadata",
        view_func=inspect.unwrap(editbooks.reload_metadata_from_disk),
        methods=["POST"],
    )
    return babel_request_app.test_client()


@pytest.mark.parametrize("in_file, expected", [
    ("Penguin Books Ltd", "Penguin"), ("Dutton", "Dutton"), ("Smashwords", "Entered here"), ("", "Entered here")])
def test_reload_publisher(in_file, expected, tmp_path, monkeypatch, reload_client, app_db):  # noqa: F811
    for incoming, targets in (("Penguin Books Ltd", ["Penguin"]), ("Smashwords", [])):
        app_db.add(ub.MetadataValueRule(field="publishers", incoming=incoming,
                                        incoming_key=value_map.fold(incoming), targets=targets))
    app_db.commit()
    monkeypatch.setattr(ub, "session", app_db)
    monkeypatch.setattr(value_map, "_settings", dict)
    epub_path = tmp_path / "Book.epub"
    with zipfile.ZipFile(epub_path, "w") as archive:
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("content.opf", OPF % f"<dc:publisher>{in_file}</dc:publisher>")

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach_library(connection, _record):
        connection.execute("ATTACH DATABASE ? AS calibre", (str(tmp_path / "metadata.db"),))

    db.Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            book = db.Books("Book", "Book", "", None, None, "1.0", None, "", 0, [], [])
            book.publishers.append(db.Publishers("Entered here", "Entered here"))
            session.add(book)
            session.flush()
            book_id = book.id
            session.add(db.Data(book_id, "EPUB", epub_path.stat().st_size, epub_path.stem))
            session.commit()

            monkeypatch.setattr(editbooks, "calibre_db", SimpleNamespace(
                session=session, get_book=lambda book_id: session.get(db.Books, book_id),
            ))
            monkeypatch.setattr(editbooks.config, "get_book_path", lambda: str(tmp_path))
            monkeypatch.setattr(editbooks.config, "config_rarfile_location", None, raising=False)
            monkeypatch.setattr(editbooks, "metadata_db_write_lock", nullcontext)

            response = reload_client.post(f"/admin/book/{book_id}/reload_metadata")
            assert response.status_code == 200, response.get_json()
            session.expire_all()
            assert [p.name for p in session.get(db.Books, book_id).publishers] == [expected]
    finally:
        engine.dispose()
