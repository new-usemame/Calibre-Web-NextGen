# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the local annotation eligibility gate in both sync and download orders."""
import logging
from datetime import datetime

import pytest

from cps import db
from cps.services import kobo_post_download_restore as ledger
from tests.unit.test_1925_kobo_sync_dedownload import _entitlements, sync_harness


@pytest.mark.parametrize("download_order", ["after_ack", "before_ack", "before_offer"])
def test_new_book_proof_uses_the_acknowledged_offer_time(sync_harness, download_order):
    session = sync_harness.session
    first = sync_harness.sync()
    created = datetime(2026, 9, 5, 8)
    book = db.Books(
        "Later Import", "Later Import", "Author", created, db.Books.DEFAULT_PUBDATE,
        "1.0", created, "later-import", 0, [], [],
    )
    session.add(book)
    session.flush()
    book.uuid = "00000000-0000-0000-0000-000000003035"
    session.add(db.Data(book.id, "EPUB", 1000, "later-import"))
    session.commit()

    token_header = sync_harness.token_header
    device_id = sync_harness.device.id

    def download():
        row = ledger.record_download(
            device_id=device_id, book_id=book.id, book_format="EPUB",
            log=logging.getLogger(__name__), completed=True,
        )
        assert row.completed_at is not None

    def evidence():
        return ledger.annotation_baseline_evidence(
            user_id=sync_harness.user.id, device_id=device_id, book_id=book.id, device_etag=None,
        )

    if download_order == "before_offer":
        download()

    offer = sync_harness.sync(first.headers[token_header], acknowledge=False)
    assert len(_entitlements(offer)) == 1
    assert _entitlements(offer)[0]["NewEntitlement"]["BookMetadata"]["Title"] == book.title

    if download_order == "before_ack":
        # The Kobo fetched the file in the sync that offered it: the fetch shows
        # the offer arrived, so the retained page's offer time counts already.
        download()
        assert evidence() == (True, "no_validator_and_no_set_served")

    assert sync_harness.sync(offer.headers[token_header], acknowledge=False).status_code == 200

    if download_order == "after_ack":
        download()

    if download_order == "before_offer":
        assert evidence() == (False, "no_validator_but_book_may_predate_this_download")
    else:
        assert evidence() == (True, "no_validator_and_no_set_served")


def _add_book(session, n):
    created = datetime(2026, 9, n, 8)
    book = db.Books(
        f"Book {n}", f"Book {n}", "Author", created, db.Books.DEFAULT_PUBDATE,
        "1.0", created, f"book-{n}", 0, [], [],
    )
    session.add(book)
    session.flush()
    book.uuid = f"00000000-0000-0000-0000-0000000030{n:02d}"
    session.add(db.Data(book.id, "EPUB", 1000, f"book-{n}"))
    session.commit()
    return book


def test_later_pages_of_a_first_sync_do_not_make_held_books_look_new(sync_harness, monkeypatch):
    """#3035: a Kobo's first sync can take several sessions, each with the cursor
    the last one advanced. None of its books may be flagged new; a book created
    after that sync has drained still is."""
    from cps import kobo, ub

    session = sync_harness.session
    monkeypatch.setattr(kobo, "SYNC_ITEM_LIMIT", 1)
    books = [_add_book(session, n) for n in (5, 6, 7)]
    device_id = sync_harness.device.id

    token = None
    delivered = 0
    for _page in range(8):
        # The next request acknowledges the page itself, as a real Kobo's does.
        response = sync_harness.sync(token, acknowledge=False)
        token = response.headers[sync_harness.token_header]
        found = len(_entitlements(response))
        delivered += found
        if not found:
            break
    assert delivered >= 3

    def stamps():
        return [
            row[0] for row in session.query(ub.KoboDeviceBookEntitlement.new_after_cursor_at)
            .filter_by(device_id=device_id).all()
        ]

    assert stamps() and all(stamp is None for stamp in stamps())

    later = _add_book(session, 9)
    response = sync_harness.sync(token, acknowledge=False)
    assert len(_entitlements(response)) == 1
    sync_harness.sync(response.headers[sync_harness.token_header], acknowledge=False)
    stamped = session.query(ub.KoboDeviceBookEntitlement.new_after_cursor_at).filter_by(
        device_id=device_id, book_id=later.id).scalar()
    assert stamped is not None


def test_an_unflagged_pending_offer_does_not_count_before_the_echo(sync_harness):
    """Only an offer flagged as new counts; a retained page that merely lists the
    book (first sync) leaves the guard in place."""
    session = sync_harness.session
    first = sync_harness.sync()
    book = sync_harness.book
    ledger.record_download(
        device_id=sync_harness.device.id, book_id=book.id, book_format="EPUB",
        log=logging.getLogger(__name__), completed=True,
    )
    assert sync_harness.sync(first.headers[sync_harness.token_header], acknowledge=False)
    assert ledger.annotation_baseline_evidence(
        user_id=sync_harness.user.id, device_id=sync_harness.device.id,
        book_id=book.id, device_etag=None,
    ) == (False, "no_validator_but_book_may_predate_this_download")
