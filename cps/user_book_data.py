# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Single source of truth for per-user-book rows in app.db.

Several places need to enumerate "every app.db row that ties a user to a
book": deleting a book, merging a duplicate into the kept copy, switching
the Calibre database, deleting a user. Historically each site kept its own
hand-written list and the lists disagreed — the duplicate merge moved only
file formats (orphaning the user's annotations, reading progress and shelf
membership), the database-change wipe missed annotations entirely, and the
per-user delete left the user's annotation rows and on-disk backup files
behind.

These two functions are the ONLY place that set is enumerated:

* :func:`migrate_user_book_data` — re-point/merge everything from a book
  that is about to be deleted (a duplicate-merge loser) onto the kept book.
* :func:`purge_user_book_data` — delete everything for a book and/or user.

Neither commits; the caller owns the transaction. When adding a new
per-user-book model to ``cps/ub.py``, add it here (the test suite pins the
enumeration against the model registry).
"""

import os

from . import logger, ub
from .services import event_hooks

log = logger.create()


def _newer(a, b):
    """True if datetime ``a`` is strictly newer than ``b``. Tolerates None and
    the naive/aware mix SQLite round-trips produce (columns are stored
    naive; fresh ORM defaults are timezone-aware)."""
    if a is None:
        return False
    if b is None:
        return True
    if (a.tzinfo is None) != (b.tzinfo is None):
        a = a.replace(tzinfo=None)
        b = b.replace(tzinfo=None)
    return a > b


def _annotation_is_newer(candidate, current):
    """Whether ``candidate`` is the newer coherent annotation version.

    Server and client clocks both record accepted edits, so the newest
    available clock on each row is authoritative.  Revisions break equal or
    absent-clock ties.  A complete tie returns False, deterministically
    retaining ``current`` (the row already attached to the destination book).
    """
    candidate_modified = None
    current_modified = None
    for timestamp in (candidate.server_modified_at,
                      candidate.client_modified_at):
        if _newer(timestamp, candidate_modified):
            candidate_modified = timestamp
    for timestamp in (current.server_modified_at,
                      current.client_modified_at):
        if _newer(timestamp, current_modified):
            current_modified = timestamp

    if _newer(candidate_modified, current_modified):
        return True
    if _newer(current_modified, candidate_modified):
        return False
    return (candidate.content_revision or 0) > (current.content_revision or 0)


def _annotation_children():
    """``(model, column)`` for annotation children with no ORM cascade.

    SQLite FK cascades are off, and annotation ids are not AUTOINCREMENT, so
    a child left behind attaches itself to whichever annotation next reuses
    the id (device delivery state, a retired assignment, an undo journal).
    """
    return (
        (ub.AnnotationDeviceState, ub.AnnotationDeviceState.annotation_id),
        (ub.DeviceRetiredAssignment, ub.DeviceRetiredAssignment.annotation_id),
        (ub.AnnotationContentIdMigration,
         ub.AnnotationContentIdMigration.annotation_row_id),
        # Holds the verbatim clipping text of a CrossPoint reader.
        (ub.CrossPointClipping, ub.CrossPointClipping.annotation_id),
    )


def _delete_annotation(session, annotation):
    """Delete an annotation and children SQLite will not cascade itself."""
    session.query(ub.AnnotationSyncTarget).filter(
        ub.AnnotationSyncTarget.annotation_id == annotation.id,
    ).delete(synchronize_session=False)
    for model, column in _annotation_children():
        session.query(model).filter(column == annotation.id).delete(
            synchronize_session=False)
    session.delete(annotation)

# Models tied to a user and book handled by this module, with merge semantics
# for migrate. BookShelf has no user_id (shelf-scoped), the Kobo entitlement
# ledgers resolve user scope through Device, and KoboBookmark/KoboStatistics/
# AnnotationSyncTarget are children reached through their parents; all are
# still handled below.
PER_USER_BOOK_MODELS = (
    "Annotation",            # + sync-target, device-state, retired-assignment,
                             #   content-id journal, materialization and
                             #   CrossPoint clipping children
    "CrossPointStat",
    "Bookmark",
    "ReadBook",
    "KoboReadingState",      # + KoboBookmark/KoboStatistics children
    "KoboAnnotationBackup",  # + on-disk .json.gz snapshots
    "Downloads",
    "ArchivedBook",
    "BookShelf",             # shelf-scoped, no user_id column
    "KoboSyncedBooks",
    "UserHiddenBook",
    "BookCoverPreview",
    "UserLibraryBook",
    "UserLibraryRuleMatch",  # dropped on merge: the kept book is matched afresh
    "BookReview",
    "BookRating",
)
# These ledgers are user-scoped through Device rather than a user_id column.
# Keep the device-scoped registry extension separate from the flat-model tuple
# so independently added flat per-user models merge without competing for the
# tuple's final insertion point.
PER_USER_BOOK_MODELS += (
    "KoboDeviceBookEntitlement",
    "KoboDeviceBookRemoval",
    "DeviceBookDelivery",
    "DeviceReadingPosition",
    "KoboPlaceEchoGuard",     # invalidated on merge: bound to one book's file
)


def migrate_user_book_data(from_book_id, to_book_id, session=None):
    """Move all per-user-book rows from ``from_book_id`` to ``to_book_id``.

    Used by the duplicate merge before the losing book is deleted, so the
    user's annotations, reading progress, shelf membership etc. survive on
    the kept copy. Where the kept book already has a row for the same user
    (UNIQUE constraints on most of these tables), the two are merged rather
    than blindly re-pointed. Does not commit.
    """
    session = session if session is not None else ub.session
    if from_book_id != to_book_id:
        with event_hooks.quiet(session):  # nobody finished or rated a book here
            _migrate_user_book_data(from_book_id, to_book_id, session)


def _migrate_user_book_data(from_book_id, to_book_id, session):
    session.query(ub.CrossPointStat).filter_by(book_id=from_book_id).update(
        {ub.CrossPointStat.book_id: to_book_id}, synchronize_session=False)
    # An inexact-delivery guard names a Location in one book's file. Merging
    # reading graphs cannot preserve that proof; the next delivery re-arms it.
    session.query(ub.KoboPlaceEchoGuard).filter(
        ub.KoboPlaceEchoGuard.book_id.in_((from_book_id, to_book_id)),
    ).delete(synchronize_session=False)

    # Annotations: re-point, but a user may already have the same
    # annotation_id on the kept book (e.g. the device synced both copies).
    # Keep the newer coherent row; field-level synthesis could combine content,
    # anchors and lifecycle metadata into a version no client ever authored.
    for ann in session.query(ub.Annotation).filter(
            ub.Annotation.book_id == from_book_id).all():
        clash = session.query(ub.Annotation).filter(
            ub.Annotation.user_id == ann.user_id,
            ub.Annotation.annotation_id == ann.annotation_id,
            ub.Annotation.book_id == to_book_id).first()
        if clash is not None:
            if _annotation_is_newer(ann, clash):
                _delete_annotation(session, clash)
                session.flush()  # clear the UNIQUE slot before re-pointing
                ann.book_id = to_book_id
            else:
                _delete_annotation(session, ann)
        else:
            ann.book_id = to_book_id
    session.flush()

    # A score and its clear are coherent choices. Latest wins; on an exact
    # clock tie keep the destination, preserving a deterministic merge.
    for rating in session.query(ub.BookRating).filter(
            ub.BookRating.book_id == from_book_id).all():
        existing = session.query(ub.BookRating).filter(
            ub.BookRating.user_id == rating.user_id,
            ub.BookRating.book_id == to_book_id).first()
        if existing is None:
            rating.book_id = to_book_id
        else:
            if _newer(rating.updated_at, existing.updated_at):
                existing.rating = rating.rating
                existing.updated_at = rating.updated_at
            session.delete(rating)
    session.flush()

    # Private book reviews are authored text. If both copies have a note for
    # the same user, retain both (destination first) instead of discarding
    # either one; exact duplicate text is kept once. Merged text can exceed
    # the normal API write limit, but remains readable and intact.
    for review in session.query(ub.BookReview).filter(
            ub.BookReview.book_id == from_book_id).all():
        existing = session.query(ub.BookReview).filter(
            ub.BookReview.user_id == review.user_id,
            ub.BookReview.book_id == to_book_id).first()
        if existing is None:
            review.book_id = to_book_id
            continue
        if existing.text != review.text:
            if not existing.text:
                existing.text = review.text
            elif review.text:
                existing.text = existing.text + "\n\n" + review.text
        if _newer(review.updated_at, existing.updated_at):
            existing.updated_at = review.updated_at
        if _newer(existing.created_at, review.created_at):
            # _newer is strict, so swap only when the losing row is older.
            if review.created_at is not None:
                existing.created_at = review.created_at
        session.delete(review)
    session.flush()

    # Kobo reading state: UNIQUE(user_id, book_id). If both books have a
    # state for the same user, the most recently modified one wins; ORM
    # deletes so the bookmark/statistics children follow.
    for state in session.query(ub.KoboReadingState).filter(
            ub.KoboReadingState.book_id == from_book_id).all():
        existing = session.query(ub.KoboReadingState).filter(
            ub.KoboReadingState.user_id == state.user_id,
            ub.KoboReadingState.book_id == to_book_id).first()
        if existing is None:
            state.book_id = to_book_id
        elif _newer(state.last_modified, existing.last_modified):
            session.delete(existing)
            session.flush()  # clear the UNIQUE slot before re-pointing
            state.book_id = to_book_id
        else:
            session.delete(state)
    session.flush()

    # ReadBook: keep the further-along legacy state. A paused classification
    # is a user's explicit choice rather than a progress rank, so when either
    # copy has one, preserve the newer classification instead.
    # Bulk delete (no ORM cascade) — the loser's
    # KoboReadingState was already merged above.
    _READ_RANK = {ub.ReadBook.STATUS_UNREAD: 0,
                  ub.ReadBook.STATUS_IN_PROGRESS: 1,
                  ub.ReadBook.STATUS_FINISHED: 2}
    for rb in session.query(ub.ReadBook).filter(
            ub.ReadBook.book_id == from_book_id).all():
        existing = session.query(ub.ReadBook).filter(
            ub.ReadBook.user_id == rb.user_id,
            ub.ReadBook.book_id == to_book_id).first()
        if existing is None:
            moved_values = {ub.ReadBook.book_id: to_book_id}
            if rb.read_status in (ub.ReadBook.STATUS_DID_NOT_FINISH,
                                   ub.ReadBook.STATUS_ON_HOLD):
                moved_values[ub.ReadBook.last_modified] = rb.last_modified
            session.query(ub.ReadBook).filter(ub.ReadBook.id == rb.id).update(
                moved_values, synchronize_session=False)
        else:
            paused = (ub.ReadBook.STATUS_DID_NOT_FINISH, ub.ReadBook.STATUS_ON_HOLD)
            has_paused = rb.read_status in paused or existing.read_status in paused
            chosen_clock = existing.last_modified
            if has_paused:
                replace_status = _newer(rb.read_status_choice_at, existing.read_status_choice_at)
                if (not replace_status
                        and not _newer(existing.read_status_choice_at, rb.read_status_choice_at)
                        and rb.read_status in paused and existing.read_status not in paused):
                    replace_status = True  # A tied/unknown clock cannot imply resume intent.
            else:
                replace_status = (_READ_RANK.get(rb.read_status, 0)
                                  > _READ_RANK.get(existing.read_status, 0))
            if replace_status:
                existing.read_status = rb.read_status
                existing.read_finished_at = (
                    (rb.read_finished_at or rb.last_modified)
                    if rb.read_status == ub.ReadBook.STATUS_FINISHED else None)
                if has_paused:
                    chosen_clock = rb.last_modified
                    existing.read_status_choice_at = rb.read_status_choice_at
            elif (existing.read_status == rb.read_status == ub.ReadBook.STATUS_FINISHED
                    and _newer(rb.read_finished_at, existing.read_finished_at)):
                existing.read_finished_at = rb.read_finished_at
            if not has_paused and _newer(rb.read_status_choice_at, existing.read_status_choice_at):
                existing.read_status_choice_at = rb.read_status_choice_at
            existing.times_started_reading = \
                (existing.times_started_reading or 0) + (rb.times_started_reading or 0)
            if _newer(rb.last_time_started_reading, existing.last_time_started_reading):
                existing.last_time_started_reading = rb.last_time_started_reading
            if has_paused:
                # Summing counters is not a new reading-state choice. Supply
                # even an unchanged winner's clock to defeat onupdate=now.
                from sqlalchemy.orm.attributes import flag_modified
                existing.last_modified = chosen_clock
                flag_modified(existing, "last_modified")
            session.query(ub.ReadBook).filter(ub.ReadBook.id == rb.id).delete(
                synchronize_session=False)
    session.flush()

    # Bookmark (reader position, per user+format): keep the kept book's own
    # position where one exists.
    for bm in session.query(ub.Bookmark).filter(
            ub.Bookmark.book_id == from_book_id).all():
        clash = session.query(ub.Bookmark).filter(
            ub.Bookmark.user_id == bm.user_id,
            ub.Bookmark.book_id == to_book_id,
            ub.Bookmark.format == bm.format).first()
        if clash is not None:
            session.delete(bm)
        else:
            bm.book_id = to_book_id
    for model in (ub.PageBookmark, ub.CrossPointBookmark):
        session.query(model).filter(model.book_id == from_book_id).update(
            {model.book_id: to_book_id}, synchronize_session=False)

    # Shelf membership: re-point unless the kept book is already on that
    # shelf (keeps the existing position there).
    for link in session.query(ub.BookShelf).filter(
            ub.BookShelf.book_id == from_book_id).all():
        clash = session.query(ub.BookShelf).filter(
            ub.BookShelf.book_id == to_book_id,
            ub.BookShelf.shelf == link.shelf).first()
        if clash is not None:
            session.delete(link)
        else:
            link.book_id = to_book_id

    # Simple UNIQUE(user, book) flags: keep the kept book's row on clash.
    for model in (ub.ArchivedBook, ub.Downloads, ub.UserHiddenBook,
                  ub.BookCoverPreview, ub.UserLibraryBook):
        for row in session.query(model).filter(model.book_id == from_book_id).all():
            clash = session.query(model).filter(
                model.user_id == row.user_id,
                model.book_id == to_book_id).first()
            if clash is not None:
                session.delete(row)
            else:
                row.book_id = to_book_id
    # Moved, it would say the kept book had matched, and the rule would take that
    # book out of My Library again.
    session.query(ub.UserLibraryRuleMatch).filter(
        ub.UserLibraryRuleMatch.book_id == from_book_id).delete(synchronize_session=False)
    session.flush()

    # Annotation backup snapshots index: re-point so retention keeps
    # managing them; the gzip files referenced by file_path stay valid.
    session.query(ub.KoboAnnotationBackup).filter(
        ub.KoboAnnotationBackup.book_id == from_book_id).update(
        {ub.KoboAnnotationBackup.book_id: to_book_id}, synchronize_session=False)

    # KoboSyncedBooks is a legacy flat (user, book) marker: it says the book
    # was offered to at least one Kobo for this user, not which device still
    # has it. The kept book is a different file, so neither this marker nor the
    # newer per-device payload ledger may migrate; let the next sync deliver it.
    session.query(ub.KoboSyncedBooks).filter(
        ub.KoboSyncedBooks.book_id == from_book_id).delete(synchronize_session=False)
    session.query(ub.KoboDeviceBookEntitlement).filter(
        ub.KoboDeviceBookEntitlement.book_id == from_book_id,
    ).delete(synchronize_session=False)
    session.query(ub.KoboDeviceBookRemoval).filter(
        ub.KoboDeviceBookRemoval.book_id == from_book_id,
    ).delete(synchronize_session=False)
    # A pending response embeds immutable metadata and confirmation ids for the
    # losing book. Invalidate the bounded page rather than promoting stale ids.
    session.query(ub.KoboDevicePendingSyncPage).delete(
        synchronize_session=False,
    )

    # Per-device reading positions survive duplicate merges. A device may
    # already have observations for both copies, so keep the greater client
    # clock and use progress as the deterministic equal-clock tie-break. The
    # rehydrate latch is request state rather than position content: OR it
    # across the pair so resolving a duplicate cannot silently consume a
    # pending device repair.
    for position in session.query(ub.DeviceReadingPosition).filter(
            ub.DeviceReadingPosition.book_id == from_book_id).all():
        clash = session.query(ub.DeviceReadingPosition).filter(
            ub.DeviceReadingPosition.device_id == position.device_id,
            ub.DeviceReadingPosition.book_id == to_book_id,
        ).first()
        if clash is None:
            position.book_id = to_book_id
            continue
        keep_source = _newer(
            position.client_modified_at, clash.client_modified_at,
        )
        if not keep_source and not _newer(
                clash.client_modified_at, position.client_modified_at):
            keep_source = (
                position.progress_percent
                if position.progress_percent is not None else float("-inf")
            ) > (
                clash.progress_percent
                if clash.progress_percent is not None else float("-inf")
            )
        pending_rehydrate = bool(
            position.rehydrate_needed or clash.rehydrate_needed,
        )
        if keep_source:
            position.rehydrate_needed = pending_rehydrate
            session.delete(clash)
            session.flush()
            position.book_id = to_book_id
        else:
            clash.rehydrate_needed = pending_rehydrate
            session.delete(position)

    # Wanted-book rows are per physical device. Preserve an outstanding claim
    # when its source book is merged into the kept copy; if that device already
    # has a destination row, its direct request wins and the duplicate is
    # discarded. Inventory remains an observation, but its resolved library
    # match must follow the merge so a recycled numeric id cannot suppress a
    # future unrelated delivery.
    for delivery in session.query(ub.DeviceBookDelivery).filter(
            ub.DeviceBookDelivery.book_id == from_book_id).all():
        clash = session.query(ub.DeviceBookDelivery).filter(
            ub.DeviceBookDelivery.device_id == delivery.device_id,
            ub.DeviceBookDelivery.book_id == to_book_id,
        ).first()
        if clash is not None:
            session.delete(delivery)
        else:
            delivery.book_id = to_book_id
    session.query(ub.DeviceInventoryItem).filter(
        ub.DeviceInventoryItem.book_id == from_book_id,
    ).update(
        {ub.DeviceInventoryItem.book_id: to_book_id}, synchronize_session=False,
    )

    session.flush()
    log.info("[user-book-data] migrated per-user data from book %s to book %s",
             from_book_id, to_book_id)


def purge_user_book_data(book_id=None, user_id=None, session=None,
                         remove_backup_files=True):
    """Delete every per-user-book row matching ``book_id`` and/or ``user_id``.

    With only ``book_id``: a book is being deleted (every user's rows go).
    With only ``user_id``: a user is being deleted (their rows for every
    book go, including on-disk annotation-backup files — PII).
    With neither: the Calibre database was swapped out; everything goes.

    ``remove_backup_files=False`` leaves the annotation-backup index rows
    and their gzip snapshots in place (the recovery path for an accidental
    book delete — retention keeps managing them). Does not commit.
    """
    session = session if session is not None else ub.session

    def _scoped(query, model):
        if book_id is not None:
            query = query.filter(model.book_id == book_id)
        if user_id is not None:
            query = query.filter(model.user_id == user_id)
        return query

    _scoped(session.query(ub.CrossPointStat), ub.CrossPointStat).delete(synchronize_session=False)

    # Annotations: delete all children first (bulk deletes bypass ORM cascade,
    # and SQLite FK enforcement can't be relied on). Raw materializations can
    # contain verbatim annotation text and must leave before ids can recycle.
    ann_ids = _scoped(session.query(ub.Annotation.id), ub.Annotation)
    session.query(ub.KoboAnnotationMaterialization).filter(
        ub.KoboAnnotationMaterialization.annotation_id.in_(
            ann_ids.scalar_subquery())).delete(synchronize_session=False)
    session.query(ub.AnnotationSyncTarget).filter(
        ub.AnnotationSyncTarget.annotation_id.in_(
            ann_ids.scalar_subquery())).delete(synchronize_session=False)
    for model, column in _annotation_children():
        session.query(model).filter(
            column.in_(ann_ids.scalar_subquery())).delete(
            synchronize_session=False)
    _scoped(session.query(ub.Annotation), ub.Annotation).delete(
        synchronize_session=False)

    # Stage 0 book authority and immutable seed/page evidence all belong to
    # the same user/book scope. Children go first because their compressed
    # payloads may contain annotation data and FK cascades are not active.
    book_state_ids = _scoped(
        session.query(ub.KoboAnnotationBookState.id),
        ub.KoboAnnotationBookState,
    )
    capture_ids = session.query(ub.KoboAnnotationSeedCapture.id).filter(
        ub.KoboAnnotationSeedCapture.book_state_id.in_(
            book_state_ids.scalar_subquery())
    )
    session.query(ub.KoboAnnotationSeedRowBaseline).filter(
        ub.KoboAnnotationSeedRowBaseline.seed_capture_id.in_(
            capture_ids.scalar_subquery())
    ).delete(synchronize_session=False)
    session.query(ub.KoboAnnotationSeedCapturePage).filter(
        ub.KoboAnnotationSeedCapturePage.seed_capture_id.in_(
            capture_ids.scalar_subquery())
    ).delete(synchronize_session=False)
    snapshot_ids = session.query(ub.KoboAnnotationPageSnapshot.snapshot_id).filter(
        ub.KoboAnnotationPageSnapshot.book_state_id.in_(
            book_state_ids.scalar_subquery())
    )
    session.query(ub.KoboAnnotationPageCursor).filter(
        ub.KoboAnnotationPageCursor.snapshot_id.in_(
            snapshot_ids.scalar_subquery())
    ).delete(synchronize_session=False)
    for child in (
        ub.KoboDeviceBookAnnotationState,
        ub.KoboAnnotationSeedCapture,
        ub.KoboAnnotationPageSnapshot,
    ):
        session.query(child).filter(
            child.book_state_id.in_(book_state_ids.scalar_subquery())
        ).delete(synchronize_session=False)
    _scoped(
        session.query(ub.KoboAnnotationBookState), ub.KoboAnnotationBookState,
    ).delete(synchronize_session=False)
    # This durable guard is intentionally removed only by a complete privacy
    # or book purge; deleting mutable authority state alone retains it.
    _scoped(
        session.query(ub.KoboOpaqueContentPresentGuard),
        ub.KoboOpaqueContentPresentGuard,
    ).delete(synchronize_session=False)

    # Kobo reading state + children.
    krs_ids = _scoped(session.query(ub.KoboReadingState.id), ub.KoboReadingState)
    for child in (ub.KoboBookmark, ub.KoboStatistics):
        session.query(child).filter(
            child.kobo_reading_state_id.in_(
                krs_ids.scalar_subquery())).delete(synchronize_session=False)
    _scoped(session.query(ub.KoboReadingState), ub.KoboReadingState).delete(
        synchronize_session=False)

    for model in (ub.Bookmark, ub.PageBookmark, ub.CrossPointBookmark, ub.ReadBook, ub.ArchivedBook, ub.Downloads,
                  ub.KoboSyncedBooks, ub.UserHiddenBook, ub.BookCoverPreview,
                  ub.UserLibraryBook, ub.UserLibraryRuleMatch, ub.BookReview, ub.BookRating):
        _scoped(session.query(model), model).delete(synchronize_session=False)

    # Per-device entitlement state has no user_id of its own.  Scope a user
    # purge through Device, while a book/full purge can filter directly.
    entitlement_state = session.query(ub.KoboDeviceBookEntitlement)
    if book_id is not None:
        entitlement_state = entitlement_state.filter(
            ub.KoboDeviceBookEntitlement.book_id == book_id)
    if user_id is not None:
        device_ids = session.query(ub.Device.id).filter(
            ub.Device.user_id == user_id).scalar_subquery()
        entitlement_state = entitlement_state.filter(
            ub.KoboDeviceBookEntitlement.device_id.in_(device_ids))
    entitlement_state.delete(synchronize_session=False)

    # Pending pages are deliberately opaque exact-response snapshots. A
    # book/user purge cannot surgically edit one without breaking retry
    # identity, so invalidate every page in the affected device scope.
    pending_state = session.query(ub.KoboDevicePendingSyncPage)
    if user_id is not None:
        device_ids = session.query(ub.Device.id).filter(
            ub.Device.user_id == user_id,
        ).scalar_subquery()
        pending_state = pending_state.filter(
            ub.KoboDevicePendingSyncPage.device_id.in_(device_ids),
        )
    pending_state.delete(synchronize_session=False)

    for model in (ub.DeviceReadingPosition, ub.KoboDeviceBookRemoval, ub.KoboPlaceEchoGuard,
                  ub.KOReaderSentCopy):
        position_state = session.query(model)
        if book_id is not None:
            position_state = position_state.filter(model.book_id == book_id)
        if user_id is not None:
            device_ids = session.query(ub.Device.id).filter(
                ub.Device.user_id == user_id).scalar_subquery()
            position_state = position_state.filter(model.device_id.in_(device_ids))
        position_state.delete(synchronize_session=False)

    # Pull-delivery rows are scoped through Device, just like the Kobo
    # entitlement ledger. A removed metadata book can never satisfy a queued
    # download. Inventory rows themselves are historical observations, so a
    # book/database purge clears only their cross-database match instead of
    # deleting evidence that the bytes remain on the reader.
    delivery_state = session.query(ub.DeviceBookDelivery)
    if book_id is not None:
        delivery_state = delivery_state.filter(
            ub.DeviceBookDelivery.book_id == book_id)
    if user_id is not None:
        device_ids = session.query(ub.Device.id).filter(
            ub.Device.user_id == user_id).scalar_subquery()
        delivery_state = delivery_state.filter(
            ub.DeviceBookDelivery.device_id.in_(device_ids))
    delivery_state.delete(synchronize_session=False)

    if user_id is None:
        inventory_matches = session.query(ub.DeviceInventoryItem)
        if book_id is not None:
            inventory_matches = inventory_matches.filter(
                ub.DeviceInventoryItem.book_id == book_id)
        inventory_matches.update(
            {ub.DeviceInventoryItem.book_id: None}, synchronize_session=False,
        )

    # Hard-delete replay state and the one-time upgrade marker are scoped to a
    # device rather than a current book id. A user/privacy purge or a complete
    # database swap must remove them; a single live-book purge must not erase
    # unrelated deletion history or re-arm migration seeding.
    if user_id is not None or book_id is None:
        deleted_entitlement_state = session.query(
            ub.KoboDeviceDeletedEntitlement,
        )
        entitlement_seed_state = session.query(ub.KoboDeviceEntitlementSeed)
        if user_id is not None:
            device_ids = session.query(ub.Device.id).filter(
                ub.Device.user_id == user_id,
            ).scalar_subquery()
            deleted_entitlement_state = deleted_entitlement_state.filter(
                ub.KoboDeviceDeletedEntitlement.device_id.in_(device_ids),
            )
            entitlement_seed_state = entitlement_seed_state.filter(
                ub.KoboDeviceEntitlementSeed.device_id.in_(device_ids),
            )
        deleted_entitlement_state.delete(synchronize_session=False)
        entitlement_seed_state.delete(synchronize_session=False)

    # BookShelf has no user_id — shelf membership is shelf-scoped, and the
    # user-delete path removes the user's shelves (with their links)
    # separately. Only book-scoped (and full) purges touch it.
    if user_id is None:
        query = session.query(ub.BookShelf)
        if book_id is not None:
            query = query.filter(ub.BookShelf.book_id == book_id)
        query.delete(synchronize_session=False)

    if remove_backup_files:
        backups = _scoped(session.query(ub.KoboAnnotationBackup),
                          ub.KoboAnnotationBackup).all()
        for row in backups:
            try:
                if row.file_path and os.path.isfile(row.file_path):
                    os.remove(row.file_path)
            except OSError as e:
                log.warning("[user-book-data] could not remove annotation "
                            "backup %s: %s", row.file_path, e)
            session.delete(row)

    session.flush()
    log.info("[user-book-data] purged per-user data (book_id=%s, user_id=%s)",
             book_id, user_id)
