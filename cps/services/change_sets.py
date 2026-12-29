# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Change sets: one reviewed batch of metadata changes (preview, apply, undo).

A change set is a list of per-book, per-field rows with the value seen at
preview time and the value to write. Apply walks the rows, writes only where
the book still holds the previewed value, and records each row's outcome, so
a bulk run reports per-book failures (#1195, #1703) instead of one success.
Undo reverses an applied set the same way. Rows live in app.db, keyed by the
Calibre book id; metadata.db is never extended.

The session and Flask-bound helpers come in as arguments, so this module is
testable against a plain SQLite session.
"""
from datetime import datetime, timezone

from sqlalchemy import func

from .. import db, ub
from .fields import FIELD_SPECS


def current_values(book, field):
    return [row.name for row in getattr(book, FIELD_SPECS[field].link_attr)]


def _row_for(calibre_session, field, name):
    """The row for ``name``. calibre's names are unique case-insensitively
    (NOCASE), so an existing row that differs only in case is renamed."""
    spec = FIELD_SPECS[field]
    row = calibre_session.query(spec.model).filter(spec.model.name == name).first()
    if row is None:
        row = spec.new_row(name)
        calibre_session.add(row)
    elif row.name != name:
        row.name = name
        if spec.has_sort:
            row.sort = name
    return row


def _write(calibre_session, book, field, values):
    setattr(book, FIELD_SPECS[field].link_attr, [_row_for(calibre_session, field, v) for v in values])


def create(app_session, source, user_id, changes):
    """Store ``changes`` ({book_id, field, old, new}) as a proposed set."""
    change_set = ub.MetadataChangeSet(source=source, created_by=user_id, status="proposed")
    app_session.add(change_set)
    app_session.flush()
    for change in changes:
        app_session.add(ub.MetadataChange(
            set_id=change_set.id, book_id=change["book_id"], field=change["field"],
            old_value=change["old"], new_value=change["new"], status="proposed"))
    app_session.commit()
    return change_set


def record_applied(app_session, source, user_id, book_changes, rule_changes):
    """Store an edit made elsewhere (the Tags page) as an applied set, so the
    clean-up page's History lists it and Undo can reverse it. ``book_changes``
    are ``{book_id, field, old, new}``; ``rule_changes`` ``{field, incoming,
    before, after}`` (``None`` = the rule did not exist). Commits, together
    with any rule the caller has flushed."""
    now = datetime.now(timezone.utc)
    change_set = ub.MetadataChangeSet(source=source, created_by=user_id, status="applied", applied_at=now)
    app_session.add(change_set)
    app_session.flush()
    for change in book_changes:
        app_session.add(ub.MetadataChange(
            set_id=change_set.id, book_id=change["book_id"], field=change["field"],
            old_value=change["old"], new_value=change["new"], status="applied"))
    for change in rule_changes:
        app_session.add(ub.MetadataRuleChange(
            set_id=change_set.id, field=change["field"], incoming=change["incoming"],
            before=change["before"], after=change["after"], status="applied"))
    app_session.commit()
    return change_set


def rule_diff(field, before, after):
    """Rule changes between two ``value_map.rules_snapshot`` results."""
    out = []
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key), after.get(key)
        b_targets, a_targets = (b[1] if b else None), (a[1] if a else None)
        if b_targets != a_targets:
            out.append({"field": field, "incoming": (a or b)[0], "before": b_targets, "after": a_targets})
    return out


def rule_rows(app_session, set_id):
    return (app_session.query(ub.MetadataRuleChange)
            .filter(ub.MetadataRuleChange.set_id == set_id)
            .order_by(ub.MetadataRuleChange.id).all())


def rows(app_session, set_id):
    return (app_session.query(ub.MetadataChange)
            .filter(ub.MetadataChange.set_id == set_id)
            .order_by(ub.MetadataChange.book_id, ub.MetadataChange.id).all())


def _walk(app_session, calibre_session, set_id, *, eligible, expect, target, done_status,
          exclude, mark_modified, queue_embed):
    """Commit independent books separately, shared spelling changes atomically."""
    by_book = {}
    for row in rows(app_session, set_id):
        if row.status == eligible:
            by_book.setdefault(row.book_id, []).append(row)

    # A case-only rename changes a shared calibre row. Its owners and any
    # books acquiring that spelling must be reviewed and committed together.
    # Ordinary independent changes retain one commit per book.
    parents = {book_id: book_id for book_id in by_book}

    def root(book_id):
        while parents[book_id] != book_id:
            book_id = parents[book_id]
        return book_id

    books, blocked = {}, {}
    for book_id, book_rows in by_book.items():
        book = calibre_session.get(db.Books, book_id)
        books[book_id] = book
        if book_id in exclude:
            blocked[book_id] = "left out at apply"
        elif book is None:
            blocked[book_id] = "book no longer in the library"
        elif any(sorted(current_values(book, r.field)) != sorted(expect(r)) for r in book_rows):
            blocked[book_id] = "changed since the preview"
        if book_id in blocked:
            continue
        for change in book_rows:
            spec = FIELD_SPECS[change.field]
            for name in target(change):
                existing = (calibre_session.query(spec.model)
                            .filter(spec.model.name == name).first())
                if existing is None or existing.name == name:
                    continue
                for owner in existing.books:
                    if owner.id not in by_book:
                        blocked[book_id] = "shared tag spelling affects a book outside this run"
                    else:
                        parents[root(owner.id)] = root(book_id)

    groups = {}
    for book_id in by_book:
        groups.setdefault(root(book_id), []).append(book_id)
    written, touched = [], {}
    for group in groups.values():
        if any(book_id in blocked for book_id in group):
            for book_id in group:
                for row in by_book[book_id]:
                    row.status = "skipped"
                    row.error = blocked.get(book_id, "shared tag spelling depends on a skipped book")
            app_session.commit()
            continue
        try:
            for book_id in group:
                book = books[book_id]
                for row in by_book[book_id]:
                    _write(calibre_session, book, row.field, target(row))
                mark_modified(book)
            calibre_session.commit()
        except Exception as error:  # reported per book; independent groups continue
            calibre_session.rollback()
            for book_id in group:
                for row in by_book[book_id]:
                    row.status, row.error = "failed", str(error)
            app_session.commit()
            continue
        for book_id in group:
            book_rows = by_book[book_id]
            for row in book_rows:
                touched.setdefault(row.field, set()).update(expect(row))
                row.status, row.error = done_status, None
            written.append((books[book_id], {r.field: ", ".join(target(r)) for r in book_rows}))
        app_session.commit()

    removed = []
    for field, names in touched.items():
        model = FIELD_SPECS[field].model
        for name in sorted(names):
            row = calibre_session.query(model).filter(model.name == name).first()
            if row is not None and not row.books:
                calibre_session.delete(row)
                removed.append(name)
    if removed:
        calibre_session.commit()
    app_session.commit()
    # Queue the file embed only after the metadata.db commits (#707).
    for book, changed in written:
        queue_embed(book, changed)
    return {"written": len(written), "removed_values": removed}


def apply(app_session, calibre_session, set_id, *, exclude=(), mark_modified, queue_embed):
    change_set = app_session.get(ub.MetadataChangeSet, set_id)
    if change_set is None or change_set.status != "proposed":
        raise ValueError("only a proposed change set can be applied")
    result = _walk(app_session, calibre_session, set_id, eligible="proposed",
                   expect=lambda r: list(r.old_value or []), target=lambda r: list(r.new_value or []),
                   done_status="applied", exclude=set(exclude),
                   mark_modified=mark_modified, queue_embed=queue_embed)
    change_set.status, change_set.applied_at = "applied", datetime.now(timezone.utc)
    app_session.commit()
    return result


def undo(app_session, calibre_session, set_id, *, mark_modified, queue_embed, user_id=None):
    """Put an applied set's books back, then the rules recorded with it. Run
    under the metadata write lock, which saving the rules takes too, so a rule
    cannot change between the check below and the restore. ``user_id`` is who
    asked for the undo, and is stored on the rules it puts back."""
    change_set = app_session.get(ub.MetadataChangeSet, set_id)
    if change_set is None or change_set.status != "applied":
        raise ValueError("only an applied change set can be undone")
    result = _walk(app_session, calibre_session, set_id, eligible="applied",
                   expect=lambda r: list(r.new_value or []), target=lambda r: list(r.old_value or []),
                   done_status="undone", exclude=set(),
                   mark_modified=mark_modified, queue_embed=queue_embed)
    # Then the rules the edit recorded, each only if it still reads what the
    # edit left behind; a rule changed since is reported, not overwritten.
    from . import value_map as vm
    restoring = []
    for change in rule_rows(app_session, set_id):
        if change.status != "applied":
            continue
        current = vm.rules_snapshot(app_session, change.field).get(vm.fold(change.incoming))
        if (current[1] if current else None) != change.after:
            change.status, change.error = "skipped", "rule changed since"
            continue
        restoring.append(change)
    vm.restore_rules(app_session, restoring, user_id)
    for change in restoring:
        change.status, change.error = "undone", None
    change_set.status = "undone"
    app_session.commit()
    return result


def summary(app_session, calibre_session, change_set):
    """The set and its rows, with titles, for the UI."""
    out = []
    for row in rows(app_session, change_set.id):
        book = calibre_session.get(db.Books, row.book_id)
        out.append({
            "id": row.id, "book_id": row.book_id, "field": row.field,
            "title": book.title if book else None,
            "authors": [a.name for a in book.authors] if book else [],
            "before": row.old_value or [], "after": row.new_value or [],
            "status": row.status, "error": row.error,
        })
    return {**overview(app_session, change_set), "changes": out}


def overview(app_session, change_set):
    """The set without its rows. History lists many sets, and one edit can
    cover thousands of books, so this counts them without loading any."""
    counts = dict(app_session.query(ub.MetadataChange.status, func.count())
                  .filter(ub.MetadataChange.set_id == change_set.id)
                  .group_by(ub.MetadataChange.status).all())
    rules = [{"field": r.field, "incoming": r.incoming, "before": r.before, "after": r.after,
              "status": r.status, "error": r.error} for r in rule_rows(app_session, change_set.id)]
    return {
        "id": change_set.id, "source": change_set.source, "status": change_set.status,
        "rule_changes": rules,
        "created_at": change_set.created_at.isoformat() if change_set.created_at else None,
        "applied_at": change_set.applied_at.isoformat() if change_set.applied_at else None,
        "counts": counts,
    }
