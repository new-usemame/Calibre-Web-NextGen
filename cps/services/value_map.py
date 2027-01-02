# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Admin-managed value map for list metadata (#2438, Discussion #2481).

One stored map, read the same way wherever values come in. A rule matches an
incoming value case- and accent-insensitively and turns it into zero or more
target values: one target renames, several split, none drops. A target is also
the canonical spelling of itself, so "thriller" becomes "Thriller" once a rule
names "Thriller" as a target. Values no rule covers are kept as they are.

This module holds the matching and proposes library changes; writing them is
the change set's job (``services/change_sets.py``). It does not decide where
the map is applied; callers do.
"""
import unicodedata
from datetime import datetime, timezone
from dataclasses import dataclass, field as dc_field

from sqlalchemy import func

from .. import db, logger
from .fields import FIELD_SPECS

log = logger.create()


def fold(value):
    """Matching key: accents stripped, case folded, inner whitespace collapsed."""
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.casefold().split())


def clean_rules(field, raw):
    """Validate a rule list from the API or an import.

    ``raw`` is a list of ``{"incoming": str, "targets": [str, ...]}`` or a
    mapping ``{incoming: [targets]}`` (the shape of a JSON export). Returns
    ``(rules, errors)``; ``rules`` is a list of dicts with ``incoming``,
    ``incoming_key`` and ``targets``.
    """
    spec = FIELD_SPECS.get(field)
    if spec is None:
        return [], ["unknown field"]
    if isinstance(raw, dict):
        raw = [{"incoming": k, "targets": v} for k, v in raw.items()]
    if not isinstance(raw, list):
        return [], ["rules must be a list or an object"]
    rules, errors, seen, canonical = [], [], {}, {}
    for index, item in enumerate(raw):
        incoming = item.get("incoming") if isinstance(item, dict) else None
        targets = item.get("targets") if isinstance(item, dict) else None
        if isinstance(targets, str):
            targets = [targets]
        if not isinstance(incoming, str) or not incoming.strip():
            errors.append(f"rule {index + 1}: the incoming value is empty")
            continue
        if not isinstance(targets, list) or not all(isinstance(t, str) for t in targets):
            errors.append(f"rule {index + 1}: targets must be a list of text values")
            continue
        if any(not t.strip() for t in targets):
            errors.append(f"rule {index + 1}: use an empty target list to drop a value")
            continue
        incoming = " ".join(incoming.split())
        targets = [" ".join(t.split()) for t in targets if t.strip()]
        if spec.forbid_comma and any("," in v for v in [incoming, *targets]):
            errors.append(f"rule {index + 1}: a value cannot contain a comma")
            continue
        key = fold(incoming)
        if key in seen:
            errors.append(f"rule {index + 1}: '{incoming}' repeats rule {seen[key] + 1}")
            continue
        seen[key] = index
        deduped = []
        for target in targets:
            if fold(target) not in {fold(t) for t in deduped}:
                deduped.append(target)
        if not spec.multi and len(deduped) > 1:
            errors.append(f"rule {index + 1}: a single-valued field maps to one value or none")
            del seen[key]
            continue
        if any(fold(t) in canonical and canonical[fold(t)] != t for t in deduped):
            errors.append(f"rule {index + 1}: targets must use the same canonical spelling")
            continue
        canonical.update({fold(t): t for t in deduped})
        rules.append({"incoming": incoming, "incoming_key": key, "targets": deduped})
    return rules, errors


@dataclass
class ValueMap:
    rules: dict = dc_field(default_factory=dict)       # incoming_key -> [targets]
    canonical: dict = dc_field(default_factory=dict)   # fold(target) -> target

    @classmethod
    def from_rules(cls, rules):
        vm = cls()
        for rule in rules:
            vm.rules[rule["incoming_key"]] = list(rule["targets"])
            for target in rule["targets"]:
                vm.canonical.setdefault(fold(target), target)
        return vm

    def covers(self, value):
        key = fold(value)
        return key in self.rules or key in self.canonical

    def map_values(self, values):
        """Map a book's values, order kept.

        A value a rule produced (or re-cased to its canonical target) is
        de-duplicated case- and accent-insensitively. A value no rule covers
        is left as it is, so only an exact repeat of it is dropped: merging
        "Montreal" with "Montréal" is a rule's job, not a side effect.
        """
        out, folded, exact = [], set(), set()
        for value in values:
            key = fold(value)
            if key in self.rules:
                produced = self.rules[key]
            elif key in self.canonical:
                produced = [self.canonical[key]]
            else:
                if value not in exact:
                    exact.add(value)
                    out.append(value)
                continue
            for item in produced:
                item_key = fold(item)
                if item_key not in folded:
                    folded.add(item_key)
                    exact.add(item)
                    out.append(item)
        return out


# What the rules do to values that arrive by themselves: an import, a metadata
# fetch, a search in the editor, a file read again. One admin setting per field
# (cwa.db), so leaving out unknown tags does not leave out publishers as well.
NEW_VALUES_SETTINGS = {"tags": "value_rules_on_new_values", "publishers": "value_rules_on_new_publishers"}
OFF, RULES, KNOWN = "off", "rules", "known"
NEW_VALUES_MODES = (OFF, RULES, KNOWN)


def new_values_mode(field, settings):
    mode = settings.get(NEW_VALUES_SETTINGS[field], RULES)
    return mode if mode in NEW_VALUES_MODES else RULES


class IncomingRules:
    """The stored rules as arriving values meet them, loaded once per run.

    ``in_use`` is given in KNOWN mode: the library's values, the most used
    first. A value neither a rule nor the library knows is then left out, and
    one that differs from the library's only by case or accents takes the
    library's spelling. Without it no value is left out.
    """

    def __init__(self, value_map, in_use=None):
        self.value_map = value_map
        self._spelling = None
        if in_use is not None:
            in_use = list(in_use)
            self._exact = set(in_use)
            self._spelling = {}
            for name in in_use:
                self._spelling.setdefault(fold(name), name)

    def apply(self, values):
        """``(kept, left_out)``. A value a rule drops is in neither."""
        values = [value.strip() for value in values if value and value.strip()]
        if self._spelling is None:
            return self.value_map.map_values(values), []
        kept, left_out = [], []
        for value in values:
            if self.value_map.covers(value) or value in self._exact:
                kept.append(value)
            elif fold(value) in self._spelling:
                kept.append(self._spelling[fold(value)])
            else:
                left_out.append(value)
        return self.value_map.map_values(kept), left_out


def incoming_rules(field, calibre_session, settings=None, app_session=None):
    """The rules for values arriving from a file or a provider, or None when off."""
    mode = new_values_mode(field, _settings() if settings is None else settings)
    if mode == OFF:
        return None
    if app_session is None:
        from .. import ub
        app_session = ub.session
    in_use = None
    if mode == KNOWN:
        in_use = [item["name"] for item in library_values(calibre_session, field) if item["count"]]
    return IncomingRules(load_map(app_session, field), in_use)


def _settings():
    from ..cwa_db_loader import load_cwa_db
    cwa_db = load_cwa_db().CWA_DB()
    try:
        return cwa_db.get_cwa_settings()
    finally:
        cwa_db.con.close()


def map_incoming(field, values, calibre_session, settings=None):
    """``values`` from a file or a provider as the rules want them.

    The single call for a caller with one list. A fault in the rules must not
    cost the book its values, so they then come back as they arrived.
    """
    try:
        rules = incoming_rules(field, calibre_session, settings)
        if rules is None:
            return list(values)
        kept, left_out = rules.apply(values)
        if left_out:
            log.info("Left out %s no rule and no book uses: %s", field, ", ".join(left_out))
        return kept
    except Exception:
        log.exception("Could not apply the clean-up rules to new %s", field)
        return list(values)


def tidy_new_books(connection, field, book_ids, settings, app_session=None):
    """Apply the rules to books that were just imported. Returns the ids changed.

    ``connection`` is a plain sqlite3 connection to metadata.db: the importer
    has no mapped session worth opening for this (#2907). The caller commits.
    A value other books share keeps their spelling; calibre holds one row for
    all of them.
    """
    mode = new_values_mode(field, settings)
    if mode == OFF or not book_ids:
        return []
    if app_session is None:
        from .. import ub
        app_session = ub.session
    value_map = load_map(app_session, field)
    if mode == RULES and not value_map.rules:
        return []
    spec = FIELD_SPECS[field]
    table, link, column = spec.model.__tablename__, spec.link_table.name, spec.link_column
    marks = ",".join("?" * len(book_ids))
    in_use = None
    if mode == KNOWN:
        in_use = [name for (name,) in connection.execute(
            f"SELECT v.name FROM {table} v JOIN {link} l ON l.{column} = v.id"
            f" WHERE l.book NOT IN ({marks}) GROUP BY v.id ORDER BY COUNT(*) DESC, v.name", book_ids)]
    rules = IncomingRules(value_map, in_use)
    changed = []
    for book_id in book_ids:
        rows = connection.execute(
            f"SELECT v.id, v.name FROM {table} v JOIN {link} l ON l.{column} = v.id"
            " WHERE l.book = ? ORDER BY l.rowid", (book_id,)).fetchall()
        kept, left_out = rules.apply([name for _id, name in rows])
        if left_out:
            log.info("Book %s: left out %s no rule and no book uses: %s", book_id, field, ", ".join(left_out))
        touched = False
        wanted = []
        for name in kept:
            row = connection.execute(f"SELECT id, name FROM {table} WHERE name = ?", (name,)).fetchone()
            if row is None:
                value_id = connection.execute(f"INSERT INTO {table} (name) VALUES (?)", (name,)).lastrowid
                renamed = True
            else:
                value_id = row[0]
                renamed = row[1] != name and not connection.execute(
                        f"SELECT 1 FROM {link} WHERE {column} = ? AND book NOT IN ({marks})",
                        (value_id, *book_ids)).fetchone()
                if renamed:
                    connection.execute(f"UPDATE {table} SET name = ? WHERE id = ?", (name, value_id))
                    touched = True
            if renamed and spec.has_sort:
                connection.execute(f"UPDATE {table} SET sort = name WHERE id = ?", (value_id,))
            if value_id not in wanted:
                wanted.append(value_id)
        had = [value_id for value_id, _name in rows]
        if set(had) != set(wanted):
            touched = True
            connection.execute(f"DELETE FROM {link} WHERE book = ?", (book_id,))
            connection.executemany(f"INSERT INTO {link} (book, {column}) VALUES (?, ?)",
                                   [(book_id, value_id) for value_id in wanted])
            for value_id in set(had) - set(wanted):
                connection.execute(
                    f"DELETE FROM {table} WHERE id = ? AND NOT EXISTS"
                    f" (SELECT 1 FROM {link} WHERE {column} = ?)", (value_id, value_id))
        if touched:
            connection.execute("INSERT OR IGNORE INTO metadata_dirtied (book) VALUES (?)", (book_id,))
            changed.append(book_id)
    return changed


def load_map(app_session, field):
    from .. import ub
    rows = (app_session.query(ub.MetadataValueRule)
            .filter(ub.MetadataValueRule.field == field)
            .order_by(ub.MetadataValueRule.incoming_key).all())
    return ValueMap.from_rules(
        {"incoming_key": r.incoming_key, "targets": r.targets or []} for r in rows
    )


def _book_values(book, field):
    return [row.name for row in getattr(book, FIELD_SPECS[field].link_attr)]


def library_values(calibre_session, field):
    """Every value in the library with its book count, for the admin list."""
    spec = FIELD_SPECS[field]
    column = spec.link_table.c[spec.link_column]
    rows = (calibre_session.query(spec.model.name, func.count(column))
            .outerjoin(spec.link_table, column == spec.model.id)
            .group_by(spec.model.id).all())
    return sorted(({"name": name, "count": count} for name, count in rows),
                  key=lambda item: (-item["count"], fold(item["name"])))


def plan(calibre_session, value_map, field, book_ids=None):
    """Rows for a change set: books whose values the map would change. Nothing is written."""
    query = calibre_session.query(db.Books)
    if book_ids is not None:
        query = query.filter(db.Books.id.in_(list(book_ids)))
    changes = []
    for book in query.order_by(db.Books.sort).all():
        before = _book_values(book, field)
        after = value_map.map_values(before)
        if after != before:
            changes.append({"book_id": book.id, "field": field, "old": before, "new": after})
    return changes


# --- The stored map, changed one value at a time ----------------------------
# Used by the Tags page when an admin ticks "Also add a rule" (a rename records
# old -> new, a delete records a drop), and by Undo. These flush; the caller
# commits, so the rule and the History entry that records it land together.

def _rules_of(app_session, field):
    from .. import ub
    return app_session.query(ub.MetadataValueRule).filter(ub.MetadataValueRule.field == field).all()


def _put(app_session, field, incoming, targets, user_id):
    """Store one rule, replacing the one for the same value if there is one."""
    from .. import ub
    key = fold(incoming)
    row = (app_session.query(ub.MetadataValueRule)
           .filter(ub.MetadataValueRule.field == field, ub.MetadataValueRule.incoming_key == key).first())
    if row is None:
        row = ub.MetadataValueRule(field=field, incoming=incoming, incoming_key=key)
        app_session.add(row)
    row.incoming, row.targets = incoming, list(targets)
    row.updated_by, row.updated_at = user_id, datetime.now(timezone.utc)
    return row


def _retarget(row, targets, user_id):
    """Point an existing rule at ``targets``; who and when only change if they do."""
    if targets != list(row.targets or []):
        row.targets = targets
        row.updated_by, row.updated_at = user_id, datetime.now(timezone.utc)


def record_rename(app_session, field, old, new, user_id):
    """``old`` renamed or merged into ``new``: store ``old -> new``, and point
    every rule that produced ``old`` at ``new``. A rule that renamed or dropped
    ``new`` itself goes, since the edit says ``new`` is wanted. Rules already
    pointing at ``new`` take its spelling: a map with two spellings of one
    target is refused at save."""
    old_key, new_key = fold(old), fold(new)
    for row in _rules_of(app_session, field):
        targets = row.targets or []
        if row.incoming_key == new_key and new_key != old_key and [fold(t) for t in targets] != [new_key]:
            app_session.delete(row)
            continue
        if row.incoming_key != old_key and any(fold(t) in (old_key, new_key) for t in targets):
            merged = []
            for target in targets:
                value = new if fold(target) in (old_key, new_key) else target
                if fold(value) not in {fold(m) for m in merged}:
                    merged.append(value)
            _retarget(row, merged, user_id)
    _put(app_session, field, old, [new], user_id)
    app_session.flush()


def record_delete(app_session, field, name, user_id):
    """``name`` deleted: store a drop for it, and no rule produces it any more
    (a rule left with no target becomes a drop)."""
    key = fold(name)
    for row in _rules_of(app_session, field):
        targets = row.targets or []
        if row.incoming_key != key and any(fold(t) == key for t in targets):
            _retarget(row, [t for t in targets if fold(t) != key], user_id)
    _put(app_session, field, name, [], user_id)
    app_session.flush()


def rules_snapshot(app_session, field):
    """``{incoming_key: (incoming, targets)}`` for one field, to diff around an edit."""
    return {r.incoming_key: (r.incoming, list(r.targets or [])) for r in _rules_of(app_session, field)}


def restore_rules(app_session, changes, user_id):
    """Put rules back as they were before an edit. ``changes`` have ``field``,
    ``incoming`` and ``before`` (None means the rule did not exist). A target
    that a rule staying in the map spells differently takes that rule's
    spelling: a map with two spellings of one target is refused at save."""
    from .. import ub
    leaving = {(c.field, fold(c.incoming)) for c in changes}
    spelling = {}
    for field in {c.field for c in changes}:
        for key, (_incoming, targets) in rules_snapshot(app_session, field).items():
            if (field, key) not in leaving:
                spelling.update({(field, fold(t)): t for t in targets})
    for change in changes:
        if change.before is None:
            row = (app_session.query(ub.MetadataValueRule)
                   .filter(ub.MetadataValueRule.field == change.field,
                           ub.MetadataValueRule.incoming_key == fold(change.incoming)).first())
            if row is not None:
                app_session.delete(row)
        else:
            _put(app_session, change.field, change.incoming,
                 [spelling.get((change.field, fold(t)), t) for t in change.before], user_id)
