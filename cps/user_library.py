# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-user membership over the one global Calibre library (#1939)."""

from contextlib import contextmanager
from dataclasses import dataclass
import os
import threading
import time
from weakref import WeakKeyDictionary
from datetime import datetime, timezone
import json as _json

from sqlalchemy import delete, exists, false, func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import calibre_db, constants, db, logger, ub

log = logger.create()

SEED_CHUNK_SIZE = 500


class UserLibraryError(Exception):
    """A user-visible membership validation failure."""


class UserLibraryBusy(UserLibraryError):
    """Another administrator owns the resumable introduction operation."""


class UserLibraryBookNotFound(UserLibraryError):
    """The requested book is absent from the target's visible global set."""


@dataclass(frozen=True)
class MembershipMutationResult:
    """Database-observed outcome of one membership mutation."""

    changed: bool
    affected_shelves: tuple = ()


def _session(session=None):
    return session or ub.session


def invalidate_request_cache(user_id=None):
    """Drop common_filters' request cache after a membership mutation."""
    try:
        from flask import g, has_request_context
        if not has_request_context():
            return
        cache = getattr(g, "_user_library_filter_cache", None)
        if cache is None:
            return
        if user_id is None:
            cache.clear()
        else:
            cache.pop(int(user_id), None)
    except RuntimeError:
        pass


def mark_response_user_specific():
    """Make the app-wide response hook emit private cache semantics."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            g._common_filters_user_specific = True
    except RuntimeError:
        pass


def mode_for_user(user):
    """Return the named mode, including for legacy/minimal user objects."""
    mode_getter = getattr(user, "library_mode", None)
    if callable(mode_getter):
        return mode_getter()
    return (
        constants.LIBRARY_MODE_PERSONAL
        if bool(getattr(user, "has_own_library", False))
        else constants.LIBRARY_MODE_MONOLIBRARY
    )


def mode_payload(user):
    """Stable named-mode contract shared by self-service and admin APIs."""
    may_see_whole_archive = bool(
        getattr(user, "role_browse_global", lambda: False)()
    )
    return {
        "library_mode": mode_for_user(user),
        # ROLE_BROWSE_GLOBAL is deliberately the one capability behind both
        # whole-archive discovery and self-service mode switching. Without it,
        # an administrator manages this account's mode.
        "can_switch_library_mode": may_see_whole_archive,
        "library_mode_managed": not may_see_whole_archive,
        "my_library_seeded": bool(
            getattr(user, "user_library_seeded", False)
        ),
        "auto_add_new_books": auto_adds_new_books(user),
        "library_rule": bool(getattr(user, "library_rule", None)),
        "show_my_library_intro": (
            not bool(getattr(user, "is_anonymous", False))
            and not bool(getattr(user, "my_library_intro_dismissed", False))
        ),
    }


def membership_count(user_id, session=None):
    app_session = _session(session)
    return (app_session.query(ub.UserLibraryBook)
            .filter(ub.UserLibraryBook.user_id == int(user_id)).count())


def contains_book(user, book_id, session=None):
    """Whether ``book_id`` is in ``user``'s own library.

    A monolibrary account holds the whole library. A personal-library account
    holds only its own rows, so a book it reaches through a public shelf is
    not contained, and neither is any book for a guest session.
    """
    if mode_for_user(user) != constants.LIBRARY_MODE_PERSONAL:
        return True
    if (not getattr(user, "is_authenticated", False)
            or getattr(user, "is_anonymous", False)):
        return False
    return (_session(session).query(ub.UserLibraryBook.id)
            .filter(ub.UserLibraryBook.user_id == int(user.id),
                    ub.UserLibraryBook.book_id == int(book_id))
            .first() is not None)


def auto_adds_new_books(user):
    """Whether every new book joins this account's My Library (#2791)."""
    return getattr(user, "library_auto_add_after", None) is not None


def _highest_book_id(cdb=None):
    return int((cdb or calibre_db).session.query(func.max(db.Books.id)).scalar() or 0)


def set_auto_add(user, enabled, *, cdb=None):
    """Turn the option on from now, or off. The caller commits."""
    if bool(enabled) != auto_adds_new_books(user):
        user.library_auto_add_after = _highest_book_id(cdb) if enabled else None
    if enabled:
        end_rule(user)


def end_rule(user):
    """Stop filling My Library by a rule; its books stay. The caller commits."""
    user.library_rule = None


# One at a time: two requests that both read the matches of a moment ago would
# bring back a book its owner took out in between.
_rule_lock = threading.Lock()
# What the library file and the rule were when each account's rule was last
# followed, and when that was.
_rules_followed = {}
RULE_RECHECK_SECONDS = 600   # "in the past 30 days" and reading status change without a new file
RULE_QUIET_SECONDS = 10      # an import writes the book first and its folder's values a moment later


def _ids(query):
    return {book_id for (book_id,) in query}


