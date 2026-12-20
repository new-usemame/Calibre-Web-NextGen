# SPDX-License-Identifier: GPL-3.0-or-later
"""#3035: CWNG records when a book is new to one specific Kobo.

With the store proxy off CWNG may answer a Kobo's annotation GET from its own
rows only when those rows are the device's complete set. That is provable in
one case: the first download CWNG ever sees of the book on that Kobo (the
Kobo held nothing of it before). A download row also comes from a re-download
or from a book re-sent to a Kobo that already held it, and neither of those
may start a new empty set.
"""

import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cps import ub
from cps.services import kobo_post_download_restore as ledger

pytestmark = pytest.mark.unit

LOG = logging.getLogger("test_3035_empty_start")
USER_ID = 3
DEVICE_A = 1
DEVICE_B = 2
BOOK_ID = 654


@pytest.fixture
def session(monkeypatch):
    engine = create_engine("sqlite:///:memory:", future=True)
    ub.Base.metadata.create_all(engine)
    database = sessionmaker(bind=engine, future=True)()
    monkeypatch.setattr(ub, "session", database)
    monkeypatch.setattr(ub, "session_commit", lambda: database.commit() or True)
    monkeypatch.setattr(
        "cps.services.kobo_removal.arm_own_restore", lambda *_a, **_k: None,
    )
    for device_id in (DEVICE_A, DEVICE_B):
        database.add(ub.Device(
            id=device_id, user_id=USER_ID, kind="kobo", display_name=f"Kobo {device_id}",
            model="Kobo Clara BW", active=True, created_by="auto",
        ))
    database.commit()
    yield database
    database.close()
    engine.dispose()


def _row(session, device_id):
    return session.query(ub.KoboDeviceBookDownload).filter_by(
        device_id=device_id, book_id=BOOK_ID).one()


def _download(device_id, **kwargs):
    return ledger.record_download(
        device_id=device_id, book_id=BOOK_ID, book_format="kepub", log=LOG, **kwargs,
    )


def test_first_download_on_a_kobo_marks_its_annotation_set_as_starting_empty(
        session, caplog):
    assert not ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)
    with caplog.at_level(logging.INFO, logger=LOG.name):
        _download(DEVICE_A)

    assert _row(session, DEVICE_A).annotation_empty_start_at is not None
    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)
    assert any("annotation set starts empty" in r.getMessage() for r in caplog.records)


def test_the_start_only_counts_once_the_whole_file_was_delivered(session):
    """#3035: the row is created before the body is sent, so a transfer that
    stops there must not make CWNG treat the Kobo's set as empty."""
    _download(DEVICE_A, completed=False)

    row = _row(session, DEVICE_A)
    assert row.annotation_empty_start_at is not None
    assert row.completed_at is None
    assert not ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)

    _download(DEVICE_A)  # the retry that streams to the end

    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)
    assert _row(session, DEVICE_A).annotation_empty_start_at is not None


def test_an_interrupted_re_download_suspends_the_start_until_it_completes(session):
    _download(DEVICE_A)
    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)

    _download(DEVICE_A, completed=False)
    assert not ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)

    _download(DEVICE_A)
    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)


def test_a_re_download_does_not_move_or_clear_the_start(session):
    _download(DEVICE_A)
    started = _row(session, DEVICE_A).annotation_empty_start_at

    _download(DEVICE_A)
    _download(DEVICE_A, completed=False)

    assert _row(session, DEVICE_A).annotation_empty_start_at == started


def test_the_start_is_per_kobo(session):
    _download(DEVICE_A)

    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)
    assert not ledger.annotation_set_is_tracked(DEVICE_B, BOOK_ID)
    _download(DEVICE_B)
    assert ledger.annotation_set_is_tracked(DEVICE_B, BOOK_ID)


def test_a_row_created_by_a_re_send_never_counts_as_new(session):
    """arm_pending_restore runs for a book re-sent to a Kobo that held it."""
    ledger.arm_pending_restore(device_id=DEVICE_A, book_ids=[BOOK_ID], log=LOG)
    session.commit()
    assert _row(session, DEVICE_A).annotation_empty_start_at is None

    _download(DEVICE_A)

    assert _row(session, DEVICE_A).annotation_empty_start_at is None
    assert not ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)


