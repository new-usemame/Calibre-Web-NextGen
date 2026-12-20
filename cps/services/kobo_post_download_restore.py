# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Make a Kobo re-download harmless: remember it, then restore from CWNG rows.

Nickel treats every (re-)download as "forget what I had for this book": it
empties the book's local annotations and asks ``/annotations`` for the
replacement set, and it re-reports the reading position from the start.
The entitlement ledger (#1925) stops *spurious* re-sends; this module covers
the re-sends that are legitimate (a re-converted file) or unavoidable, so the
reader never loses her highlights again.

Two halves:

* :func:`record_download` runs on the Kobo file-download route and upserts one
  ``pending`` row per (device, book).
* :func:`consume_pending_download` is asked by the owned annotation GET; when
  a pending row exists for the requesting device it is consumed and the
  caller serves CWNG's own rows instead of proxying.
"""

from __future__ import annotations

import json

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from werkzeug.wsgi import ClosingIterator

from cps import ub

# ``armed``: the sync response told this device the book Changed (Nickel will
# de-download it); the file download has not been seen yet. ``pending``: the
# device downloaded the file. Both mean "the device's local set is empty or
# about to be", so an annotation GET is answered from CWNG rows. An armed row
# stays armed after a GET (the download, and its own GET, are still to come);
# a pending row is settled by the first GET.
RESTORE_ARMED = "armed"
RESTORE_PENDING = "pending"
RESTORE_SERVED = "served"
RESTORE_EMPTY = "empty"
RESTORE_OPEN_STATES = (RESTORE_ARMED, RESTORE_PENDING)

# Nickel's book file GET carries the auth token in its URL but no x-kobo-*
# headers, so on an account with two or more Kobos the download route cannot
# tell which one is fetching (#2724). The URL itself comes from that Kobo's own
# library/sync, which does carry the header, so sync names the device in it.
DOWNLOAD_DEVICE_PARAM = "device"


def download_url_device_tag(device_id):
    """The public id a download URL handed to Kobo ``device_id`` carries."""
    if device_id is None:
        return None
    device = ub.session.query(ub.Device).filter_by(id=int(device_id)).one_or_none()
    if device is None or device.kind != "kobo":
        return None
    return device.public_id


def tagged_download_device(user_id, public_id):
    """The account's active Kobo a download URL names, or None.

    Only the account's own active Kobos count: a URL edited to name any other
    device attributes nothing, and the download falls back to the heuristic.
    """
    if user_id is None or not public_id:
        return None
    device = ub.session.query(ub.Device).filter_by(
        public_id=str(public_id), user_id=int(user_id), kind="kobo", active=True,
    ).one_or_none()
    return device.id if device is not None else None



def _now():
    return datetime.now(timezone.utc)


def resolve_download_device(*, user_id, book_id, log):
    """Best-effort device for a headerless Kobo file download.

    OBSERVED on the household instance: Nickel fetches the file with the auth
    token in the URL and none of the ``x-kobo-*`` headers the store API
    carries, so the request resolves to no device. Prefer a device of this
    user whose row for the book is already armed (the sync that announced
    the change identified it); otherwise the user's most recently seen active
    Kobo, which is the one that just synced.
    """
    device_id, _unambiguous = _resolve_download_attribution(
        user_id=user_id, book_id=book_id, log=log,
    )
    return device_id


def _resolve_download_attribution(*, user_id, book_id, log):
    """Keep the restore heuristic, and separately establish file-proof authority."""
    if user_id is None:
        return None, False
    try:
        user_devices = ub.session.query(ub.Device).filter(
            ub.Device.user_id == int(user_id),
            ub.Device.kind == "kobo",
        ).order_by(ub.Device.last_seen_at.desc(), ub.Device.id.desc()).all()
        active_devices = [device for device in user_devices if device.active]
        if not active_devices:
            return None, False
        now = _now()

        def recent(value, age, *, inclusive=True):
            if value is None:
                return False
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value >= now - age if inclusive else value > now - age

        candidates = {
            device.id for device in user_devices
            if recent(device.last_seen_at, timedelta(days=30))
        }
        active_ids = {device.id for device in active_devices}
        device_id = active_devices[0].id
        fresh_arms = set()
        if book_id is not None:
            armed_rows = (
                ub.session.query(ub.KoboDeviceBookDownload)
                .filter(
                    ub.KoboDeviceBookDownload.book_id == int(book_id),
                    ub.KoboDeviceBookDownload.restore_state == RESTORE_ARMED,
                    ub.KoboDeviceBookDownload.device_id.in_(
                        [device.id for device in user_devices],
                    ),
                )
                .order_by(ub.KoboDeviceBookDownload.downloaded_at.desc())
                .all()
            )
            restore_arms = [row for row in armed_rows if row.device_id in active_ids]
            if restore_arms:
                # Restore still follows the newest active arm, even if stale.
                device_id = restore_arms[0].device_id
            fresh_arms = {
                row.device_id for row in armed_rows
                if row.device_id in candidates
                and recent(row.downloaded_at, timedelta(minutes=15), inclusive=False)
            }
        # Inactive but recently synced Kobos remain possible senders. Neither
        # an old arm nor a different sole candidate proves the restore guess.
        unambiguous = candidates == {device_id} or fresh_arms == {device_id}
        return device_id, unambiguous
    except SQLAlchemyError:
        ub.session.rollback()
        log.warning(
            "Could not resolve the downloading Kobo for user_id=%s book_id=%s",
            user_id, book_id, exc_info=True,
        )
        return None, False


def arm_pending_restore(*, device_id, book_ids, log):
    """Stage ``armed`` rows for books a sync just re-sent to a device that
    already held them. No commit: the sync's checked commit owns it, so the
    arming lands exactly with the page that told the device to re-download.
    """
    if device_id is None or not book_ids:
        return 0
    armed = 0
    try:
        existing = {
            row.book_id: row
            for row in ub.session.query(ub.KoboDeviceBookDownload).filter(
                ub.KoboDeviceBookDownload.device_id == int(device_id),
                ub.KoboDeviceBookDownload.book_id.in_(list(book_ids)),
            ).all()
        }
        for book_id in book_ids:
            row = existing.get(book_id)
            if row is None:
                row = ub.KoboDeviceBookDownload(
                    device_id=int(device_id), book_id=int(book_id),
                )
                ub.session.add(row)
            elif row.restore_state == RESTORE_PENDING:
                # A download already happened; keep the stronger state.
                continue
            row.downloaded_at = _now()
            row.restore_state = RESTORE_ARMED
            # A restore announcement is not a file download. Invalidating
            # proof also survives an armed annotation GET returning empty.
            row.completed_at = None
            row.kepub_file_identity = None
            row.restored_at = None
            row.restored_count = None
            row.annotation_set_proven_at = None
            row.annotation_set_proven_for = None
            armed += 1
        ub.session.flush()
    except SQLAlchemyError:
        log.warning(
            "Could not arm Kobo post-download restore device_id=%s books=%s",
            device_id, sorted(book_ids), exc_info=True,
        )
        raise
    return armed


def annotation_set_is_tracked(device_id, book_id):
    """True when CWNG saw this Kobo's first download of the book (#3035)
    and the whole file has since been delivered.

    The row is created before the file is sent, so the start marker alone is
    set while a transfer may still stop part-way. ``completed_at`` is written
    only after the full body streamed, and a later download attempt clears it
    until that attempt completes too, so both must hold. A book that was
    already on the Kobo, or whose first download CWNG did not record, is
    ``False``: CWNG cannot prove its rows cover the device.
    """
    if device_id is None or book_id is None:
        return False
    try:
        row = (
            ub.session.query(
                ub.KoboDeviceBookDownload.annotation_empty_start_at,
                ub.KoboDeviceBookDownload.completed_at,
            )
            .filter(
                ub.KoboDeviceBookDownload.device_id == int(device_id),
                ub.KoboDeviceBookDownload.book_id == int(book_id),
            )
            .one_or_none()
        )
    except SQLAlchemyError:
        ub.session.rollback()
        return False
    return row is not None and row[0] is not None and row[1] is not None


# How long a staged, unconfirmed download can still be a transfer in progress.
# After this a download that never confirmed (the file was handed to a front-end
# server, a guessed attribution, an aborted transfer) is treated as it always was.
DOWNLOAD_IN_FLIGHT_SECONDS = 15 * 60


def download_in_flight(device_id, book_id):
    """True while this Kobo's latest download of the book is staged but its file
    has not been confirmed delivered, and is recent enough to still be arriving.

    A replacement set sent now could be replaced again, or lost, when the file
    finishes: Nickel replaces its set for the book at every download (#3035). An
    ``armed`` row is a restore announcement, not a transfer. Only a download
    with a recorded library KEPUB can ever be confirmed, so nothing else (a
    plain EPUB, a Google Drive file) is waited for.
    """
    if device_id is None or book_id is None:
        return False
    try:
        row = (
            ub.session.query(
                ub.KoboDeviceBookDownload.downloaded_at,
                ub.KoboDeviceBookDownload.completed_at,
                ub.KoboDeviceBookDownload.restore_state,
                ub.KoboDeviceBookDownload.kepub_file_identity,
            )
            .filter(
                ub.KoboDeviceBookDownload.device_id == int(device_id),
                ub.KoboDeviceBookDownload.book_id == int(book_id),
            )
            .one_or_none()
        )
    except SQLAlchemyError:
        ub.session.rollback()
        return False
    if (row is None or row[0] is None or row[1] is not None
            or row[2] == RESTORE_ARMED or not row[3]):
        return False
    age = _naive_utc(_now()) - _naive_utc(row[0])
    return timedelta(0) <= age <= timedelta(seconds=DOWNLOAD_IN_FLIGHT_SECONDS)


def annotation_download_identity(device_id, book_id):
    """The ``downloaded_at`` of the completed first-recorded download, or None.

    It names one download: every staged download stamps a new value, so proof
    earned for this one cannot be mistaken for another's (#3035).
    """
    if device_id is None or book_id is None:
        return None
    try:
        row = (
            ub.session.query(
                ub.KoboDeviceBookDownload.annotation_empty_start_at,
                ub.KoboDeviceBookDownload.completed_at,
                ub.KoboDeviceBookDownload.downloaded_at,
            )
            .filter(
                ub.KoboDeviceBookDownload.device_id == int(device_id),
                ub.KoboDeviceBookDownload.book_id == int(book_id),
            )
            .one_or_none()
        )
    except SQLAlchemyError:
        ub.session.rollback()
        return None
    if row is None or row[0] is None or row[1] is None:
        return None
    return row[2]


def annotation_set_is_proven(device_id, book_id):
    """True when the book is tracked and the GET after *this* download found
    evidence that CWNG's rows are this Kobo's set (#3035)."""
    if device_id is None or book_id is None:
        return False
    try:
        row = (
            ub.session.query(
                ub.KoboDeviceBookDownload.annotation_empty_start_at,
                ub.KoboDeviceBookDownload.completed_at,
                ub.KoboDeviceBookDownload.downloaded_at,
                ub.KoboDeviceBookDownload.annotation_set_proven_at,
                ub.KoboDeviceBookDownload.annotation_set_proven_for,
            )
            .filter(
                ub.KoboDeviceBookDownload.device_id == int(device_id),
                ub.KoboDeviceBookDownload.book_id == int(book_id),
            )
            .one_or_none()
        )
    except SQLAlchemyError:
        ub.session.rollback()
        return False
    return (
        row is not None
        and row[0] is not None and row[1] is not None
        and row[3] is not None and row[4] is not None
        and row[4] == row[2]
    )


def _naive_utc(value):
    if value is not None and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _book_was_new_to_this_kobo(device_id, book_id):
    """True when CWNG's own delivery record shows this Kobo could not have held
    the book before its first recorded download (#3035).

    Without a validator the Kobo says nothing about its set, so the record of
    how the book reached it has to. CWNG flags an offer of a book created after
    the Kobo's sync cursor, outside a first sync still being drained: that Kobo
    cannot have been offered it before. The offer time is kept on the ledger row
    once the device echoes the response token (``new_after_cursor_at``). Before
    the echo, the same flag and time are on the device's retained pending page.
    The Kobo may fetch the file in the very sync that offered it, and the fetch
    shows the offer arrived. Either way the offer must precede the first
    recorded download. Nothing flagged, or an offer after the download, keeps
    today's behaviour.
    """
    device_id, book_id = int(device_id), int(book_id)
    try:
        marker = ub.session.query(
            ub.KoboDeviceBookDownload.annotation_empty_start_at,
        ).filter(
            ub.KoboDeviceBookDownload.device_id == device_id,
            ub.KoboDeviceBookDownload.book_id == book_id,
        ).scalar()
        offered_at = ub.session.query(
            ub.KoboDeviceBookEntitlement.new_after_cursor_at,
        ).filter(
            ub.KoboDeviceBookEntitlement.device_id == device_id,
            ub.KoboDeviceBookEntitlement.book_id == book_id,
        ).scalar()
        if offered_at is None:
            page = ub.session.get(ub.KoboDevicePendingSyncPage, device_id)
            if page is not None:
                flagged = json.loads(page.confirmation_json or "{}").get(
                    "live_entitlements", {},
                ).get(str(book_id), {})
                if flagged.get("new_after_cursor") is True:
                    offered_at = page.created_at
    except (SQLAlchemyError, TypeError, ValueError, AttributeError):
        ub.session.rollback()
        return False
    if marker is None or offered_at is None:
        return False
    return _naive_utc(offered_at) <= _naive_utc(marker)


def annotation_baseline_evidence(*, user_id, device_id, book_id, device_etag):
    """Whether CWNG knows this Kobo's set for the book, as ``(ok, reason)``.

    A GET replaces the Kobo's set, and a download is when Nickel empties and
    refills it, so CWNG may answer from its own rows only when it can show it
    is not dropping highlights it never held. The device's If-None-Match is
    the evidence (measured on a Clara BW: a book's first download presents
    none, a re-download presents the ETag CWNG last served):

    * no validator, CWNG has never served a set for the book, and its delivery
      record shows the Kobo could not have held the book before this download
      (``_book_was_new_to_this_kobo``): the Kobo holds no set for it;
    * the validator is exactly the ETag CWNG last served to this Kobo: the
      Kobo's set is the one CWNG knows, and every change since reached CWNG as
      an upload or deletion, which it stores.

    Anything else (a validator CWNG did not serve, one served to another Kobo,
    none after a set was served) is a set CWNG cannot vouch for.
    """
    try:
        state = (
            ub.session.query(
                ub.KoboAnnotationBookState.last_served_etag,
                ub.KoboAnnotationBookState.last_served_device_id,
            )
            .filter(
                ub.KoboAnnotationBookState.user_id == int(user_id),
                ub.KoboAnnotationBookState.book_id == int(book_id),
            )
            .one_or_none()
        )
    except SQLAlchemyError:
        ub.session.rollback()
        return False, "lookup_failed"
    served_etag = state[0] if state else None
    served_device = state[1] if state else None
    device_etag = (device_etag or "").strip()
    if not device_etag:
        if served_etag:
            return False, "no_validator_after_a_set_was_served"
        if not _book_was_new_to_this_kobo(device_id, book_id):
            return False, "no_validator_but_book_may_predate_this_download"
        return True, "no_validator_and_no_set_served"
    if not served_etag:
        return False, "validator_but_no_set_served"
    if served_device is None or int(served_device) != int(device_id):
        return False, "last_set_served_to_another_kobo"
    if device_etag != served_etag:
        return False, "validator_differs_from_last_served"
    return True, "validator_matches_last_served"


def mark_annotation_set_proven(device_id, book_id, download_identity, log, *, commit=True):
    """Save the proof for the download the GET checked, and only that one.

    ``download_identity`` is the ``downloaded_at`` read before the evidence was
    checked. The update names it, so a later download that started while the
    answer was being rendered (or that already completed) leaves the row alone
    and the earlier GET's proof is not carried over to it (#3035). A caller
    saving the response validator in the same transaction owns the commit.
    """
    if download_identity is None:
        return False
    table = ub.KoboDeviceBookDownload.__table__
    try:
        result = ub.session.execute(update(table).where(
            table.c.device_id == int(device_id),
            table.c.book_id == int(book_id),
            table.c.downloaded_at == download_identity,
            table.c.completed_at.isnot(None),
            table.c.annotation_empty_start_at.isnot(None),
        ).values(
            annotation_set_proven_at=_now(),
            annotation_set_proven_for=download_identity,
        ))
        if commit:
            ub.session.commit()
    except SQLAlchemyError:
        ub.session.rollback()
        log.warning(
            "Could not record annotation evidence device_id=%s book_id=%s",
            device_id, book_id, exc_info=True,
        )
        return False
    if result.rowcount != 1:
        log.info(
            "Kobo annotation evidence not saved: a newer download of book %s "
            "to device_id=%s had started, so this GET's proof is not carried "
            "over to it", book_id, device_id,
        )
        return False
    return True


def record_download(*, device_id, book_id, book_format, log, user_id=None,
                    completed=True, kepub_path=None):
    """Upsert the restore row after a download, or stage it before a response.

    The route stages annotation restoration at its historical point, then
    confirms file proof only after a full GET body has streamed to the end.
    The route supplies the selected KEPUB path. Direct callers can omit it
    and record a completed download by default.
    """
    if book_id is None:
        return None
    unambiguous = device_id is not None
    if device_id is None:
        device_id, unambiguous = _resolve_download_attribution(
            user_id=user_id, book_id=book_id, log=log,
        )
        if device_id is None:
            log.info(
                "Kobo download of book %s: no device resolved for user_id=%s; "
                "post-download restore not armed", book_id, user_id,
            )
            return None
        log.info(
            "Kobo download of book %s carried no device headers; attributed "
            "to device_id=%s", book_id, device_id,
        )
    try:
        row = (
            ub.session.query(ub.KoboDeviceBookDownload)
            .filter(
                ub.KoboDeviceBookDownload.device_id == device_id,
                ub.KoboDeviceBookDownload.book_id == book_id,
            )
            .one_or_none()
        )
        if row is None:
            row = ub.KoboDeviceBookDownload(device_id=device_id, book_id=book_id)
            if unambiguous:
                # First download CWNG has ever recorded for this exact Kobo and
                # book: the Kobo held nothing of it before (#3035). A guessed
                # attribution proves nothing about which Kobo got the file.
                row.annotation_empty_start_at = _now()
                log.info(
                    "Kobo first download of book %s to device_id=%s: its "
                    "annotation set starts empty", book_id, device_id,
                )
            ub.session.add(row)
        # A guess says nothing about the file the guessed Kobo holds: the
        # fetcher may be another Kobo using a link from before downloads named
        # their Kobo (#2724). It may arm the restore, but proof this Kobo
        # already earned stays (the gate still checks it against the file).
        # A guess in another format may mean this Kobo now holds that format,
        # so it falls through to the clear below.
        keeps_proof = (not unambiguous and row.completed_at is not None
                       and bool(row.kepub_file_identity)
                       and (book_format or "").lower() == (row.book_format or "").lower())
        if keeps_proof:
            log.info(
                "Kobo download of book %s: the guess cannot prove device_id=%s's "
                "copy, so its proof from %s is kept", book_id, device_id,
                row.completed_at,
            )
        else:
            row.book_format = (book_format or "")[:16] or None
        row.downloaded_at = _now()
        if not keeps_proof:
            # Nickel replaces its set for the book at every download, so the
            # evidence for the previous one says nothing about this one (#3035).
            row.annotation_set_proven_at = None
            row.annotation_set_proven_for = None
            row.completed_at = row.downloaded_at if completed and unambiguous else None
            # An ambiguous restore attribution must never become exact-place proof,
            # even when the guessed device successfully receives the whole file.
            row.kepub_file_identity = None if unambiguous else ""
        if unambiguous and (book_format or "").lower() == "kepub":
            # Best-effort file proof is independent of annotation restoration.
            # Failure to prove it must not prevent the pending row being saved.
            try:
                from .kobo_place_gate import _readable_kepub_identity
                if kepub_path is None and completed:
                    from cps import calibre_db
                    from .kobo_place_gate import _book_paths
                    book = calibre_db.get_book(int(book_id))
                    if book is not None:
                        _epub, kepub_path = _book_paths(book)
                row.kepub_file_identity = _readable_kepub_identity(kepub_path)
            except Exception:
                log.debug("Could not prove Kobo download file for book %s", book_id,
                          exc_info=True)
        if not completed and row.kepub_file_identity is None:
            # Distinguish a modern, uncompleted attempt from a pre-column
            # pending row that was recorded by a completed legacy download.
            row.kepub_file_identity = ""
        row.restore_state = RESTORE_PENDING
        row.restored_at = None
        row.restored_count = None
        from .kobo_removal import arm_own_restore
        arm_own_restore(device_id, book_id)
        ub.session.commit()
        if row.kepub_file_identity:
            from .kobo_resume import warm_alignment
            warm_alignment(book_id)
        return row
    except SQLAlchemyError:
        ub.session.rollback()
        log.warning(
            "Could not record Kobo download device_id=%s book_id=%s",
            device_id, book_id, exc_info=True,
        )
        return None


def confirm_download(*, download_id, downloaded_at, file_identity, kepub_path,
                     session, log, book_id=None):
    """Confirm this attempt's file proof without changing annotation restore.

    A failed or incomplete stream never reaches this seam. A replacement file, another
    download, or a restore announcement racing the response cannot inherit
    the earlier attempt's identity. No content/hash work runs on the request.
    """
    if not file_identity:
        log.debug("Kobo download of book %s (attempt %s): completion not recorded: "
                  "no readable library KEPUB was identified when the download began",
                  book_id, download_id)
        return False
    from .kobo_place_gate import _readable_kepub_identity
    if file_identity != _readable_kepub_identity(kepub_path):
        log.debug("Kobo download of book %s (attempt %s): completion not recorded: "
                  "the library KEPUB changed during the download", book_id, download_id)
        return False
    table = ub.KoboDeviceBookDownload.__table__
    try:
        result = session.execute(update(table).where(
            table.c.id == download_id,
            table.c.downloaded_at == downloaded_at,
            table.c.kepub_file_identity == file_identity,
            table.c.completed_at.is_(None),
            table.c.restore_state != RESTORE_ARMED,
        ).values(completed_at=_now()))
        session.commit()
        confirmed = result.rowcount == 1
    except SQLAlchemyError:
        session.rollback()
        log.warning("Could not confirm Kobo file download proof for attempt %s",
                    download_id, exc_info=True)
        return False
    if confirmed:
        log.debug("Kobo download of book %s (attempt %s): completion recorded",
                  book_id, download_id)
        _re_send_shared_place(download_id, session=session, log=log)
    else:
        log.debug("Kobo download of book %s (attempt %s): completion not recorded: "
                  "the download was superseded (a newer download of the book, or the "
                  "book was sent to this Kobo again)", book_id, download_id)
    return confirmed


def _prepare_shared_place(download_id, *, session, log):
    """Align the account's shared place to the current library KEPUB."""
    table = ub.KoboDeviceBookDownload.__table__
    row = None
    try:
        row = session.execute(
            select(table.c.device_id, table.c.book_id).where(table.c.id == download_id)
        ).first()
        if row is not None:
            # A KOReader place shared before this KEPUB existed has no span for it.
            from .kobo_place_gate import convert_waiting_koreader_place
            convert_waiting_koreader_place(row.device_id, row.book_id, session=session)
            session.commit()
    except Exception:
        session.rollback()
        log.warning("Could not convert the waiting KOReader place for download %s",
                    download_id, exc_info=True)
    return row


def _re_send_shared_place(download_id, *, session, log):
    """Arm the one-time re-send of the shared place for a proven download.

    Separate from the proof's own commit: failing here must never undo the
    proof, so it rolls back only its own work (#2688).
    """
    # A newer report or file may have arrived during the transfer.
    row = _prepare_shared_place(download_id, session=session, log=log)
    try:
        if row is not None:
            from .kobo_place_gate import arm_download_place_nudge
            arm_download_place_nudge(row.device_id, row.book_id, session=session)
        session.commit()
    except Exception:
        session.rollback()
        log.warning("Could not arm the shared place re-send for download %s",
                    download_id, exc_info=True)


def completed_download_body(body, *, application, bind, download_id,
                            downloaded_at, file_identity, kepub_path, headers, log,
                            book_id=None):
    """Confirm only natural exhaustion matching the declared byte count.

    No context or session is held while yielding bytes. The independent
    session opened at exhaustion cannot commit another request's work.
    ClosingIterator closes the underlying file even if streaming never starts.
    """
    content_length = headers.get("Content-Length", type=int)
    if (content_length is None or content_length <= 0
            or "X-Sendfile" in headers or "X-Accel-Redirect" in headers):
        # Delegated transfers and lengthless streams cannot prove a full file.
        log.debug("Kobo download of book %s (attempt %s): completion not recorded: %s",
                  book_id, download_id,
                  "the file was handed to the front-end server (X-Sendfile)"
                  if ("X-Sendfile" in headers or "X-Accel-Redirect" in headers)
                  else "the response declared no length")
        return body

    def stream():
        if file_identity:
            # Nickel can request state as soon as it has the bytes. Prepare the
            # account's span before streaming. Only the completed body below
            # can prove that this particular Kobo holds the file.
            try:
                with application.app_context(), sessionmaker(bind=bind)() as owned:
                    _prepare_shared_place(download_id, session=owned, log=log)
            except Exception:
                log.warning("Could not prepare Kobo place for download %s",
                            download_id, exc_info=True)

        yielded = 0
        try:
            for chunk in body:
                yielded += len(chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
                yield chunk
        except BaseException as stopped:
            # A dropped connection closes this generator (GeneratorExit); a
            # failing file raises. Either way the Kobo did not get the file.
            log.debug("Kobo download of book %s (attempt %s): completion not recorded: "
                      "the transfer stopped after %s of %s bytes (%s)",
                      book_id, download_id, yielded, content_length,
                      type(stopped).__name__)
            raise
        if yielded != content_length:
            log.debug("Kobo download of book %s (attempt %s): completion not recorded: "
                      "the response ended after %s of %s bytes",
                      book_id, download_id, yielded, content_length)
            return
        try:
            with application.app_context(), sessionmaker(bind=bind)() as owned:
                confirm_download(download_id=download_id, downloaded_at=downloaded_at,
                                 file_identity=file_identity, kepub_path=kepub_path,
                                 session=owned, log=log, book_id=book_id)
        except Exception:
            # Proof is best effort; a persistence failure must not fail a body
            # already delivered. The owned session is rolled back and closed.
            log.warning("Kobo download completion failed for attempt %s",
                        download_id, exc_info=True)

    return ClosingIterator(stream(), getattr(body, "close", None))


def pending_download(*, device_id, book_id):
    """Return the open (armed or pending) row for this device/book, or ``None``."""
    if device_id is None or book_id is None:
        return None
    return (
        ub.session.query(ub.KoboDeviceBookDownload)
        .filter(
            ub.KoboDeviceBookDownload.device_id == device_id,
            ub.KoboDeviceBookDownload.book_id == book_id,
            ub.KoboDeviceBookDownload.restore_state.in_(RESTORE_OPEN_STATES),
        )
        .one_or_none()
    )


def settle_pending_download(row, *, state, count=None):
    """Mark the row consumed. The caller owns the commit.

    An ``armed`` row is not consumed: the device has not downloaded yet, so
    the GET that follows the download must be served too. Only ``restored_*``
    are refreshed so the ledger shows the answer that was given.
    """
    row.restored_at = _now()
    row.restored_count = count
    if row.restore_state == RESTORE_ARMED and state == RESTORE_SERVED:
        return
    row.restore_state = state