def _rule_changes(user_id, rule, *, app_session, cdb):
    """``(matching, newly matching, no longer matching, to add, to take out)`` as sets
    of book ids, or None when the rule can't be used, for example because its column
    was deleted. A book the library file doesn't hold just now hasn't changed."""
    from . import magic_shelf
    predicate = magic_shelf.build_strict_query(rule["rules"], user_id=user_id)
    if predicate is None:
        return None
    books = _ids(cdb.session.query(db.Books.id))
    matching = _ids(cdb.session.query(db.Books.id).filter(predicate))
    before = _ids(app_session.query(ub.UserLibraryRuleMatch.book_id)
                  .filter(ub.UserLibraryRuleMatch.user_id == user_id))
    chosen = _ids(app_session.query(ub.UserLibraryBook.book_id)
                  .filter(ub.UserLibraryBook.user_id == user_id))
    fresh, ended = matching - before, (before - matching) & books
    return matching, fresh, ended, fresh - chosen, ended & chosen if rule.get("removes") else set()


def _in_chunks(book_ids):
    book_ids = sorted(book_ids)
    for start in range(0, len(book_ids), SEED_CHUNK_SIZE):
        yield book_ids[start:start + SEED_CHUNK_SIZE]


def _follow_rule(user_id, rule, *, app_session, cdb):
    """Bring one account's My Library in line with its rule. The caller commits."""
    changes = _rule_changes(user_id, rule, app_session=app_session, cdb=cdb)
    if changes is None:
        log.warning("The My Library rule of account %s can't be used; its library stays as it is", user_id)
        return False
    _matching, fresh, ended, joining, leaving = changes
    now = datetime.now(timezone.utc)
    for chunk in _in_chunks(joining):
        app_session.execute(
            sqlite_insert(ub.UserLibraryBook)
            .values([{"user_id": user_id, "book_id": book_id, "added_at": now} for book_id in chunk])
            .on_conflict_do_nothing(index_elements=["user_id", "book_id"]))
    own_shelves = [shelf_id for (shelf_id,) in app_session.query(ub.Shelf.id).filter(
        ub.Shelf.user_id == user_id)] if leaving else []
    for chunk in _in_chunks(leaving):  # what remove_book() does for one book
        app_session.query(ub.UserLibraryBook).filter(
            ub.UserLibraryBook.user_id == user_id,
            ub.UserLibraryBook.book_id.in_(chunk)).delete(synchronize_session=False)
        app_session.query(ub.BookShelf).filter(
            ub.BookShelf.shelf.in_(own_shelves),
            ub.BookShelf.book_id.in_(chunk)).delete(synchronize_session=False)
    for chunk in _in_chunks(ended):
        app_session.query(ub.UserLibraryRuleMatch).filter(
            ub.UserLibraryRuleMatch.user_id == user_id,
            ub.UserLibraryRuleMatch.book_id.in_(chunk)).delete(synchronize_session=False)
    for chunk in _in_chunks(fresh):
        app_session.execute(ub.UserLibraryRuleMatch.__table__.insert(),
                            [{"user_id": user_id, "book_id": book_id} for book_id in chunk])
    return True


def follow_rules(*, app_session=None, cdb=None, after_import=False):
    """Fill the libraries that follow a rule (#3271).

    Cheap to call for every request: a rule is only looked at when the library
    file changed, and only once that has been quiet for a moment.
    """
    from . import magic_shelf
    app_session = _session(app_session)
    cdb = cdb or calibre_db
    rules = (app_session.query(ub.User.id, ub.User.library_rule)
             .filter(ub.User.has_own_library.is_(True), ub.User.library_rule.isnot(None)).all())
    if not rules or not _rule_lock.acquire(blocking=after_import):
        return
    try:
        signature = magic_shelf._file_signature(getattr(cdb, "_metadata_db_path", None))
        if signature and not after_import:
            written = max(part[3] for part in signature if part) / 1e9  # the file or its WAL
            if 0 <= time.time() - written < RULE_QUIET_SECONDS:
                return
        for user_id, rule in rules:
            seen = _rules_followed.get(user_id)
            if (seen and signature and seen[:2] == (signature, rule)
                    and time.monotonic() - seen[2] < RULE_RECHECK_SECONDS):
                continue
            try:
                _follow_rule(user_id, rule, app_session=app_session, cdb=cdb)
                app_session.commit()
                invalidate_request_cache(user_id)
            except Exception:
                log.warning("Could not follow the My Library rule of account %s", user_id, exc_info=True)
                app_session.rollback()
            # A rule that fails is tried again when the library changes, not on every page.
            _rules_followed[user_id] = (signature, rule, time.monotonic())
    finally:
        _rule_lock.release()