def test_a_row_from_before_this_change_is_not_tracked(session):
    session.add(ub.KoboDeviceBookDownload(device_id=DEVICE_A, book_id=BOOK_ID))
    session.commit()

    _download(DEVICE_A)

    assert not ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)


def test_unknown_device_or_book_is_not_tracked(session):
    assert not ledger.annotation_set_is_tracked(None, BOOK_ID)
    assert not ledger.annotation_set_is_tracked(DEVICE_A, None)
    assert not ledger.annotation_set_is_tracked(DEVICE_A, 99999)


def _delivered(session, stamp, device_id=DEVICE_A):
    session.add(ub.KoboDeviceBookEntitlement(
        device_id=device_id, book_id=BOOK_ID, fingerprint="f" * 64,
        new_after_cursor_at=stamp,
    ))
    session.commit()


def _state(session, etag=None, device_id=None):
    session.add(ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id="b1d6d0f0",
        last_served_etag=etag, last_served_device_id=device_id,
    ))
    session.commit()


@pytest.mark.parametrize("served,device,validator,ok,reason", [
    (None, None, "", True, "no_validator_and_no_set_served"),
    ('W/"CWNG:g:2:aa"', DEVICE_A, "", False, "no_validator_after_a_set_was_served"),
    (None, None, 'W/"CWNG:g:2:aa"', False, "validator_but_no_set_served"),
    ('W/"CWNG:g:2:aa"', DEVICE_A, 'W/"CWNG:g:2:aa"', True, "validator_matches_last_served"),
    ('W/"CWNG:g:2:aa"', DEVICE_A, 'W/"CWNG:g:1:bb"', False, "validator_differs_from_last_served"),
    ('W/"CWNG:g:2:aa"', DEVICE_B, 'W/"CWNG:g:2:aa"', False, "last_set_served_to_another_kobo"),
    ('W/"CWNG:g:2:aa"', None, 'W/"CWNG:g:2:aa"', False, "last_set_served_to_another_kobo"),
])
def test_baseline_evidence(session, served, device, validator, ok, reason):
    _download(DEVICE_A)
    _delivered(session, _row(session, DEVICE_A).annotation_empty_start_at - timedelta(minutes=2))
    if served is not None or device is not None:
        _state(session, served, device)

    assert ledger.annotation_baseline_evidence(
        user_id=USER_ID, device_id=DEVICE_A, book_id=BOOK_ID, device_etag=validator,
    ) == (ok, reason)


def _identity(device_id=DEVICE_A):
    return ledger.annotation_download_identity(device_id, BOOK_ID)


def test_proof_needs_the_tracked_book_and_is_cleared_by_the_next_download(session):
    _download(DEVICE_A)
    assert ledger.annotation_set_is_tracked(DEVICE_A, BOOK_ID)
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)

    assert ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, _identity(), LOG)
    assert ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)

    _download(DEVICE_A, completed=False)  # the next download is staged

    row = _row(session, DEVICE_A)
    assert row.annotation_set_proven_at is None and row.annotation_set_proven_for is None
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def test_proof_without_a_completed_download_does_not_count(session):
    _download(DEVICE_A, completed=False)

    assert _identity() is None
    assert not ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, _identity(), LOG)
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def test_re_sending_the_book_clears_the_proof(session):
    _download(DEVICE_A)
    ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, _identity(), LOG)
    row = _row(session, DEVICE_A)
    row.restore_state = ledger.RESTORE_EMPTY  # the post-download GET was answered
    session.commit()
    assert _row(session, DEVICE_A).annotation_set_proven_at is not None

    ledger.arm_pending_restore(device_id=DEVICE_A, book_ids=[BOOK_ID], log=LOG)
    session.commit()

    row = _row(session, DEVICE_A)
    assert row.annotation_set_proven_at is None and row.annotation_set_proven_for is None
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def _finish_download(session, device_id=DEVICE_A):
    """What confirm_download does once the whole body has streamed."""
    row = _row(session, device_id)
    row.completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    session.commit()


