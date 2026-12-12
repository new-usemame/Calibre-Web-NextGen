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
        download()
        assert evidence() == (False, "no_validator_but_book_may_predate_this_download")

    assert sync_harness.sync(offer.headers[token_header], acknowledge=False).status_code == 200

    if download_order == "after_ack":
        download()

    if download_order == "before_offer":
        assert evidence() == (False, "no_validator_but_book_may_predate_this_download")
    else:
        assert evidence() == (True, "no_validator_and_no_set_served")