def set_rule(user, rule, *, app_session=None, cdb=None):
    """Fill My Library by ``rule`` from now on, or stop with None. Commits.

    Turning a rule on adds every book it matches. Changing it keeps what the
    old one knew, so a book taken out by hand stays out. Stopping leaves the
    library as it is.
    """
    app_session = _session(app_session)
    with _rule_lock:
        if not user.library_rule or not rule:  # a rule starts knowing nothing
            app_session.query(ub.UserLibraryRuleMatch).filter(
                ub.UserLibraryRuleMatch.user_id == user.id).delete(synchronize_session=False)
        user.library_rule = rule
        if rule:
            user.library_auto_add_after = None
            app_session.flush()
            if not _follow_rule(user.id, rule, app_session=app_session, cdb=cdb or calibre_db):
                app_session.rollback()
                raise UserLibraryError("This rule can't be used.")
        app_session.commit()
        _rules_followed.pop(user.id, None)
    invalidate_request_cache(user.id)


def rule_value(rules, *, cdb=None):
    """``(field, value)`` when a rule is only "this column is that value", for a column
    that holds several values so that other accounts' values can stay; else None (#3330)."""
    only = rules["rules"][0] if len(rules.get("rules") or ()) == 1 else {}
    field, value = str(only.get("id")), only.get("value")
    if (only.get("operator") != "equal" or not isinstance(value, str)
            or not value.strip() or "," in value or "|" in value):
        return None
    if field.startswith("custom_column_"):
        column = (cdb or calibre_db).session.get(db.CustomColumns, int(field[len("custom_column_"):]))
        if column is None or column.datatype != "text" or not column.is_multiple:
            return None
    elif field != "tag":
        return None
    return field, value.strip()


def _write_rule_value(user, book_id, chosen, *, cdb=None):
    """A book added or taken out by hand gets or loses the rule's value, when the
    account's rule says so (#3330). What the rule itself does writes nothing."""
    rule = getattr(user, "library_rule", None) or {}
    if not rule.get("writes") or not (rule.get("by_admin") or user.role_edit()):
        return
    cdb = cdb or calibre_db
    try:
        from .editbooks import change_book_param
        field, value = rule_value(rule["rules"], cdb=cdb) or (None, None)
        book = cdb.session.get(db.Books, int(book_id)) if field else None
        if book is None:
            return
        values = [tag.name for tag in book.tags] if field == "tag" else [row.value for row in getattr(book, field)]
        others = [other for other in values if other.casefold() != value.casefold()]
        if chosen != (len(others) == len(values)):
            return  # it is there already, or already gone
        change_book_param("tags" if field == "tag" else field,
                          {"pk": book.id, "value": ", ".join([*others, value] if chosen else others)})
    except Exception:
        # The book did join or leave My Library; only the column is behind.
        log.warning("Could not set the My Library value of book %s", book_id, exc_info=True)


def preview_rule(user, rule, *, app_session=None, cdb=None, titles=5):
    """What saving ``rule`` would do, counting only books the account may see."""
    cdb = cdb or calibre_db
    changes = _rule_changes(user.id, rule, app_session=_session(app_session), cdb=cdb)
    if changes is None:
        return None
    visible = dict(cdb.session.query(db.Books.id, db.Books.title).filter(
        cdb.common_filters(allow_show_global=True, user=user)).order_by(db.Books.sort).all())

    def described(ids):
        shown = [title for book_id, title in visible.items() if book_id in ids]
        return {"count": len(shown), "titles": shown[:titles]}
    matching, _fresh, _ended, joining, leaving = changes
    return {"matches": described(matching), "adds": described(joining), "takes_out": described(leaving)}


def add_new_books(*, app_session=None, cdb=None, after_import=False):
    """Add books that arrived since the last call for everyone who asked for it.

    Called after an import and where a person or an e-reader asks for their
    library, so a book added directly in Calibre is picked up too. Books an
    account's restrictions hide are added as well: the restrictions still hide
    them, and a tag or language set after the import then shows the book
    without another step. Never raises, because the page matters more.
    """
    app_session = _session(app_session)
    try:
        follow_rules(app_session=app_session, cdb=cdb, after_import=after_import)
        waiting = (app_session.query(ub.User.id, ub.User.library_auto_add_after)
                   .filter(ub.User.has_own_library.is_(True),
                           ub.User.library_auto_add_after.isnot(None)).all())
        if not waiting:
            return 0
        cdb = cdb or calibre_db
        highest = _highest_book_id(cdb)
        added = 0
        for user_id, after in waiting:
            if after >= highest:
                continue
            book_ids = [book_id for (book_id,) in cdb.session.query(db.Books.id).filter(
                db.Books.id > after, db.Books.id <= highest).order_by(db.Books.id)]
            # Claiming the range first keeps a second caller that read the same
            # state from adding a book its owner has removed in the meantime.
            claimed = (app_session.query(ub.User)
                       .filter(ub.User.id == user_id, ub.User.library_auto_add_after == after)
                       .update({"library_auto_add_after": highest}, synchronize_session=False))
            if claimed:
                now = datetime.now(timezone.utc)
                for start in range(0, len(book_ids), SEED_CHUNK_SIZE):
                    result = app_session.execute(
                        sqlite_insert(ub.UserLibraryBook)
                        .values([{"user_id": user_id, "book_id": book_id, "added_at": now}
                                 for book_id in book_ids[start:start + SEED_CHUNK_SIZE]])
                        .on_conflict_do_nothing(index_elements=["user_id", "book_id"]))
                    added += max(0, result.rowcount or 0)
            app_session.commit()
            invalidate_request_cache(user_id)
        return added
    except Exception:
        log.warning("Could not add new books to My Library; trying again later", exc_info=True)
        try:
            app_session.rollback()
        except Exception:
            # With the settings database itself out of reach, undoing fails too.
            log.warning("Could not undo the unfinished My Library change", exc_info=True)
        return 0


