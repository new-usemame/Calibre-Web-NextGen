# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Share my place gates for the Kobo protocol (spec sections 11–14b, 3a/3b).

A Kobo is *resolved* when ``requires_kobo_auth`` tied the request to a
registered device. While ``share_place.gates_enforced`` is on for the
account, a resolved Kobo is either *checked* (it reads and writes the shared
KoboReadingState graph, arbitrated latest-wins through ``place_arbiter``) or
*unchecked* (it reads and writes only its own DeviceReadingPosition row).
Everything else takes today's path.

The shared bookmark's order is (client clock, server receipt) where the
receipt is ``KoboBookmark.server_modified_at``. The stored device clock is
never treated as a receipt.
"""

import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import and_, case, or_, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .. import logger, ub
from .place_arbiter import Report, report_wins
from .share_place import gates_enforced
from .place_journal import (
    _journal_place_report, _journal_status_report, _status_receipt, _same,
    write_report,
)

log = logger.create()

CHECKED = "checked"
UNCHECKED = "unchecked"

# The Kobo wire's "never": a clock every device-held state is newer than.
EPOCH = datetime(1970, 1, 1)

_CAS_ATTEMPTS = 3

# How far past the server's clock a stored clock may sit and still be one a
# device could honestly have sent (place_arbiter's skew allowance).
SKEW = timedelta(minutes=5)

# The smallest step that survives the sync token's float-seconds round trip.
FEED_STEP = timedelta(milliseconds=1)


def _now():
    return datetime.now(timezone.utc)


def _naive_utc(value):
    if value.tzinfo is not None and value.utcoffset() is not None:
        value = value.astimezone(timezone.utc)
    return value.replace(tzinfo=None)


def effective_clock(client_at, received_at):
    """The clock ``report_wins`` orders a report by: its client clock, unless
    missing or more than five minutes past its own receipt (naive UTC)."""
    received = _naive_utc(received_at)
    if client_at is None:
        return received
    client = _naive_utc(client_at)
    return received if client > received + timedelta(minutes=5) else client


def kobo_place_mode(user_id, device_id, session=None):
    """Return CHECKED, UNCHECKED, or None for today's path.

    None when the Kobo is unresolved, the device is not this account's, or
    the rollout switch is off for the account.
    """
    if not device_id or not gates_enforced(user_id):
        return None
    s = session if session is not None else ub.session
    row = s.execute(
        select(ub.Device.user_id, ub.Device.share_place)
        .where(ub.Device.id == int(device_id))
    ).first()
    if row is None or int(row.user_id) != int(user_id):
        return None
    return CHECKED if row.share_place else UNCHECKED


# -- the device's own journal row --------------------------------------------

@dataclass(frozen=True)
class JournalOutcome:
    accepted: bool
    rehydrate_pending: bool
    place_accepted: bool = False


def _journal_report(row):
    """The report a journal row holds, or None if it holds none (a latch or
    nudge placeholder)."""
    if row is None:
        return None
    clock = _latest(row.client_modified_at, row.status_modified_at)
    if clock is None and row.progress_percent is None and not row.location_value \
            and row.reading_status is None:
        return None
    return Report(clock, row.server_modified_at)


# Spec section 13: each journal observation (place, status) is ordered by
# PR 1's Report(raw client clock, that observation's own receipt), built at
# read time so report_wins applies the skew clamp and the receipt tiebreak.
# Nothing normalized is stored, so rows the switch-off path wrote (raw
# clocks) read the same way. Writing one observation never touches the
# other's pair.

def _latest(*clocks):
    present = [_naive_utc(clock) for clock in clocks if clock is not None]
    return max(present) if present else None


def record_own_report(*, device_id, book_id, client_at, place=None,
                      status=None, status_supplied=False, session=None):
    """Journal a Kobo report through the common CAS writer, retaining its latch."""
    s = session if session is not None else ub.session
    row = s.execute(select(ub.DeviceReadingPosition.rehydrate_needed).where(
        ub.DeviceReadingPosition.device_id == int(device_id),
        ub.DeviceReadingPosition.book_id == int(book_id),
    )).first()
    pending = bool(row is not None and row.rehydrate_needed) or _nudged(
        s, device_id, book_id)
    from . import kobo_removal
    if place and pending and kobo_removal.own_restore_pending(device_id, book_id, session=s):
        previous = s.query(ub.DeviceReadingPosition).filter_by(
            device_id=device_id, book_id=book_id).one_or_none()
        progress = place.get('progress_percent')
        from ..kobo import KOB0_COVER_RESET_PROGRESS_EPSILON
        if (progress is not None and 0 <= progress <= KOB0_COVER_RESET_PROGRESS_EPSILON
                and previous is not None and previous.progress_percent is not None
                and previous.progress_percent > progress):
            place = None
            status_supplied = False
    outcome = write_report(
        device_id=device_id, book_id=book_id, client_at=client_at,
        place=place, status=status, status_supplied=status_supplied,
        received_at=_now(), session=s,
    )
    if outcome.place_accepted and place and place.get('location_type') == 'KoboSpan':
        from .kobo_resume import warm_alignment
        warm_alignment(book_id)
    return JournalOutcome(outcome.accepted, pending, outcome.place_accepted)


def _nudged(session, device_id, book_id):
    nudge = ub.KoboSharePlaceNudge
    return session.execute(select(nudge.id).where(
        nudge.device_id == device_id, nudge.book_id == book_id,
    )).first() is not None


def _kobo_ts(value):
    from ..kobo import convert_to_kobo_timestamp_string
    return convert_to_kobo_timestamp_string(value if value is not None else EPOCH)


def journal_state_response(book, row):
    """Render GET /state for an unchecked Kobo from its own journal row.

    With no report on the row, render a transient reading state that holds
    nothing: no CurrentBookmark and every clock at the epoch, so whatever the
    device holds locally wins. Nothing is persisted either way.
    """
    from ..kobo import _clean_progress, get_read_status_for_kobo
    report = _journal_report(row)
    if report is None:
        clock = status_clock = place_clock = None
    else:
        place_clock = row.client_modified_at or (
            row.server_modified_at if _journal_place_report(row) else None)
        status_clock = row.status_modified_at or (
            _status_receipt(row) if _journal_status_report(row) else None)
        clock = _latest(place_clock, status_clock)
    response = {
        "EntitlementId": book.uuid,
        "Created": _kobo_ts(book.timestamp),
        "LastModified": _kobo_ts(clock),
        "PriorityTimestamp": _kobo_ts(clock),
        "StatusInfo": {
            "LastModified": _kobo_ts(status_clock),
            "Status": get_read_status_for_kobo(SimpleNamespace(
                read_status=row.reading_status if report is not None else None)),
            "TimesStartedReading": 0,
        },
        # An unchecked Kobo's statistics are not stored (PR-NOTES); serving
        # an epoch-clocked empty block keeps the device's own.
        "Statistics": {"LastModified": _kobo_ts(None)},
    }
    if report is not None and (row.progress_percent is not None
                               or row.location_value):
        mark = {"LastModified": _kobo_ts(place_clock)}
        if row.progress_percent is not None:
            mark["ProgressPercent"] = _clean_progress(row.progress_percent)
        if row.content_source_progress_percent is not None:
            mark["ContentSourceProgressPercent"] = _clean_progress(
                row.content_source_progress_percent)
        if row.location_value:
            mark["Location"] = {
                "Value": row.location_value,
                "Type": row.location_type,
                "Source": row.location_source,
            }
        response["CurrentBookmark"] = mark
    return response


# -- the shared bookmark ------------------------------------------------------

def shared_bookmark_report(progress_percent, location_value, last_modified,
                           server_modified_at):
    """The report the shared bookmark holds, or None if it was never written.

    A row with no receipt predates the receipt column and was not backfilled;
    its receipt is unknown, so it is ordered as received at the epoch (any
    receipt-checked report outranks it) rather than trusting its device clock.
    """
    if progress_percent is None and not location_value:
        return None
    return Report(last_modified, server_modified_at or EPOCH)


@dataclass(frozen=True)
class SharedWriteOutcome:
    accepted: bool
    percentage: object
    clock: object = None
    received_at: object = None


def write_shared_bookmark(bookmark_id, *, client_at, progress_percent,
                          content_source_progress_percent=None,
                          content_source_supplied=False,
                          location=None, location_supplied=False,
                          block_lower_at_or_below=None, shared_from_koreader=False,
                          span_kepub_identity=None, received_at=None, session=None):
    """Arbitrate one checked writer's place onto the shared Kobo bookmark.

    Latest wins by ``report_wins``: a deliberate backward move is accepted,
    an older report arriving later is not, and a client clock more than five
    minutes past its receipt is ordered by the receipt. The stored clock is
    the winning report's effective clock, so the reading-state feed clock
    stays monotonic and a later winner always moves the sync frontier.
    ``block_lower_at_or_below`` keeps today's armed-latch cover-reset guard.
    The write is a compare-and-swap on the receipt, retried on contention.
    """
    s = session if session is not None else ub.session
    mark = ub.KoboBookmark
    for _ in range(_CAS_ATTEMPTS):
        row = s.execute(select(
            mark.progress_percent, mark.location_value, mark.last_modified,
            mark.server_modified_at, mark.kobo_reading_state_id,
            mark.shared_from_koreader, mark.location_source, mark.location_type,
            mark.content_source_progress_percent,
        ).where(mark.id == bookmark_id)).first()
        if row is None:
            return SharedWriteOutcome(False, None)
        received_at = received_at or _now()
        current = shared_bookmark_report(
            row.progress_percent, row.location_value, row.last_modified,
            row.server_modified_at)
        if not report_wins(Report(client_at, received_at), current):
            return SharedWriteOutcome(False, row.progress_percent, row.last_modified)
        if (block_lower_at_or_below is not None and progress_percent is not None
                and progress_percent <= block_lower_at_or_below
                and row.progress_percent is not None
                and row.progress_percent > progress_percent):
            return SharedWriteOutcome(False, row.progress_percent, row.last_modified)
        clock = effective_clock(client_at, received_at)
        values = {"last_modified": clock, "server_modified_at": received_at,
                  # A percentage-only report retains the stored Location's
                  # origin; it cannot turn a converted span into a native one.
                  "shared_from_koreader": (shared_from_koreader or
                                           (row.shared_from_koreader and not location_supplied)),
                  "span_kepub_identity": span_kepub_identity}
        if shared_from_koreader and not row.shared_from_koreader:
            # Preserve the last native Location for a Kobo with no own report.
            # It must never be handed the newly converted, ineligible span.
            values.update(native_location_value=row.location_value,
                          native_location_source=row.location_source,
                          native_location_type=row.location_type,
                          native_progress_percent=row.progress_percent,
                          native_content_source_progress_percent=row.content_source_progress_percent)
        if progress_percent is not None:
            values["progress_percent"] = progress_percent
            if progress_percent > 0:
                values["created_at"] = case(
                    (mark.created_at.is_(None), clock), else_=mark.created_at)
        if content_source_supplied:
            values["content_source_progress_percent"] = content_source_progress_percent
        if location_supplied:
            location = location or {}
            values.update({
                "location_value": location.get("Value"),
                "location_type": location.get("Type"),
                "location_source": location.get("Source"),
            })
        receipt = mark.server_modified_at
        result = s.execute(update(mark.__table__).where(
            mark.id == bookmark_id,
            receipt.is_(None) if row.server_modified_at is None
            else receipt == row.server_modified_at,
        ).values(**values))
        if result.rowcount != 1:
            continue
        if row.kobo_reading_state_id is not None:
            # Only now that this write moved the receipt: a lost CAS or
            # exhausted retries leave the legacy child clocks untouched.
            _settle_legacy_future_clocks(
                row.kobo_reading_state_id, row.server_modified_at, session=s)
            advance_feed_clock(row.kobo_reading_state_id, clock, session=s)
        stored = progress_percent if progress_percent is not None else row.progress_percent
        return SharedWriteOutcome(True, stored, clock, received_at)
    return SharedWriteOutcome(False, None)


def advance_feed_clock(reading_state_id, clock, *, session):
    """Move a KoboReadingState's feed clock for an accepted shared change.

    The new clock is ``clock`` when that is later than the stored one, and
    otherwise one step past the stored one: every accepted change must pass
    the frontier a Kobo already holds, including a same-second receipt
    tiebreak and a change below a legacy future-dated clock. Returns the
    clock written (naive UTC).
    """
    state = ub.KoboReadingState
    stored = session.execute(select(state.last_modified).where(
        state.id == reading_state_id)).scalar()
    target = _naive_utc(clock)
    if stored is not None and _naive_utc(stored) >= target:
        target = _naive_utc(stored) + FEED_STEP
    session.execute(update(state.__table__).where(
        state.id == reading_state_id,
    ).values(last_modified=target, priority_timestamp=target))
    return target


def _settle_legacy_future_clocks(reading_state_id, baseline, *, session):
    """Freeze legacy future-dated shared status and statistics clocks at the
    baseline they are ordered by (the bookmark receipt captured before this
    write), once this write's compare-and-swap has moved that receipt.

    A legacy fast device can have left them further in the future than any
    honest clock; until replaced they are ordered at the shared bookmark's
    receipt (capped at the upgrade by the migration, see
    ``skew_ordered_clock``). Writing that receipt into them before an
    accepted shared place moves it keeps their ordering, so a place-only
    write cannot re-time them. Core updates: the feed clock is untouched.
    Reached only from ``write_shared_bookmark`` (enforced, checked writers).
    """
    if baseline is None:
        return
    stats, read, state = ub.KoboStatistics, ub.ReadBook, ub.KoboReadingState
    cutoff = _naive_utc(_now()) + SKEW
    session.execute(update(stats.__table__).where(
        stats.kobo_reading_state_id == reading_state_id,
        stats.last_modified > cutoff,
    ).values(last_modified=baseline))
    owner = session.execute(select(state.user_id, state.book_id).where(
        state.id == reading_state_id)).first()
    if owner is not None:
        session.execute(update(read.__table__).where(
            read.user_id == owner.user_id, read.book_id == owner.book_id,
            read.last_modified > cutoff,
        ).values(last_modified=baseline))


def future_skewed(stored, now=None):
    """True when a stored clock is further past the server's clock than any
    honest device could be: such a clock cannot outrank a report."""
    if stored is None:
        return False
    return _naive_utc(stored) > future_cutoff(now)


def future_cutoff(now=None):
    """Stored clocks after this are further in the future than any honest
    device clock (naive UTC)."""
    return _naive_utc(now or _now()) + SKEW


def skew_ordered_clock(stored, baseline):
    """The clock a stored status or statistics clock is ordered by: itself,
    unless future-skewed, then ``baseline`` (the shared receipt)."""
    if stored is not None and future_skewed(stored):
        return baseline
    return stored


def own_place_newer(device_id, book_id, *, session=None):
    """True when this Kobo's own journal report is strictly newer than the
    shared place: the shared state is then older than what the device holds
    and must not be sent to it."""
    s = session if session is not None else ub.session
    if active_echo_guard(device_id, book_id, session=s) is not None:
        # A journaled echo is fresh, but it is not a newer reading place.
        return False
    journal = ub.DeviceReadingPosition.__table__
    own = s.execute(select(journal).where(
        journal.c.device_id == int(device_id),
        journal.c.book_id == int(book_id),
    )).first()
    own_report = _journal_place_report(own)
    if own_report is None:
        return False
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    shared = s.execute(
        select(mark.progress_percent, mark.location_value, mark.last_modified,
               mark.server_modified_at)
        .join(state, mark.kobo_reading_state_id == state.id)
        .join(ub.Device, ub.Device.user_id == state.user_id)
        .where(ub.Device.id == int(device_id), state.book_id == int(book_id))
    ).first()
    shared_report = None if shared is None else shared_bookmark_report(
        shared.progress_percent, shared.location_value, shared.last_modified,
        shared.server_modified_at)
    return shared_report is not None and report_wins(own_report, shared_report)


# -- turning the box on -------------------------------------------------------

def refresh_share_place_nudges(device, *, session):
    """Arm the one-time turn-on emission for a Kobo whose box was turned on.

    For each book with a shared place, the device's own journal row goes
    through the arbiter against it; the book is armed only where the shared
    place winning). Nudges armed by an earlier turn-on are re-decided.
    Nothing is written to the shared rows, so no other Kobo is sent anything.

    Re-download repair latches armed while the box was off were never served
    (they carry the shared state, which was not this device's). They are
    disarmed here: the nudge is the arbiter's answer for each book, and a
    latch left armed would send the shared place where the device's own
    place is newer, then echo it a second time on acknowledgement.
    """
    if device.kind != "kobo":
        return 0
    clear_share_place_nudges(device.id, session=session)
    journal = ub.DeviceReadingPosition.__table__
    session.execute(update(journal).where(
        journal.c.device_id == int(device.id),
        journal.c.rehydrate_needed.is_(True),
    ).values(rehydrate_needed=False))
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    shared = session.execute(
        select(state.book_id, mark.progress_percent, mark.location_value,
               mark.last_modified, mark.server_modified_at)
        .join(mark, mark.kobo_reading_state_id == state.id)
        .where(state.user_id == device.user_id)
    ).all()
    if not shared:
        return 0
    own = {
        row.book_id: row for row in session.execute(select(journal).where(
            journal.c.device_id == device.id,
            journal.c.book_id.in_([row.book_id for row in shared]),
        )).all()
    }
    armed = []
    for row in shared:
        report = shared_bookmark_report(
            row.progress_percent, row.location_value, row.last_modified,
            row.server_modified_at)
        if report is not None and report_wins(report, _journal_place_report(own.get(row.book_id))):
            armed.append(row.book_id)
    if not armed:
        return 0
    now = _now()
    session.execute(sqlite_insert(ub.KoboSharePlaceNudge.__table__).values([
        {"device_id": int(device.id), "book_id": int(book_id), "armed_at": now}
        for book_id in armed
    ]).on_conflict_do_nothing(index_elements=["device_id", "book_id"]))
    return len(armed)


def arm_download_place_nudge(device_id, book_id, *, session):
    """Re-send a book's shared place once to a Kobo that proved it downloaded it.

    Nickel treats every (re-)download as "forget the position I had", so it
    opens the book at the cover. A shared place sent before the download is
    gone from the device, but the device's reading-state cursor is already
    past it, so nothing would send it again until the account's place changed
    (#2688). Called once the download is proven complete: the same proof that
    makes the delivered span exact.

    Armed only where the turn-on nudge would be: the box is on and the shared
    place beats this Kobo's own report. For a Kobo with an older report of
    its own, the own-place restore armed at download time sends the same
    place, and the sync drops the nudge's copy as a duplicate; the nudge is
    what covers a Kobo with no report, or one past that restore's window.
    Returns whether a nudge was armed.
    """
    device = session.execute(
        select(ub.Device.user_id, ub.Device.kind, ub.Device.share_place)
        .where(ub.Device.id == int(device_id))
    ).first()
    if (device is None or device.kind != "kobo" or not device.share_place
            or not gates_enforced(device.user_id)):
        return False
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    shared = session.execute(
        select(mark.progress_percent, mark.location_value, mark.last_modified,
               mark.server_modified_at)
        .join(state, mark.kobo_reading_state_id == state.id)
        .where(state.user_id == device.user_id, state.book_id == int(book_id))
    ).first()
    shared_report = None if shared is None else shared_bookmark_report(
        shared.progress_percent, shared.location_value, shared.last_modified,
        shared.server_modified_at)
    if shared_report is None:
        return False
    journal = ub.DeviceReadingPosition.__table__
    own = session.execute(select(journal).where(
        journal.c.device_id == int(device_id),
        journal.c.book_id == int(book_id),
    )).first()
    if not report_wins(shared_report, _journal_place_report(own)):
        return False
    # Give each completed download a new nudge ID. Even an acknowledgement
    # from before the upgrade can clear only the ID it originally carried.
    session.execute(sqlite_insert(ub.KoboSharePlaceNudge.__table__).prefix_with(
        "OR REPLACE",
    ).values(device_id=int(device_id), book_id=int(book_id), armed_at=_now()))
    return True


def convert_waiting_koreader_place(device_id, book_id, *, session, wait=None):
    """Convert the shared KOReader place to the current library KEPUB.

    A KOReader XPointer becomes a Kobo span only when the report arrives, and
    only if the library KEPUB exists then. A KEPUB made later, for example on
    the first Kobo download, left the shared place with a percentage and no
    span this Kobo can use, so the download sent no place. Convert the report
    that wrote the shared place if its original journal entry is still present.
    Returns whether the shared place changed. ``wait`` is ``koreader_span``'s.
    """
    from .. import calibre_db
    from ..progress_syncing.models import KOSyncProgress
    from .device_registry import find_koreader_device
    from .koreader_position import KOREADER_LOCATION_TYPE
    device = session.execute(
        select(ub.Device.user_id, ub.Device.kind).where(ub.Device.id == int(device_id))
    ).first()
    if device is None or device.kind != "kobo" or not gates_enforced(device.user_id):
        return False
    state, mark = ub.KoboReadingState, ub.KoboBookmark
    shared = session.execute(
        select(mark.id, mark.progress_percent, mark.last_modified, mark.server_modified_at,
               mark.span_kepub_identity, mark.shared_from_koreader, mark.location_value)
        .join(state, mark.kobo_reading_state_id == state.id)
        .where(state.user_id == device.user_id, state.book_id == int(book_id))
    ).first()
    if shared is None or shared.progress_percent is None or shared.server_modified_at is None:
        return False
    # A Kobo that saved its own Location owns the shared place, even at the
    # same percentage: its write clears shared_from_koreader.
    if shared.location_value is not None and not shared.shared_from_koreader:
        return False
    book = calibre_db.get_book(int(book_id))
    if book is None:
        return False
    _epub, kepub = _book_paths(book)
    if shared.span_kepub_identity == _readable_kepub_identity(kepub):
        return False
    # The shared KOReader row identifies the winning reader and pointer.
    # The receipt links it to this bookmark, even for a percentage-only update
    # that retained the older locator origin flag. Older builds could stamp
    # different receipts for one report. Those cannot distinguish an old
    # shared place from a newer Kobo write whose KOSync mirror failed.
    winner_query = select(KOSyncProgress.device_id, KOSyncProgress.progress,
                          KOSyncProgress.client_modified_at).where(
        KOSyncProgress.user_id == device.user_id,
        KOSyncProgress.document == str(book_id),
        KOSyncProgress.timestamp == shared.server_modified_at,
    )
    winner = session.execute(winner_query).one_or_none()
    if winner is None:
        return False
    source = find_koreader_device(user_id=device.user_id, device_id=winner.device_id, session=session)
    if source is None:
        return False
    journal = ub.DeviceReadingPosition
    origins = []
    if (shared.shared_from_koreader and effective_clock(
            winner.client_modified_at, shared.server_modified_at) == shared.last_modified):
        origins.append(and_(ub.Device.share_place.is_(True),
                            journal.server_modified_at == shared.server_modified_at,
                            journal.client_modified_at == winner.client_modified_at))
    if winner.client_modified_at is None:
        # An app without our device header (#2783, KOReader's built-in sync)
        # has no share box: its place is always shared. Its journal row keeps
        # the receipt as the observation clock.
        origins.append(journal.client_modified_at == shared.server_modified_at)
    if not origins:
        return False
    observation = (
        select(journal.location_source)
        .join(ub.Device, journal.device_id == ub.Device.id)
        .where(ub.Device.id == source.id, ub.Device.user_id == device.user_id,
               ub.Device.active.is_(True), or_(*origins),
               journal.book_id == int(book_id),
               journal.progress_percent == shared.progress_percent,
               journal.location_type == KOREADER_LOCATION_TYPE,
               journal.location_value == winner.progress)
    )
    document = session.execute(observation).scalar_one_or_none()
    if document is None:
        return False
    location, identity = koreader_span(book_id, document, winner.progress, wait=wait)
    if location is None or identity != _readable_kepub_identity(kepub):
        return False
    values = {"location_value": location.get("Value"),
              "location_source": location.get("Source"),
              "location_type": location.get("Type"),
              "span_kepub_identity": identity,
              "shared_from_koreader": True,
              # Override the column onupdate defaults. This is the same report.
              "last_modified": shared.last_modified,
              "server_modified_at": shared.server_modified_at}
    result = session.execute(update(mark.__table__).where(
        mark.id == shared.id,
        mark.last_modified == shared.last_modified,
        mark.server_modified_at == shared.server_modified_at,
        mark.progress_percent == shared.progress_percent,
        mark.shared_from_koreader == shared.shared_from_koreader,
        mark.location_value.is_not_distinct_from(shared.location_value),
        winner_query.where(KOSyncProgress.device_id == winner.device_id,
                           KOSyncProgress.client_modified_at == winner.client_modified_at,
                           KOSyncProgress.progress == winner.progress).exists(),
        observation.where(journal.location_source == document).exists(),
    ).values(**values))
    if result.rowcount == 1:
        log.debug("Kobo download of book %s: converted the waiting KOReader place "
                  "for the downloaded KEPUB", book_id)
    return result.rowcount == 1


def clear_share_place_nudges(device_id, *, session):
    nudge = ub.KoboSharePlaceNudge.__table__
    return session.execute(nudge.delete().where(
        nudge.c.device_id == int(device_id))).rowcount


# -- exact delivery and the inexact echo guard (spec sections 14a, 14b) --------

def _book_paths(book):
    from ..annotations import _book_format_path
    try:
        return _book_format_path(book, "EPUB"), _book_format_path(book, "KEPUB")
    except (OSError, TypeError, AttributeError):
        # A missing/unavailable library cannot establish an exact place.
        return None, None


def _file_identity(path):
    stat = os.stat(path)
    return f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}"


def opened_kepub_identity(file):
    """Identity of the open file backing a KEPUB response or staged rewrite."""
    try:
        return _file_identity(file.fileno())
    except (AttributeError, OSError, ValueError):
        return None


def koreader_span(book_id, document, progress, *, wait=None):
    """Convert only an XPointer known to address the current library EPUB.

    Return the span and the KEPUB identity used in the conversion. Replacing
    either file during conversion invalidates the result.

    The first conversion of a book reads both files, which can take seconds on
    a small server or a network drive. With ``wait`` the caller gets
    ``TimeoutError`` after that many seconds; the reading finishes in its
    worker and stays cached, so asking again later is quick.
    """
    from .. import calibre_db
    from .koreader_position import is_xpointer, recorded_fingerprint, same_text
    from .kepub_alignment import xpointer_to_span
    from .parallel import run_blocking
    if not is_xpointer(progress) or not isinstance(document, str):
        return None, None
    book = calibre_db.get_book(int(book_id))
    if book is None:
        return None, None
    # Looking for the files can wait on the drive too, so that also happens in
    # the worker. It gets plain values: database rows belong to this thread.
    files = SimpleNamespace(path=book.path, data=[
        SimpleNamespace(format=row.format, name=row.name) for row in book.data])
    proof = recorded_fingerprint(book_id, document)

    def convert():
        epub, kepub = _book_paths(files)
        if not epub or not kepub:
            return None, None
        try:
            before = (_file_identity(epub), _file_identity(kepub))
            if not same_text(epub, document, proof):
                return None, None
            found = xpointer_to_span(epub, kepub, progress)
            if not found or before != (_file_identity(epub), _file_identity(kepub)):
                return None, None
            source, span = found
            return {"Source": source, "Value": span, "Type": "KoboSpan"}, before[1]
        except (OSError, TypeError, ValueError):
            return None, None
    return run_blocking(convert, timeout=wait)


def clear_echo_guard(device_id, book_id=None, *, session=None):
    s = session if session is not None else ub.session
    table = ub.KoboPlaceEchoGuard.__table__
    terms = [table.c.device_id == int(device_id)]
    if book_id is not None:
        terms.append(table.c.book_id == int(book_id))
    s.execute(table.delete().where(*terms))


def active_echo_guard(device_id, book_id, *, session=None):
    s = session if session is not None else ub.session
    table = ub.KoboPlaceEchoGuard.__table__
    return s.execute(select(table).where(
        table.c.device_id == int(device_id), table.c.book_id == int(book_id),
        table.c.armed_at > _naive_utc(_now()) - timedelta(days=7),
    )).first()


def _readable_kepub_identity(path):
    """Cheap identity of a nonempty accessible file, stable across the check."""
    if not path:
        return None
    try:
        before = _file_identity(path)
        with open(path, "rb") as stream:
            if not stream.read(1):
                return None
        return before if before == _file_identity(path) else None
    except (OSError, TypeError):
        return None


def completed_kepub_identity(device_id, book, *, session=None):
    """Proof this device completed a download of the current readable KEPUB.

    New downloads freeze completed_at/file identity in record_download.
    Restore arming invalidates that proof. Pre-column pending/served rows
    are the historical completed-download states; only those retain the old
    format/mtime proof. An armed-to-empty annotation response is never proof.
    """
    from .kobo_post_download_restore import RESTORE_ARMED, RESTORE_PENDING, RESTORE_SERVED
    s = session if session is not None else ub.session
    row = s.query(ub.KoboDeviceBookDownload).filter_by(
        device_id=int(device_id), book_id=int(book.id)).one_or_none()
    if (row is None or (row.book_format or "").lower() != "kepub"
            or row.restore_state == RESTORE_ARMED):
        return None
    _epub, path = _book_paths(book)
    identity = _readable_kepub_identity(path)
    if identity is None:
        return None
    if row.completed_at is not None:
        if row.kepub_file_identity != identity:
            return None
        completed = row.completed_at
    elif (row.kepub_file_identity is None
          and row.restore_state in (RESTORE_PENDING, RESTORE_SERVED)):
        completed = row.downloaded_at
    else:
        return None
    try:
        written = datetime.fromtimestamp(os.stat(path).st_mtime, timezone.utc)
        if completed is not None and _naive_utc(completed) >= _naive_utc(written):
            return identity if identity == _readable_kepub_identity(path) else None
    except OSError:
        pass
    return None


def native_bookmark_response(bookmark, response):
    """Historical native Location for an unresolved reader of a converted row."""
    if not bookmark.shared_from_koreader:
        return response
    response = dict(response)
    if bookmark.native_location_value:
        response["Location"] = {
            "Value": bookmark.native_location_value,
            "Source": bookmark.native_location_source,
            "Type": bookmark.native_location_type,
        }
    else:
        response.pop("Location", None)
    return response


def delivery_bookmark(book, bookmark, response, device_id, *, first_offer=False):
    """Prove exact delivery, otherwise arm and serve only a held native place.

    Conversion freezes the KEPUB identity at write time. Native Kobo writes
    freeze the sender's completed-download proof at that same seam. Receiver
    proof is rechecked here, including replay; a later sender download cannot
    validate an earlier report. No held Location means no shared bookmark.

    ``first_offer``: this state travels in the offer of a book this Kobo has
    never downloaded or reported on. It fetches the library's current KEPUB
    next and opens it at the place in the offer, so that file is the proof.
    """
    own = ub.session.query(ub.DeviceReadingPosition).filter_by(
        device_id=int(device_id), book_id=int(book.id)).one_or_none()
    if own is not None and bookmark.server_modified_at is not None:
        # #2783: this Kobo has now been sent this shared place, exactly or
        # held; a later return to its old place is its own reading.
        # The first serve of this place is when the Kobo could first see it;
        # a re-serve must not make a move it clocked in between look queued.
        if (own.served_shared_at is None or own.served_shared_received_at is None
                or _naive_utc(own.served_shared_received_at)
                != _naive_utc(bookmark.server_modified_at)):
            own.served_shared_at = _naive_utc(_now())
        own.served_shared_received_at = bookmark.server_modified_at
    receiver_identity = completed_kepub_identity(device_id, book)
    if (first_offer and receiver_identity is None
            and own is None and not _has_download_record(device_id, book.id)):
        receiver_identity = _readable_kepub_identity(_book_paths(book)[1])
    if (receiver_identity is not None and bookmark.location_value
            and bookmark.location_source and bookmark.location_type == "KoboSpan"
            and bookmark.span_kepub_identity == receiver_identity):
        clear_echo_guard(device_id, book.id)
        response = _with_kobo_percentage(book, bookmark, response)
        _log_delivery(book, device_id, "exact shared place", response)
        return response
    if own is not None and own.location_value:
        held = own
    elif bookmark.shared_from_koreader:
        held = SimpleNamespace(
            location_value=bookmark.native_location_value,
            location_source=bookmark.native_location_source,
            location_type=bookmark.native_location_type,
            progress_percent=bookmark.native_progress_percent,
            content_source_progress_percent=bookmark.native_content_source_progress_percent)
    else:
        held = bookmark
    # No shared place has ever been written, so no inexact delivery to arm.
    if bookmark.progress_percent is None and not bookmark.location_value:
        return None
    held_reason = (_held_reason(device_id, book, bookmark, receiver_identity)
                   if log.isEnabledFor(logging.DEBUG) else None)
    table = ub.KoboPlaceEchoGuard.__table__
    values = dict(device_id=int(device_id), book_id=int(book.id),
                  location_value=held.location_value, location_source=held.location_source,
                  progress_percent=held.progress_percent,
                  content_source_progress_percent=held.content_source_progress_percent,
                  shared_received_at=bookmark.server_modified_at, armed_at=_now())
    insert = sqlite_insert(table).values(**values)
    ub.session.execute(insert.on_conflict_do_update(
        index_elements=["device_id", "book_id"],
        set_={key: value for key, value in values.items()
              if key not in ("device_id", "book_id")},
        where=~_same(table.c.shared_received_at, bookmark.server_modified_at),
    ))
    if not held.location_value:
        if held_reason is not None:
            _log_delivery(book, device_id, held_reason + "; no own place to hold, so no bookmark", None)
        return None
    response = dict(response)
    response["Location"] = {"Value": held.location_value,
                            "Source": held.location_source,
                            "Type": held.location_type}
    if held_reason is not None:
        _log_delivery(book, device_id, held_reason + "; sent this Kobo's own place", response)
    return response


def _has_download_record(device_id, book_id):
    return ub.session.query(ub.KoboDeviceBookDownload.id).filter_by(
        device_id=int(device_id), book_id=int(book_id)).first() is not None


def _with_kobo_percentage(book, bookmark, response):
    """``response`` with the percentage a Kobo itself reports at the exact place.

    The web reader weights the book by text and a Kobo by the size of each
    KEPUB document, so the same place is 26% in one and 16% in the other, and
    the shelf showed the web's figure until the book was opened (#2821).
    """
    from .kepub_alignment import kobo_progress_percent
    from ..kobo import _clean_progress
    if not bookmark.shared_from_koreader:
        return response  # a Kobo's own report is already in its own terms
    try:
        _epub, kepub = _book_paths(book)
        percent = (kobo_progress_percent(kepub, bookmark.location_source,
                                         bookmark.location_value) if kepub else None)
    except Exception:  # the shared figure is still a fair answer
        log.debug("Could not work out the Kobo's percentage", exc_info=True)
        return response
    if percent is None:
        return response
    response = dict(response)
    response["ProgressPercent"] = _clean_progress(round(percent, 2))
    return response


def _held_reason(device_id, book, bookmark, receiver_identity):
    """Why a Kobo was not sent the shared span (#2804). DEBUG only."""
    try:
        return "held: " + _held_cause(device_id, book, bookmark, receiver_identity)
    except Exception:  # a diagnostic must never fail a sync
        log.debug("Could not explain the held Kobo place", exc_info=True)
        return "held: reason unavailable"


def _held_cause(device_id, book, bookmark, receiver_identity):
    if receiver_identity is None:
        _epub, path = _book_paths(book)
        if _readable_kepub_identity(path) is None:
            return "the library has no readable KEPUB for this book, so no place can be exact"
        row = ub.session.query(ub.KoboDeviceBookDownload).filter_by(
            device_id=int(device_id), book_id=int(book.id)).one_or_none()
        if row is None or (row.book_format or "").lower() != "kepub":
            return "this Kobo has no recorded KEPUB download of this book from this server"
        return ("this Kobo has not finished downloading the library's current KEPUB: "
                + _unproven_download(row, path))
    has_span = (bookmark.location_value and bookmark.location_source
                and bookmark.location_type == "KoboSpan")
    if not bookmark.span_kepub_identity or (bookmark.shared_from_koreader and not has_span):
        return ("the shared page was never converted for the library's KEPUB"
                + _unconverted_page(book, bookmark))
    if not has_span:
        return "the shared place has no KoboSpan (it could only be shared as a percentage)"
    return "the shared span was converted against a different KEPUB than this Kobo holds"


def _unconverted_page(book, bookmark):
    """Which step of ``koreader_span`` stops the shared page (#324)."""
    from .kepub_alignment import same_book_text, xpointer_to_span
    from .koreader_position import KOREADER_LOCATION_TYPE, recorded_fingerprint, same_text
    from .parallel import run_blocking
    journal, state = ub.DeviceReadingPosition, bookmark.kobo_reading_state
    report = (ub.session.query(journal.location_source, journal.location_value)
              .join(ub.Device, journal.device_id == ub.Device.id)
              .filter(ub.Device.user_id == state.user_id, journal.book_id == int(book.id),
                      journal.location_type == KOREADER_LOCATION_TYPE,
                      or_(journal.server_modified_at == bookmark.server_modified_at,
                          journal.client_modified_at == bookmark.server_modified_at))
              .first())
    epub, kepub = _book_paths(book)
    if report is None or not kepub:
        return ""
    if not epub:
        return ": the library has no EPUB to find KOReader's page in"
    document, place = report
    proof = recorded_fingerprint(book.id, document)

    def find():
        if not same_text(epub, document, proof):
            return (": KOReader's copy of the book (%s) isn't recognised as the library's EPUB; "
                    "download the book again in KOReader" % document)
        if not same_book_text(epub, kepub):
            return ": the library's EPUB and KEPUB don't hold the same text"
        if xpointer_to_span(epub, kepub, place) is None:
            return ": no text in the KEPUB matches KOReader's place %s" % place
        return " yet"

    return run_blocking(find, timeout=10)


def _unproven_download(row, path):
    """Which part of completed_kepub_identity's proof this download row lacks."""
    from .kobo_post_download_restore import RESTORE_ARMED, RESTORE_PENDING, RESTORE_SERVED

    def utc(value):
        return "%s UTC" % _naive_utc(value).isoformat(" ", "seconds") if value else "an unknown time"

    if row.restore_state == RESTORE_ARMED:
        return ("the book was sent to this Kobo again at %s and it has not downloaded it since"
                % utc(row.downloaded_at))
    if row.completed_at is None and row.kepub_file_identity is not None:
        return ("this Kobo's download at %s never finished (no completed transfer was "
                "recorded; the download's own DEBUG line says why)" % utc(row.downloaded_at))
    if row.completed_at is not None and row.kepub_file_identity != _readable_kepub_identity(path):
        return "the library KEPUB was replaced after this Kobo's download at %s" % utc(row.completed_at)
    if (row.completed_at is None and row.kepub_file_identity is None
            and row.restore_state not in (RESTORE_PENDING, RESTORE_SERVED)):
        # completed_kepub_identity accepts an untracked row only in these two
        # historical states; any other one can never prove the download.
        return ("this Kobo's download at %s is from before CWNG recorded finished downloads, "
                "so it cannot be proven; remove the download on the Kobo and download the "
                "book again" % utc(row.downloaded_at))
    written = datetime.fromtimestamp(os.stat(path).st_mtime, timezone.utc)
    downloaded = row.completed_at or row.downloaded_at
    if downloaded is None or _naive_utc(written) > _naive_utc(downloaded):
        return ("the library KEPUB was written at %s, after this Kobo's download at %s"
                % (utc(written), utc(downloaded)))
    return ("the library KEPUB (written at %s) changed while this sync checked this "
            "Kobo's download at %s" % (utc(written), utc(downloaded)))


def _log_delivery(book, device_id, reason, response):
    response = response or {}
    location = response.get("Location") or {}
    log.debug(
        "Kobo place for book %s device %s: %s; CurrentBookmark ProgressPercent=%s "
        "ContentSourceProgressPercent=%s Location=%s %s",
        book.id, device_id, reason, response.get("ProgressPercent"),
        response.get("ContentSourceProgressPercent"),
        location.get("Type"), location.get("Value"),
    )


def _span_ordinal(value):
    match = re.fullmatch(r"kobo\.([0-9]{1,9})\.([0-9]{1,9})", value or "")
    return tuple(map(int, match.groups())) if match else None


def _first_spine_source(book):
    from .kepub_alignment import _kepub
    _epub, path = _book_paths(book)
    if not path:
        return None
    kepub = _kepub(path)
    return kepub.documents[0].member if kepub and kepub.documents else None


def _same_place(place, location_value, location_source, progress_percent):
    """Whether a CurrentBookmark names the place given by these columns: the
    same Location when it carries one, else the same percentage with none."""
    location = place.get("Location") or {}
    value = location.get("Value")
    if value:
        return value == location_value and location.get("Source") == location_source
    return not location_value and place.get("ProgressPercent") == progress_percent


def is_unmoved_report(device_id, book_id, place, bookmark_id, client_at=None):
    """#2783: a checked Kobo's report at the place it last reported, when
    another reader has since put a different place on the shared bookmark.

    Nickel clocks each PUT /state when it sends it, so a Kobo that slept with
    a book open reports its old place with a fresh clock before it syncs.
    That clock says when the Kobo spoke, not when it read, so it must not
    beat the other reader's newer place. Once the Kobo has been sent that
    place (``delivery_bookmark``), a return to its old place that the Kobo
    clocked (``client_at``) after the serve is a deliberate move and wins as
    before. One clocked before the serve was queued before the Kobo could
    have seen that place, so it has not moved. Judge before journaling.
    """
    journal = ub.DeviceReadingPosition.__table__
    own = ub.session.execute(select(
        journal.c.location_value, journal.c.location_source,
        journal.c.progress_percent, journal.c.server_modified_at,
        journal.c.served_shared_received_at, journal.c.served_shared_at,
    ).where(journal.c.device_id == int(device_id),
            journal.c.book_id == int(book_id))).first()
    if (own is None or own.server_modified_at is None
            or not _same_place(place, own.location_value, own.location_source,
                               own.progress_percent)):
        return False
    mark = ub.KoboBookmark
    shared = ub.session.execute(select(
        mark.location_value, mark.location_source, mark.progress_percent,
        mark.server_modified_at,
    ).where(mark.id == bookmark_id)).first()
    if shared is None or shared.server_modified_at is None:
        return False
    if (_same_place(place, shared.location_value, shared.location_source,
                    shared.progress_percent)
            and place.get("ProgressPercent") == shared.progress_percent):
        # Nothing newer to protect. A percentage-only write from another
        # reader keeps the old Location, so the percentage must match too.
        return False
    if (own.served_shared_received_at is not None
            and _naive_utc(own.served_shared_received_at)
            == _naive_utc(shared.server_modified_at)
            and (client_at is None or own.served_shared_at is None
                 or _naive_utc(client_at) > _naive_utc(own.served_shared_at))):
        # The Kobo was sent this place before it clocked this report, so a
        # return to its old one is a move. A place served before this release
        # (no serve time) or a report with no clock is judged as before.
        return False
    return _naive_utc(shared.server_modified_at) > _naive_utc(own.server_modified_at)


def is_inexact_echo(device_id, book, place):
    """Judge before journaling. A real move or expired guard clears the arm."""
    guard = active_echo_guard(device_id, book.id)
    if guard is None:
        # Do not take SQLite's write lock for the overwhelmingly common case
        # of no guard: concurrent bookmark writers must still reach the CAS.
        table = ub.KoboPlaceEchoGuard.__table__
        expired = ub.session.execute(select(table.c.id).where(
            table.c.device_id == int(device_id), table.c.book_id == int(book.id),
        )).first()
        if expired is not None:
            clear_echo_guard(device_id, book.id)
        return False
    location = place.get("Location") or {}
    value, source = location.get("Value"), location.get("Source")
    progress = place.get("ProgressPercent")
    echo = not value or (value == guard.location_value and source == guard.location_source)
    if not echo and progress == 0:
        echo = source == _first_spine_source(book)
        if not echo and not guard.location_value:
            from .kepub_alignment import _kepub
            _epub, path = _book_paths(book)
            kepub = _kepub(path) if path else None
            first = next(((doc.member, doc.ids[0]) for doc in kepub.documents
                          if doc.ids), None) if kepub else None
            echo = first == (source, value)
    incoming, armed = _span_ordinal(value), _span_ordinal(guard.location_value)
    if (not echo and source == guard.location_source and incoming and armed
            and incoming <= armed and progress is not None
            and guard.progress_percent is not None):
        # No measured chapter page step is available: use the spec's
        # conservative fallback of at most one book percentage point.
        delta = guard.progress_percent - progress
        echo = 0 <= delta <= 1
    if not echo:
        clear_echo_guard(device_id, book.id)
    return echo
