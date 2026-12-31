# SPDX-License-Identifier: GPL-3.0-or-later

"""EPUB 3 says the series in a collection, and "Reload metadata from disk" reads it."""

from contextlib import nullcontext
import inspect
from types import SimpleNamespace
import zipfile

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from cps import db, editbooks

pytestmark = pytest.mark.unit

CONTAINER = ('<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
             '<rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
OPF = ('<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
       '<dc:title>Book</dc:title>%s</metadata><manifest/><spine/></package>')
# What Calibre writes into an EPUB 3 book.
CALIBRE = ('<meta property="belongs-to-collection" id="id-2">Dune</meta>'
           '<meta refines="#id-2" property="collection-type">series</meta>'
           '<meta refines="#id-2" property="group-position">2.5</meta>')
READING_LIST = ('<meta id="collection-1" property="belongs-to-collection">Best 100 Novels</meta>'
                '<meta property="collection-type" refines="#collection-1">set</meta>'
                '<meta property="group-position" refines="#collection-1">70</meta>')
OLD_STYLE = '<meta name="calibre:series" content="Dune"/><meta name="calibre:series_index" content="4"/>'


@pytest.fixture(scope="module")
def reload_client(babel_request_app):
    babel_request_app.add_url_rule(
        "/admin/book/<int:book_id>/reload_metadata",
        view_func=inspect.unwrap(editbooks.reload_metadata_from_disk),
        methods=["POST"],
    )
    return babel_request_app.test_client()


@pytest.mark.parametrize(("metadata", "series", "index"), [
    pytest.param(CALIBRE, ["Dune"], 2.5, id="series"),
    pytest.param(READING_LIST + CALIBRE, ["Dune"], 2.5, id="reading-list-before-series"),
    pytest.param(READING_LIST + OLD_STYLE, ["Dune"], 4.0, id="reading-list-and-calibre-series"),
    pytest.param(READING_LIST, ["Entered here"], 1.0, id="only-a-reading-list"),
    pytest.param(CALIBRE.replace("2.5", "2.1.3"), ["Dune"], 1.0, id="position-that-is-no-number"),
    pytest.param(CALIBRE.rpartition("<meta")[0], ["Dune"], 1.0, id="no-position"),
])
def test_reload_series_of_an_epub3(metadata, series, index, tmp_path, monkeypatch, reload_client):
    epub_path = tmp_path / "Book.epub"
    with zipfile.ZipFile(epub_path, "w") as archive:
        archive.writestr("META-INF/container.xml", CONTAINER)
        archive.writestr("content.opf", OPF % metadata)

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach_library(connection, _record):
        connection.execute("ATTACH DATABASE ? AS calibre", (str(tmp_path / "metadata.db"),))

    db.Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            book = db.Books("Book", "Book", "", None, None, "1.0", None, "", 0, [], [])
            book.series.append(db.Series("Entered here", "Entered here"))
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
            book = session.get(db.Books, book_id)
            assert [entry.name for entry in book.series] == series
            assert float(book.series_index) == index
    finally:
        engine.dispose()