def prepare_user_library_seed(user, *, chunk_size=SEED_CHUNK_SIZE,
                              app_session=None, cdb=None):
    """Idempotently insert every currently visible book in bounded chunks.

    Each chunk is its own app.db transaction. That bounds the BEGIN IMMEDIATE
    write-lock window introduced by the contained-savepoint policy (#1936). It
    deliberately does *not* set the durable seed-once fence: only an accepted
    mode switch may commit ``user_library_seeded`` and ``has_own_library``
    together. A partial or rejected attempt therefore retries safely through
    ON CONFLICT DO NOTHING without claiming the seed completed.
    """
    app_session = _session(app_session)
    cdb = cdb or calibre_db
    chunk_size = max(1, int(chunk_size))

    visible_query = (cdb.session.query(db.Books.id)
                     .filter(cdb.common_filters(
                         allow_show_global=True,
                         allow_show_archived=True,
                         allow_show_hidden=True,
                         user=user,
                     ))
                     .order_by(db.Books.id))
    # common_filters reads hidden/archive state from app.db. Release that read
    # transaction before the first bounded write transaction begins.
    app_session.commit()

    inserted = 0
    chunk = []
    for (book_id,) in visible_query.yield_per(chunk_size):
        chunk.append({
            "user_id": int(user.id),
            "book_id": int(book_id),
            # Initial enable is deliberately a wire no-op. These books were
            # already eligible before personal mode, so they are baseline
            # membership rather than new selection events for Kobo's
            # UserLibraryBook.added_at cursor arm.
            "added_at": datetime.min,
        })
        if len(chunk) >= chunk_size:
            result = app_session.execute(
                sqlite_insert(ub.UserLibraryBook)
                .values(chunk)
                .on_conflict_do_nothing(
                    index_elements=["user_id", "book_id"]
                )
            )
            app_session.commit()
            inserted += max(0, result.rowcount or 0)
            chunk = []
    if chunk:
        result = app_session.execute(
            sqlite_insert(ub.UserLibraryBook)
            .values(chunk)
            .on_conflict_do_nothing(index_elements=["user_id", "book_id"])
        )
        app_session.commit()
        inserted += max(0, result.rowcount or 0)

    invalidate_request_cache(user.id)
    return inserted


def _validate_start_empty(user, desired, *, app_session):
    """Reject an empty start that would strand or strip the account.

    An empty start is an administrator's explicit choice at the moment My
    Library is first enabled, so it is checked against everything the default
    seed exists to protect.
    """
    if not desired:
        raise UserLibraryError(
            "An empty start only applies when switching to My Library."
        )
    if bool(getattr(user, "user_library_seeded", False)):
        raise UserLibraryError(
            "An empty start only applies the first time My Library is "
            "enabled; this account already has its own selection."
        )
    if membership_count(user.id, app_session):
        # An interrupted or rejected seed can leave durable rows before the
        # seed fence is set. Never promise an empty library while keeping them,
        # or delete an existing selection to fulfil that promise.
        raise UserLibraryError(
            "An empty start is unavailable because this account already has "
            "My Library books."
        )
    if not user.role_browse_global():
        # Without the browse role the account cannot add anything itself, so
        # an empty set would leave it with no books at all.
        raise UserLibraryError(
            "Starting My Library empty needs the global-browse role, "
            "otherwise this user would see no books and could not add any."
        )
    already_synced = (_session(app_session).query(ub.KoboSyncedBooks.id)
                      .filter(ub.KoboSyncedBooks.user_id == int(user.id))
                      .first()) is not None
    if already_synced:
        # The same reason the default seed is mandatory: an empty set reads
        # to a Kobo as every book removed at the next sync.
        raise UserLibraryError(
            "This account already syncs books to a Kobo; starting empty "
            "would remove them from the device at the next sync."
        )