def test_a_get_cannot_save_proof_for_a_download_that_started_after_it_checked(session):
    """#3035: the GET checked the evidence for download A; download B started
    before the proof was saved. A's proof must not be carried over to B."""
    _download(DEVICE_A)
    identity_a = _identity()  # read before the evidence was checked

    _download(DEVICE_A, completed=False)  # B starts while the answer is rendered
    assert not ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, identity_a, LOG)
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)  # B still open

    _finish_download(session)  # B's transfer finishes

    row = _row(session, DEVICE_A)
    assert row.annotation_set_proven_at is None
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def test_a_get_cannot_save_proof_for_a_download_that_started_and_finished(session):
    _download(DEVICE_A)
    identity_a = _identity()

    _download(DEVICE_A)  # B started and completed before the proof was saved

    assert _identity() != identity_a
    assert not ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, identity_a, LOG)
    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def test_proof_is_bound_to_the_download_it_was_earned_for(session):
    """Even if a path forgot to clear a stale proof, it names another download."""
    _download(DEVICE_A)
    assert ledger.mark_annotation_set_proven(DEVICE_A, BOOK_ID, _identity(), LOG)
    row = _row(session, DEVICE_A)
    row.annotation_set_proven_for = row.downloaded_at - timedelta(seconds=5)
    session.commit()

    assert not ledger.annotation_set_is_proven(DEVICE_A, BOOK_ID)


def _no_validator():
    return ledger.annotation_baseline_evidence(
        user_id=USER_ID, device_id=DEVICE_A, book_id=BOOK_ID, device_etag="",
    )


def test_no_validator_proves_a_book_only_if_it_was_delivered_as_new_before_the_download(session):
    """#3035: no validator and nothing served says nothing about a book the Kobo
    may already hold; the delivery record has to show it did not."""
    _download(DEVICE_A)
    marker = _row(session, DEVICE_A).annotation_empty_start_at

    assert _no_validator() == (False, "no_validator_but_book_may_predate_this_download")

    _delivered(session, None)  # a row from before this change, or a seeded one
    assert _no_validator() == (False, "no_validator_but_book_may_predate_this_download")

    session.query(ub.KoboDeviceBookEntitlement).update({"new_after_cursor_at": marker + timedelta(seconds=1)})
    session.commit()  # a Full Sync or re-send rewrote the row after the first download
    assert _no_validator() == (False, "no_validator_but_book_may_predate_this_download")

    session.query(ub.KoboDeviceBookEntitlement).update({"new_after_cursor_at": marker - timedelta(seconds=1)})
    session.commit()
    assert _no_validator() == (True, "no_validator_and_no_set_served")


def test_the_delivery_record_is_per_kobo(session):
    _download(DEVICE_A)
    _delivered(session, _row(session, DEVICE_A).annotation_empty_start_at - timedelta(minutes=1),
               device_id=DEVICE_B)

    assert _no_validator() == (False, "no_validator_but_book_may_predate_this_download")


def test_the_stamp_is_written_when_the_row_is_inserted_and_never_by_a_later_delivery(session):
    from cps import kobo_sync_status as status

    offered_at = datetime(2026, 12, 3, 11)
    status.stage_device_entitlement_fingerprints(
        DEVICE_A, {BOOK_ID: "a" * 64, BOOK_ID + 1: "b" * 64},
        new_after_cursor_book_ids={BOOK_ID}, pending_page_created_at=offered_at,
    )
    session.commit()

    def stamp(book_id):
        return session.query(ub.KoboDeviceBookEntitlement.new_after_cursor_at).filter_by(
            device_id=DEVICE_A, book_id=book_id).scalar()

    first = stamp(BOOK_ID)
    assert first == offered_at and stamp(BOOK_ID + 1) is None

    status.stage_device_entitlement_fingerprints(
        DEVICE_A, {BOOK_ID: "c" * 64, BOOK_ID + 1: "d" * 64},
        new_after_cursor_book_ids={BOOK_ID, BOOK_ID + 1},
        pending_page_created_at=offered_at + timedelta(minutes=1),
    )
    session.commit()
    assert stamp(BOOK_ID) == first  # not moved
    assert stamp(BOOK_ID + 1) is None  # a book already in the ledger never becomes new
