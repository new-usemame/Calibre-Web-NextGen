# SPDX-License-Identifier: GPL-3.0-or-later

from contextlib import nullcontext
import inspect
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from cps import db, editbooks

pytestmark = pytest.mark.unit
CURATED_DESCRIPTION = "Description entered in the library"


@pytest.fixture(scope="module")
def reload_client(babel_request_app):
    babel_request_app.add_url_rule(
        "/admin/book/<int:book_id>/reload_metadata",
        view_func=inspect.unwrap(editbooks.reload_metadata_from_disk),
        methods=["POST"],
    )
    return babel_request_app.test_client()


@pytest.mark.parametrize(("subject", "expected"), [
    pytest.param(None, CURATED_DESCRIPTION, id="absent"),
    pytest.param("   ", CURATED_DESCRIPTION, id="blank"),
    pytest.param("Description from the PDF", "Description from the PDF", id="present"),
])
def test_reload_description(subject, expected, tmp_path, monkeypatch, reload_client):
    pdf_path = tmp_path / "Book.pdf"
    pdf = PdfWriter()
    pdf.add_blank_page(width=200, height=200)
    if subject is not None:
        pdf.add_metadata({"/Subject": subject})
    pdf.write(pdf_path)

    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach_library(connection, _record):
        connection.execute("ATTACH DATABASE ? AS calibre", (str(tmp_path / "metadata.db"),))

    db.Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            book = db.Books("Book", "Book", "", None, None, "1.0", None, "", 0, [], [])
            session.add(book)
            session.flush()
            book_id = book.id
            session.add_all([
                db.Comments(CURATED_DESCRIPTION, book_id),
                db.Data(book_id, "PDF", pdf_path.stat().st_size, pdf_path.stem),
            ])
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
            assert session.get(db.Books, book_id).comments[0].text == expected
            assert response.get_json()["updated_fields"] == (
                ["comments"] if expected != CURATED_DESCRIPTION else []
            )
    finally:
        engine.dispose()