def set_library_mode(user, mode, *, app_session=None, cdb=None,
                     chunk_size=SEED_CHUNK_SIZE, seed_rows_prepared=False,
                     commit=True, start_empty=False):
    """Switch modes; commit the seed fence and personal mode atomically.

    ``start_empty`` skips the first-time seed so the account begins with no
    books and adds its own from the global library. It is an administrator
    choice made before the seed fence exists, never a way to clear an
    existing selection.
    """
    app_session = _session(app_session)
    if mode not in constants.LIBRARY_MODES:
        raise UserLibraryError(
            "Library mode must be 'monolibrary' or 'personal_library'."
        )
    desired = mode == constants.LIBRARY_MODE_PERSONAL
    if start_empty:
        _validate_start_empty(user, desired, app_session=app_session)
    if desired and not bool(getattr(user, "user_library_seeded", False)):
        if not seed_rows_prepared and not start_empty:
            prepare_user_library_seed(
                user,
                chunk_size=chunk_size,
                app_session=app_session,
                cdb=cdb,
            )
    if desired and membership_count(user.id, app_session) == 0 \
            and not user.role_browse_global():
        raise UserLibraryError(
            "My Library cannot be enabled with an empty set unless this "
            "user can browse the global library."
        )
    if desired:
        # This fence and the mode are one transaction. Membership rows were
        # committed in bounded, idempotent chunks, but a rejected switch must
        # leave this false so the next attempt cannot skip the seed.
        user.user_library_seeded = True
        if auto_adds_new_books(user) and not bool(user.has_own_library):
            # Switching back restores the selection as it was left; only books
            # that arrive from here on are added.
            user.library_auto_add_after = _highest_book_id(cdb)
    user.has_own_library = desired
    if commit:
        app_session.commit()
    invalidate_request_cache(user.id)
    return mode_for_user(user)


def set_enabled(user, enabled, **kwargs):
    """Compatibility adapter for callers not yet expressed in named modes."""
    mode = (constants.LIBRARY_MODE_PERSONAL if bool(enabled)
            else constants.LIBRARY_MODE_MONOLIBRARY)
    return set_library_mode(user, mode, **kwargs)


def migrate_users_to_personal_library(users, *, app_session=None, cdb=None,
                                      chunk_size=SEED_CHUNK_SIZE):
    """Explicitly seed-once and switch administrator-selected accounts.

    The durable ``user_library_seeded`` fence, rather than membership row
    count, decides whether seeding may run. That preserves a deliberately
    curated empty set and makes retries safe after partial failures.
    """
    app_session = _session(app_session)
    cdb = cdb or calibre_db
    report = []
    for user in users:
        inserted_books = 0
        was_seeded = bool(getattr(user, "user_library_seeded", False))
        previous_mode = mode_for_user(user)
        try:
            if not was_seeded:
                inserted_books = prepare_user_library_seed(
                    user,
                    chunk_size=chunk_size,
                    app_session=app_session,
                    cdb=cdb,
                )
            set_library_mode(
                user,
                constants.LIBRARY_MODE_PERSONAL,
                app_session=app_session,
                cdb=cdb,
                chunk_size=chunk_size,
                seed_rows_prepared=not was_seeded,
            )
            final_membership_count = membership_count(user.id, app_session)
            report.append({
                "user_id": int(user.id),
                "name": user.name,
                "status": (
                    "already_personal"
                    if previous_mode == constants.LIBRARY_MODE_PERSONAL
                    else "switched"
                ),
                # Number in the completed first seed, not merely rows inserted
                # by this attempt after a partial retry.
                "seeded_books": (
                    final_membership_count if not was_seeded else 0
                ),
                "inserted_books": inserted_books,
                "membership_count": final_membership_count,
                "library_mode": mode_for_user(user),
            })
        except Exception as ex:  # report one account without aborting the batch
            app_session.rollback()
            report.append({
                "user_id": int(user.id),
                "name": user.name,
                "status": "error",
                "seeded_books": 0,
                "inserted_books": inserted_books,
                "library_mode": mode_for_user(user),
                "error": str(ex),
            })
    return report


def global_missing_filter(user, *, app_session=None, cdb=None):
    """Metadata-db predicate for global books absent from a personal set."""
    if mode_for_user(user) != constants.LIBRARY_MODE_PERSONAL:
        return false()
    app_session = _session(app_session)
    cdb = cdb or calibre_db
    return db.user_library_membership_filter(
        app_session, cdb.session, user.id, include=False
    )


def dismiss_intro(user, *, app_session=None):
    """Durably and idempotently dismiss the account's introductory card."""
    app_session = _session(app_session)
    user.my_library_intro_dismissed = True
    app_session.commit()
    mark_response_user_specific()


# ── Admin "Try My Library" intro card (server-wide, shared across admins) ────
#
# State lives in the single-row my_library_admin_intro table. The enable action
# snapshots every targeted account's (browse_global, has_own_library) FIRST so
# undo is a true restore; the seeded fence and membership rows are never part
# of the snapshot, so an undone account re-enables later with its selection
# intact and dormant — the same keep-dormant guarantee as a per-user switch.


_memory_intro_locks = WeakKeyDictionary()


@contextmanager
def _intro_operation(app_session):
    """Serialize enable/undo across chunk commits, releasing on process exit.

    A database transaction cannot cover the whole operation: seeding deliberately
    commits bounded chunks so ordinary reading activity can continue. A sibling
    lock file supplies process ownership without a lease that could strand a
    crashed operation or expire underneath a slow, healthy seed.
    """
    from .services import file_lock

    engine = app_session.get_bind()
    database = engine.url.database
    handle = None
    memory_lock = None
    acquired = False
    try:
        if not database or database == ':memory:':
            memory_lock = _memory_intro_locks.setdefault(engine, threading.Lock())
            acquired = memory_lock.acquire(blocking=False)
        else:
            if file_lock.fcntl is None and file_lock.msvcrt is None:
                raise UserLibraryError('This platform cannot safely lock the My Library setup operation.')
            lock_path = os.path.realpath(database) + '.my-library-intro.lock'
            handle = open(lock_path, 'a+b')
            acquired = file_lock.acquire(handle.fileno(), blocking=False)
        if not acquired:
            raise UserLibraryBusy('My Library setup or undo is already running. Please try again when it finishes.')
        # Authentication may already have read through this session. Drop its
        # old snapshot before loading operation state under the exclusive lock.
        app_session.commit()
        app_session.expire_all()
        yield
    finally:
        if acquired:
            if handle is not None:
                file_lock.release(handle.fileno())
            else:
                memory_lock.release()
        if handle is not None:
            handle.close()


def _intro_row(*, app_session=None):
    """Fetch-or-create the shared state; simultaneous first GETs are harmless."""
    app_session = _session(app_session)
    row = app_session.get(ub.MyLibraryAdminIntro, 1)
    if row is None:
        app_session.execute(sqlite_insert(ub.MyLibraryAdminIntro).values(
            id=1, status=ub.MyLibraryAdminIntro.STATUS_NOT_ENABLED,
        ).on_conflict_do_nothing(index_elements=['id']))
        app_session.commit()
        row = app_session.get(ub.MyLibraryAdminIntro, 1)
    return row


def intro_state_payload(*, app_session=None):
    """Stable state, including durable failed/pending accounts after restart."""
    row = _intro_row(app_session=app_session)
    snapshot = _json.loads(row.snapshot_json) if row.snapshot_json else {}
    pending = {
        uid: snap for uid, snap in snapshot.items()
        if row.status == ub.MyLibraryAdminIntro.STATUS_INCOMPLETE
        and not snap.get('complete', False)
    }
    return {
        'status': row.status,
        'dismissed': bool(row.dismissed),
        'snapshot_accounts': len(snapshot),
        'pending_accounts': len(pending),
        'failed_accounts': [
            {'user_id': int(uid), 'name': snap.get('name', uid), 'error': snap['error']}
            for uid, snap in pending.items() if snap.get('error')
        ],
    }


def _non_anonymous_users(app_session):
    return (app_session.query(ub.User)
            .filter(ub.User.role.op('&')(constants.ROLE_ANONYMOUS)
                    != constants.ROLE_ANONYMOUS)
            .order_by(ub.User.id.asc()).all())


def enable_my_library_for_all(*, app_session=None, cdb=None,
                              chunk_size=SEED_CHUNK_SIZE):
    """Start or resume one durable all-account setup with a stable restore point."""
    app_session = _session(app_session)
    with _intro_operation(app_session):
        return _enable_my_library_for_all(app_session, cdb or calibre_db, chunk_size)


def _enable_my_library_for_all(app_session, cdb, chunk_size):
    row = _intro_row(app_session=app_session)
    if row.status == ub.MyLibraryAdminIntro.STATUS_ENABLED:
        return intro_state_payload(app_session=app_session), []

    if row.status != ub.MyLibraryAdminIntro.STATUS_INCOMPLETE:
        snapshot = {
            str(user.id): {
                'browse_global': bool(user.role_browse_global()),
                'has_own_library': bool(user.has_own_library),
                'name': user.name,
                'complete': False,
            }
            for user in _non_anonymous_users(app_session)
        }
        # This MUST commit before the seed's first bounded commit (which can
        # also persist a role grant). A restarted attempt resumes this exact
        # account set and never snapshots partially changed flags as originals.
        row.snapshot_json = _json.dumps(snapshot)
        row.status = ub.MyLibraryAdminIntro.STATUS_INCOMPLETE
        row.dismissed = False
        app_session.commit()
    else:
        snapshot = _json.loads(row.snapshot_json)

    report = []
    for user_id, snap in snapshot.items():
        if snap.get('complete'):
            continue
        user = app_session.get(ub.User, int(user_id))
        if user is None or user.role & constants.ROLE_ANONYMOUS:
            # Deleted accounts and accounts converted to Guest are not setup
            # targets. Never grant the anonymous role access during a resume.
            snap['complete'] = True
            snap.pop('error', None)
            row.snapshot_json = _json.dumps(snapshot)
            app_session.commit()
            continue
        was_seeded = bool(user.user_library_seeded)
        previous_mode = mode_for_user(user)
        try:
            if not user.role_browse_global():
                user.role |= constants.ROLE_BROWSE_GLOBAL
            if not was_seeded:
                prepare_user_library_seed(
                    user, chunk_size=chunk_size, app_session=app_session, cdb=cdb,
                )
            set_library_mode(
                user, constants.LIBRARY_MODE_PERSONAL,
                app_session=app_session, cdb=cdb, chunk_size=chunk_size,
                seed_rows_prepared=not was_seeded, commit=False,
            )
            seeded_books = membership_count(user.id, app_session) if not was_seeded else 0
            snap['complete'] = True
            snap.pop('error', None)
            row.snapshot_json = _json.dumps(snapshot)
            # The account's seed fence/mode and completion receipt are atomic.
            # A crash can leave committed seed chunks, but cannot claim a
            # completed account whose mode/fence were rolled back.
            app_session.commit()
            report.append({
                'user_id': int(user.id), 'name': user.name,
                'status': ('already_personal' if previous_mode == constants.LIBRARY_MODE_PERSONAL else 'switched'),
                'seeded_books': seeded_books, 'library_mode': mode_for_user(user),
            })
        except Exception as ex:
            app_session.rollback()
            snap['complete'] = False
            snap['error'] = str(ex)
            row.snapshot_json = _json.dumps(snapshot)
            app_session.commit()
            report.append({
                'user_id': int(user_id), 'name': snap['name'], 'status': 'error',
                'seeded_books': 0, 'library_mode': mode_for_user(user), 'error': str(ex),
            })

    row.status = (ub.MyLibraryAdminIntro.STATUS_ENABLED
                  if all(snap.get('complete') for snap in snapshot.values())
                  else ub.MyLibraryAdminIntro.STATUS_INCOMPLETE)
    row.snapshot_json = _json.dumps(snapshot)
    row.dismissed = False
    app_session.commit()
    invalidate_request_cache()
    return intro_state_payload(app_session=app_session), report


def undo_my_library_for_all(*, app_session=None):
    """Restore the original roles/modes, including a partially completed setup."""
    app_session = _session(app_session)
    with _intro_operation(app_session):
        row = _intro_row(app_session=app_session)
        if row.status not in (ub.MyLibraryAdminIntro.STATUS_ENABLED,
                              ub.MyLibraryAdminIntro.STATUS_INCOMPLETE) or not row.snapshot_json:
            raise UserLibraryError('Nothing to undo: My Library has not been enabled from this card.')
        snapshot = _json.loads(row.snapshot_json)
        restored = 0
        for user_id, snap in snapshot.items():
            user = app_session.get(ub.User, int(user_id))
            if user is None or user.role & constants.ROLE_ANONYMOUS:
                continue
            if snap.get('browse_global'):
                user.role |= constants.ROLE_BROWSE_GLOBAL
            else:
                user.role &= ~constants.ROLE_BROWSE_GLOBAL
            user.has_own_library = bool(snap.get('has_own_library'))
            restored += 1
        row.status = ub.MyLibraryAdminIntro.STATUS_NOT_ENABLED
        row.dismissed = False
        row.snapshot_json = None
        app_session.commit()
        invalidate_request_cache()
        return intro_state_payload(app_session=app_session), restored


def dismiss_my_library_admin_intro(*, app_session=None):
    """Only completed setup can be dismissed; unresolved failures stay visible."""
    app_session = _session(app_session)
    with _intro_operation(app_session):
        row = _intro_row(app_session=app_session)
        if row.status != ub.MyLibraryAdminIntro.STATUS_ENABLED:
            raise UserLibraryError('The introduction can only be dismissed once My Library is on.')
        row.dismissed = True
        app_session.commit()
        mark_response_user_specific()
        return intro_state_payload(app_session=app_session)


def _require_enabled_library(user):
    if mode_for_user(user) != constants.LIBRARY_MODE_PERSONAL:
        raise UserLibraryError(
            "This action requires personal library mode."
        )


def _require_global_browse(user):
    _require_enabled_library(user)
    if not user.role_browse_global():
        raise UserLibraryError(
            "You need global-library browse permission to change My Library."
        )


def _add_visible_book(user, book_id, *, require_global_browse,
                      app_session=None, cdb=None):
    """Insert one membership after applying the target user's visibility."""
    if require_global_browse:
        _require_global_browse(user)
    else:
        _require_enabled_library(user)
    app_session = _session(app_session)
    cdb = cdb or calibre_db
    book_id = int(book_id)
    book = (cdb.session.query(db.Books)
              .filter(db.Books.id == book_id)
              .filter(cdb.common_filters(
                  allow_show_global=True,
                  user=user,
              )).first())
    if not book:
        raise UserLibraryBookNotFound(
            "Book not found in the visible global library."
        )
    mutation = app_session.execute(
        sqlite_insert(ub.UserLibraryBook)
        .values(user_id=int(user.id), book_id=book_id)
        .on_conflict_do_nothing(index_elements=["user_id", "book_id"])
    )
    app_session.commit()
    invalidate_request_cache(user.id)
    changed = max(0, mutation.rowcount or 0) > 0
    if changed:
        _write_rule_value(user, book_id, True, cdb=cdb)
    return book, changed


def add_book(user, book_id, *, app_session=None, cdb=None,
             return_result=False):
    """Idempotently add a globally visible book to the caller's own set."""
    book, changed = _add_visible_book(
        user, book_id, require_global_browse=True,
        app_session=app_session, cdb=cdb,
    )
    if return_result:
        return MembershipMutationResult(changed=changed)
    return bool(book)


def admin_add_book(user, book_id, *, app_session=None, cdb=None, return_result=False):
    """Admin-managed addition for a target that cannot browse the archive.

    The administrator supplies the book, but the target user's ordinary
    language/tag/custom-column policy still decides whether it is a visible
    global book for that account. The browse-global role is intentionally not
    required: this is the recovery path promised to managed users.
    """
    book, changed = _add_visible_book(
        user, book_id, require_global_browse=False,
        app_session=app_session, cdb=cdb,
    )
    return MembershipMutationResult(changed=changed) if return_result else book


def remove_book(user, book_id, *, app_session=None, return_result=False):
    """Remove membership and this user's ordinary shelf links only.

    Kobo ownership, synced-book rows, annotations, bookmarks, and progress are
    deliberately untouched so they survive removal and a later re-add. For a
    managed account, one conditional DELETE makes the last-book policy and the
    mutation indivisible under both WAL and rollback-journal SQLite modes.
    """
    _require_enabled_library(user)
    app_session = _session(app_session)
    user_id = int(user.id)
    book_id = int(book_id)
    may_empty_library = bool(user.role_browse_global())
    statement = delete(ub.UserLibraryBook).where(
        ub.UserLibraryBook.user_id == user_id,
        ub.UserLibraryBook.book_id == book_id,
    )
    if not may_empty_library:
        other_membership = ub.UserLibraryBook.__table__.alias(
            "other_membership"
        )
        statement = statement.where(exists().where(
            other_membership.c.user_id == user_id,
            other_membership.c.book_id != book_id,
        ))
    mutation = app_session.execute(
        statement.execution_options(synchronize_session=False)
    )
    changed = max(0, mutation.rowcount or 0) > 0
    if not changed:
        membership_still_exists = (app_session.query(ub.UserLibraryBook.id)
                                   .filter(
                                       ub.UserLibraryBook.user_id == user_id,
                                       ub.UserLibraryBook.book_id == book_id,
                                   ).first()) is not None
        # Even a zero-row DELETE begins a sqlite3 write transaction. Close it
        # before reporting either an idempotent no-op or a policy rejection.
        app_session.commit()
        if membership_still_exists and not may_empty_library:
            raise UserLibraryError(
                "The last book cannot be removed unless this user can browse "
                "the global library."
            )
        result = MembershipMutationResult(changed=False)
        return result if return_result else []

    shelves = (app_session.query(ub.Shelf)
               .join(ub.BookShelf, ub.BookShelf.shelf == ub.Shelf.id)
               .filter(ub.Shelf.user_id == user_id,
                       ub.BookShelf.book_id == book_id)
               .order_by(ub.Shelf.name).all())
    shelf_names = [shelf.name for shelf in shelves]
    if shelves:
        shelf_ids = [shelf.id for shelf in shelves]
        (app_session.query(ub.BookShelf)
         .filter(ub.BookShelf.shelf.in_(shelf_ids),
                 ub.BookShelf.book_id == book_id).delete(
                     synchronize_session=False))
    app_session.commit()
    invalidate_request_cache(user.id)
    _write_rule_value(user, book_id, False)
    result = MembershipMutationResult(
        changed=True,
        affected_shelves=tuple(shelf_names),
    )
    return result if return_result else shelf_names


def removal_impact(user, book_id, *, app_session=None):
    """Return the confirmation contract without mutating membership."""
    _require_enabled_library(user)
    app_session = _session(app_session)
    book_id = int(book_id)
    membership = (app_session.query(ub.UserLibraryBook.id)
                  .filter(ub.UserLibraryBook.user_id == int(user.id),
                          ub.UserLibraryBook.book_id == book_id).first())
    if membership is None:
        raise UserLibraryError("Book is not in My Library.")
    shelves = (app_session.query(ub.Shelf.name)
               .join(ub.BookShelf, ub.BookShelf.shelf == ub.Shelf.id)
               .filter(ub.Shelf.user_id == int(user.id),
                       ub.BookShelf.book_id == book_id)
               .order_by(ub.Shelf.name).all())
    return {
        "affected_shelves": [row[0] for row in shelves],
        "kobo_removal_on_next_sync": True,
        "reading_data_preserved": True,
    }
