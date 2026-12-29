# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit-metadata endpoints for /api/v1.

Reuses cps/editbooks.py's edit_book_param — the canonical single-field editor
behind the legacy inline books-table editor — so every metadata write goes
through the same logic (directory restructuring on title/author change, tag/
series/language parsing, activity logging, commit/rollback). The SPA edit form
presents all fields together; we apply each changed field through that core.
"""
import json
import math
from datetime import datetime

from flask import jsonify, request, Response
from flask_babel import get_locale
from sqlalchemy import func

from . import api_v1
from .serializers import serialize_book_detail, cover_url_for
from .. import calibre_db, config, db, ub, isoLanguages, logger
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
import time

from ..editbooks import edit_book_param, delete_book_from_table, modify_identifiers
from ..helper import (convert_book_format, save_cover, save_cover_from_url, tags_filters,
                     get_convert_options, mark_book_modified, log_metadata_change,
                     replace_cover_thumbnail_cache, book_cover_is_locked)
from ..services import hardcover_exclusions, isbn_extract, page_counts

# Fields the SPA edit form can change, applied in this order. Title/authors come
# first because they may restructure the book's directory; the rest follow.
EDITABLE_FIELDS = [
    "title", "authors", "series", "series_index",
    "tags", "publishers", "languages", "comments", "rating", "pubdate",
]

# ``list_mode`` is request-level and deliberately not part of EDITABLE_FIELDS:
# it changes how relationship fields are prepared, never what fields are
# writable. Omission remains the historical replace behaviour for every
# existing API client. ``remove`` (#1703) drops only the named values from each
# book and applies to relationship fields alone; any other field sent with it
# is rejected rather than silently replaced.
LIST_MODES = ("add", "replace", "remove")
LIST_FIELD_SEPARATORS = {
    "authors": "&",
    "tags": ",",
    "publishers": ",",
    "languages": ",",
}

# Custom columns (#pages, #status, …) are addressed by their calibre table name,
# the same key the classic editor's form fields and inline table editor use.
CUSTOM_COLUMN_PREFIX = "custom_column_"

log = logger.create()


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _require_edit():
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    if not current_user.role_edit():
        return _err("forbidden", "You are not allowed to edit metadata", 403)
    return None


def _require_book_delete():
    """Mirror Classic's effective destructive-book policy.

    Whole-book controls on the detail page require both roles. Format and bulk
    deletion live behind Classic's edit-only surfaces and then pass through the
    delete-role core, so those paths have the same effective conjunction.
    """
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    if not current_user.role_delete_books() or not current_user.role_edit():
        return _err("forbidden", "You are not allowed to delete books", 403)
    return None


def _editable_book(book_id):
    """Resolve an edit target through visibility policy, bypassing membership.

    Metadata is global, so an editor may manage a book reached from Global
    Library even when it is outside their personal selection. Language, tag,
    content and other common filters remain enforced by get_filtered_book.
    """
    return calibre_db.get_filtered_book(
        book_id,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=True,
    )


def _parse_edit_result(result):
    """edit_book_param returns a JSON Response, an empty string, or a
    ``(message, status)`` tuple. Normalize to ``(ok: bool, message: str)``."""
    if isinstance(result, Response):
        try:
            payload = json.loads(result.get_data(as_text=True) or "{}")
        except ValueError:
            return True, ""  # non-JSON success body
        if payload.get("success") is False:
            return False, payload.get("msg", "Update failed")
        return True, ""
    if isinstance(result, tuple):  # (message, status) — an error
        return False, str(result[0])
    return True, ""  # "" / None — success with no body


def _book_list_values(book, field):
    """Return one relationship field in the spelling/order shown to editors."""
    if field == "authors":
        # Calibre stores commas in author names as ``|``. edit_book_param's
        # author parser reverses this display form before it writes.
        return [author.name.replace("|", ",") for author in (book.authors or [])]
    if field == "languages":
        return [
            isoLanguages.get_language_name(get_locale(), language.lang_code)
            for language in (getattr(book, "languages", None) or [])
        ]
    return [
        item.name
        for item in (getattr(book, field, None) or [])
    ]


def _add_list_values(book, field, raw):
    """Merge a list-field input, returning the editor value or ``None``.

    Existing values are emitted first and unchanged. Incoming values are
    stripped, compared with Unicode-aware case folding, and appended in input
    order only once. ``None`` means the request adds no relationship and the
    caller must skip the write entirely.
    """
    separator = LIST_FIELD_SEPARATORS[field]
    existing = _book_list_values(book, field)
    seen = {value.strip().casefold() for value in existing}
    additions = []
    for part in ("" if raw is None else str(raw)).split(separator):
        value = part.strip()
        folded = value.casefold()
        if not value or folded in seen:
            continue
        seen.add(folded)
        additions.append(value)
    if not additions:
        return None
    joiner = " & " if field == "authors" else ", "
    return joiner.join(existing + additions)


def _remove_list_values(book, field, raw):
    """Drop the named values from a list field, returning the editor value or
    ``None`` when the book carries none of them.

    Matching uses the same stripping and Unicode-aware case folding as
    :func:`_add_list_values`; the values the book keeps are emitted unchanged
    and in their existing order. ``None`` means nothing would change, so the
    caller must skip the write and leave the book's modified time alone.
    """
    separator = LIST_FIELD_SEPARATORS[field]
    targets = {
        part.strip().casefold()
        for part in ("" if raw is None else str(raw)).split(separator)
        if part.strip()
    }
    existing = _book_list_values(book, field)
    kept = [value for value in existing if value.strip().casefold() not in targets]
    if len(kept) == len(existing):
        return None
    joiner = " & " if field == "authors" else ", "
    return joiner.join(kept)


def _delete_api_response(result):
    """Translate the legacy delete core's message list into an API contract."""
    try:
        payload = json.loads(result or "[]")
    except (TypeError, ValueError):
        return _err("delete_failed", "Deleting the book failed", 500)
    messages = payload if isinstance(payload, list) else [payload]
    danger = next((item for item in messages
                   if isinstance(item, dict) and item.get("type") == "danger"), None)
    if danger:
        return _err("delete_failed", str(danger.get("message") or "Deleting the book failed"), 500)
    success = next((item for item in messages
                   if isinstance(item, dict) and item.get("type") == "success"), None)
    # Fail closed: render_delete_book_result always emits an explicit success
    # entry. Empty, truncated, or otherwise unknown legacy output is not proof
    # that a delete committed and must never become a false 204.
    if not success:
        return _err("delete_failed", "Deleting the book failed", 500)
    warning = next((item for item in messages
                    if isinstance(item, dict) and item.get("type") == "warning"), None)
    if warning:
        return jsonify({
            "deleted": True,
            "status": "warning",
            "warning": {
                "code": "cleanup_incomplete",
                "message": str(warning.get("message") or "File cleanup was incomplete"),
            },
        })
    return "", 204


def _custom_column_defs():
    """The custom columns the editor offers, or ``[]`` if they can't be read.

    ``filter_config_custom_read=False`` keeps the configured read-status column
    in the list, because the classic editor has always let you set it and
    dropping it here would be a silent parity loss. ``get_cc_columns`` already
    excludes the datatypes calibre itself can't edit (``db.cc_exceptions`` --
    composite and series) and degrades to ``[]`` on an unreadable metadata
    schema rather than taking the editor down over supplementary fields (#1153).
    """
    return calibre_db.get_cc_columns(config, filter_config_custom_read=False)


def _custom_column_value(book, column):
    """One custom column's current value as the string ``edit_cc_data`` parses.

    This is the inverse of the write path, so the shapes are not free choices:
    ``''`` means "no value", bool is ``'True'``/``'False'``, datetime is
    ``%Y-%m-%d`` (what ``edit_cc_data_value`` strptimes), rating is half-stars
    0-5 (``edit_cc_data_string`` multiplies by two on the way back), and a
    multi-value column is comma-joined (``edit_cc_data`` splits on ``,``).
    Anything that doesn't round trip corrupts the value on the next save.
    """
    rows = getattr(book, CUSTOM_COLUMN_PREFIX + str(column.id), None) or []
    if column.is_multiple:
        return ", ".join(str(row.value) for row in rows if row.value is not None)
    if not rows or rows[0].value is None:
        return ""
    value = rows[0].value
    if column.datatype == "bool":
        return "True" if value else "False"
    if column.datatype == "datetime":
        # Year <= 101 is calibre's DEFAULT_PUBDATE "no date" sentinel; render it
        # blank so the date input shows empty rather than 0101-01-01 (#689).
        if getattr(value, "year", 0) <= 101:
            return ""
        return value.date().isoformat() if hasattr(value, "date") else str(value)
    if column.datatype == "rating":
        # calibre stores 0-10; the editor speaks the same 0-5 half-stars the
        # classic form shows. Emitting the raw value doubles it on every save.
        return "%g" % (value / 2)
    return str(value)


def _custom_column_payload(book):
    """Definitions + current values for every editable custom column."""
    payload = []
    for column in _custom_column_defs():
        entry = {
            "id": column.id,
            "key": CUSTOM_COLUMN_PREFIX + str(column.id),
            "label": column.label,
            "name": column.name,
            "datatype": column.datatype,
            "is_multiple": bool(column.is_multiple),
            "value": _custom_column_value(book, column),
        }
        if column.datatype == "text":
            # Whether this column's stored values form a dotted hierarchy or
            # are flat atomic values. Same detector the browse surfaces use
            # (is_flat_cc_column / get_hierarchical_column_ids), so the SPA's
            # picker offers a tree exactly when CcBrowse renders one.
            entry["hierarchical"] = not calibre_db.is_flat_cc_column(column.id)
        if column.datatype == "enumeration":
            # Allowed values live in the column's JSON `display` blob and were
            # only reachable through the classic /ajax/getcustomenum route, so
            # without them the SPA could only offer free text for a fixed set.
            try:
                entry["enum_values"] = list(column.get_display_dict().get("enum_values") or [])
            except (ValueError, TypeError, AttributeError):
                entry["enum_values"] = []
        payload.append(entry)
    return payload


def _custom_write_value(column, raw):
    """Normalize and validate a JSON custom-column value into the string
    ``edit_cc_data`` parses. Returns ``(value, error)``; ``error`` is None on OK.

    ``None`` clears (same as the classic form's empty field). Booleans are
    spelled out because ``edit_cc_data_value`` compares against the literal
    ``'True'``/``'False'`` -- ``str(False)`` happens to match, but a falsy
    collapse to ``''`` would clear the column instead of setting it to No.
    A list (how the SPA sends a multi-value column) is comma-joined.

    Validation belongs here rather than in the core, because the core is shared
    with the classic editor and only ever sees browser-constrained form input.
    This endpoint takes arbitrary JSON, and the core reacts badly to values a
    form could not produce:

    * a non-numeric rating raises ``ValueError`` out of ``edit_cc_data_string``
      (``int(float(v) * 2)``) -- an unhandled 500, and because every field
      commits individually, one sent earlier in the same body has already landed;
    * an unparseable datetime is swallowed into calibre's year-101 DEFAULT_PUBDATE
      sentinel, so a stored date is erased and the caller is told nothing;
    * a non-numeric string handed to an int/float column is stored as-is, because
      SQLite's type affinity accepts text in a numeric column.

    Rejecting is the right call over coercing: the value is user data, and
    guessing what someone meant by a malformed date is how you lose the real one.
    """
    if raw is None:
        return "", None
    if isinstance(raw, bool):
        return ("True" if raw else "False"), None
    if isinstance(raw, dict):
        return "", "Expected a single value, not an object"
    if isinstance(raw, (list, tuple)):
        if not column.is_multiple:
            return "", "This column holds a single value"
        if any(isinstance(v, (list, tuple, dict)) for v in raw):
            return "", "Expected a list of plain values"
        return ", ".join(str(v).strip() for v in raw if str(v).strip()), None

    value = str(raw).strip()
    if not value or column.is_multiple:
        return value, None  # '' clears; multi-value entries are free text

    datatype = column.datatype
    if datatype in ("int", "float", "rating"):
        try:
            number = float(value)
        except (TypeError, ValueError):
            return "", "Expected a number"
        if number != number or number in (float("inf"), float("-inf")):
            return "", "Expected a number"  # NaN/inf survive float() but not int()
        if datatype == "int":
            if number != int(number):
                return "", "Expected a whole number"
            return str(int(number)), None
        if datatype == "rating":
            # The classic editor's control is 1-5 in half steps, and the store is
            # 0-10; anything outside that writes a rating no UI can render back.
            if not 0 <= number <= 5:
                return "", "Expected a rating between 0 and 5"
        return value, None
    if datatype == "datetime":
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return "", "Expected a date as YYYY-MM-DD"
        return value, None
    if datatype == "bool":
        if value not in ("True", "False"):
            return "", "Expected true or false"
        return value, None
    return value, None


def _editable_metadata(book):
    """Current values for seeding the edit form (raw comments + rating included)."""
    comments = getattr(book, "comments", None) or []
    rating_rows = getattr(book, "ratings", None) or []
    languages = [
        isoLanguages.get_language_name(get_locale(), l.lang_code)
        for l in (getattr(book, "languages", None) or [])
    ]
    # Publication date — sentinel year <= 101 (Books.DEFAULT_PUBDATE) reads as
    # "" so the editor's <input type="date"> shows blank for "no pubdate"
    # (mirrors serialize_book_detail's null mapping, #689).
    pubdate_raw = getattr(book, "pubdate", None)
    pubdate = (
        pubdate_raw.date().isoformat()
        if pubdate_raw is not None and getattr(pubdate_raw, "year", 0) > 101
        else ""
    )
    return {
        "id": book.id,
        "title": book.title or "",
        # calibre stores authors '|'-joined internally; present them '&'-joined
        # (the format edit_book_param's author handler expects back).
        "authors": " & ".join(a.name.replace("|", ",") for a in (book.authors or [])),
        "series": book.series[0].name if getattr(book, "series", None) else "",
        "series_index": book.series_index,
        "tags": ", ".join(t.name for t in (getattr(book, "tags", None) or [])),
        "publishers": ", ".join(p.name for p in (getattr(book, "publishers", None) or [])),
        "languages": ", ".join(languages),
        "comments": comments[0].text if comments else "",
        # calibre ratings are stored 0-10 (half-stars); expose 0-5.
        "rating": (rating_rows[0].rating / 2) if rating_rows else 0,
        # Publication date as YYYY-MM-DD (or "" for the default sentinel), #689.
        "pubdate": pubdate,
        # ISBN/ASIN/etc. — editable as a table in the SPA (fork #580).
        "identifiers": [
            {"type": i.type, "val": i.val}
            for i in (getattr(book, "identifiers", None) or [])
        ],
        # User-defined calibre columns (#pages, #status, …). The SPA has shown
        # these on the book page since v4.1.11 but had no way to change one, so
        # setting a page count meant switching back to the classic view (#997).
        "custom_columns": _custom_column_payload(book),
        # The one of those that a fetched page count goes into, if any (#2605).
        "page_count_column": page_counts.editor_key(calibre_db),
        # Only the switches this server offers (#1307); empty without Hardcover.
        "hardcover_exclusions": hardcover_exclusions.for_book(book.id),
    }


@api_v1.route("/books/<int:book_id>/metadata")
@login_required_if_no_ano
def get_metadata(book_id):
    guard = _require_edit()
    if guard:
        return guard
    book = _editable_book(book_id)
    if not book:
        return _err("not_found", "Book not found", 404)
    return jsonify(_editable_metadata(book))


# Editor typeahead: existing-value suggestions per metadata field, so the SPA
# editor stops spawning near-duplicate tags/series/authors from typos
# (#741, #778, #689). Each field maps to the calibre model + name-normalization
# the legacy /get_*_json routes use; reusing calibre_db.get_typeahead keeps the
# SPA's suggestions identical to the classic editor's (single source of truth).
_TYPEAHEAD_MODELS = {
    "authors": (lambda: db.Authors, ("|", ",")),
    "publishers": (lambda: db.Publishers, ("|", ",")),
    "series": (lambda: db.Series, ("", "")),
}
_TYPEAHEAD_LIMIT = 25


def _typeahead_names(field, query):
    """Suggestion names for one editor metadata field, or None for an unknown
    field. Mirrors cps/web.py's typeahead routes field-for-field."""
    query = query or ""
    if field == "tags":
        raw = calibre_db.get_typeahead(db.Tags, query, tag_filter=tags_filters())
        return [row["name"] for row in json.loads(raw)][:_TYPEAHEAD_LIMIT]
    if field == "languages":
        # Localized display names, ranked start-matches-first (same as
        # /get_languages_json) but with the editor's larger result cap.
        needle = query.lower()
        names = list(isoLanguages.get_language_names(get_locale()).values())
        ranked = [s for s in names if s.lower().startswith(needle)]
        if len(ranked) < _TYPEAHEAD_LIMIT:
            seen = set(ranked)
            ranked.extend(s for s in names if needle in s.lower() and s not in seen)
        # de-dupe preserving the start-first order
        return list(dict.fromkeys(ranked))[:_TYPEAHEAD_LIMIT]
    spec = _TYPEAHEAD_MODELS.get(field)
    if spec is None:
        return None
    model_factory, replace = spec
    raw = calibre_db.get_typeahead(model_factory(), query, replace)
    return [row["name"] for row in json.loads(raw)][:_TYPEAHEAD_LIMIT]


@api_v1.route("/metadata/typeahead/<field>")
@login_required_if_no_ano
def metadata_typeahead(field):
    """Existing-value suggestions for an editor metadata field — one of tags,
    authors, series, publishers, languages. Read-only; gated on the edit role
    (only editors open the editor, and it avoids leaking the library's full
    tag/author list to non-editors). Reuses the legacy typeahead query so both
    editors agree on what already exists (#741, #778, #689)."""
    guard = _require_edit()
    if guard:
        return guard
    names = _typeahead_names(field, request.args.get("q", ""))
    if names is None:
        return _err("invalid_request", "Unknown typeahead field", 400)
    return jsonify({"field": field, "suggestions": names})


@api_v1.route("/books/<int:book_id>/metadata", methods=["POST"])
@login_required_if_no_ano
def update_metadata(book_id):
    guard = _require_edit()
    if guard:
        return guard
    book = _editable_book(book_id)
    if not book:
        return _err("not_found", "Book not found", 404)

    data = request.get_json(silent=True) or {}
    list_mode = data.get("list_mode", "replace")
    if list_mode not in LIST_MODES:
        return _err("invalid_request", "list_mode must be 'add', 'replace' or 'remove'", 400)
    if list_mode == "remove":
        # Remove has no meaning for a single-value field, a custom column or an
        # identifier list; replacing those instead would be a silent overwrite.
        other = sorted(
            key for key in data
            if key != "list_mode" and key not in LIST_FIELD_SEPARATORS
        )
        if other:
            return _err(
                "invalid_request",
                "list_mode 'remove' applies only to authors, tags, publishers "
                "and languages; also sent: " + ", ".join(map(str, other)),
                400,
            )

    errors = {}
    for field in EDITABLE_FIELDS:
        if field not in data:
            continue
        raw = data[field]
        if list_mode == "add" and field in LIST_FIELD_SEPARATORS:
            value = _add_list_values(book, field, raw)
            if value is None:
                continue  # A no-op add must not touch modified time or metadata.
        elif list_mode == "remove" and field in LIST_FIELD_SEPARATORS:
            value = _remove_list_values(book, field, raw)
            if value is None:
                continue  # The book has none of these values: leave it untouched.
            if field == "authors" and not value:
                # edit_book_param would substitute "Unknown"; a bulk remove must
                # never strip a book of its real authorship.
                errors[field] = "A book must keep at least one author"
                continue
        else:
            value = "" if raw is None else str(raw)
        # edit_book_param reads vals['pk'] + vals['value']; checkA auto-syncs the
        # author sort key from the authors string (the inline-editor default).
        vals = {"pk": str(book_id), "value": value, "checkA": "true"}
        ok, message = _parse_edit_result(edit_book_param(field, vals))
        if not ok:
            errors[field] = message

    # Custom columns (#997). edit_book_param already has a custom_column_ branch
    # feeding edit_single_cc_data — the core the classic inline table editor has
    # always used — so this is a routing gap, not missing write support. The id
    # is checked against the real definitions first: edit_single_cc_data filters
    # by id and simply does nothing when it matches no column, which would make
    # a bad key look like a successful save.
    custom_keys = [k for k in data if isinstance(k, str) and k.startswith(CUSTOM_COLUMN_PREFIX)]
    if custom_keys:
        editable = {CUSTOM_COLUMN_PREFIX + str(c.id): c for c in _custom_column_defs()}
        for key in custom_keys:
            column = editable.get(key)
            if column is None:
                errors[key] = "Unknown or non-editable custom column"
                continue
            value, invalid = _custom_write_value(column, data[key])
            if invalid:
                errors[key] = invalid
                continue
            ok, message = _parse_edit_result(
                edit_book_param(key, {"pk": str(book_id), "value": value}))
            if not ok:
                errors[key] = message

    # Identifiers (ISBN/ASIN/…) — a list of {type, val}, reconciled against the
    # book's existing rows via the same helper the legacy editor uses (fork #580).
    if "identifiers" in data:
        raw_ids = data.get("identifiers") or []
        input_identifiers = []
        for entry in raw_ids if isinstance(raw_ids, list) else []:
            if not isinstance(entry, dict):
                continue
            id_type = str(entry.get("type") or "").strip().lower()
            id_val = str(entry.get("val") or "").strip()
            if not id_type or not id_val:
                continue  # skip blank rows (a half-filled row isn't an error)
            input_identifiers.append(db.Identifiers(id_val, id_type, book_id))
        changed, id_error = modify_identifiers(
            input_identifiers, book.identifiers, calibre_db.session)
        if id_error:
            # A duplicate type may have already queued partial add/deletes on the
            # session — discard them so a rejected payload never persists partially.
            calibre_db.session.rollback()
            errors["identifiers"] = "Duplicate identifier type — each type may appear once."
        elif changed:
            try:
                calibre_db.session.commit()
            except Exception as exc:  # noqa: BLE001 — surface as a field error, don't 500
                calibre_db.session.rollback()
                errors["identifiers"] = str(exc)

    if "hardcover_exclusions" in data:
        wanted = data["hardcover_exclusions"]
        if not isinstance(wanted, dict) or not all(isinstance(v, bool) for v in wanted.values()):
            errors["hardcover_exclusions"] = "Expected true or false for each Hardcover setting"
        elif not hardcover_exclusions.save(book_id, wanted):
            errors["hardcover_exclusions"] = "The Hardcover settings could not be saved"

    # Re-fetch so the response reflects the committed state.
    fresh = _editable_book(book_id)
    body = _editable_metadata(fresh) if fresh else {}
    if errors:
        body["errors"] = errors
    return jsonify(body)


@api_v1.route("/books/<int:book_id>/isbn-candidates", methods=["POST"])
@login_required_if_no_ano
def extract_isbn_candidates(book_id):
    """Offer valid ISBN-10s and ISBN-13s found in this book's stored text formats.

    This action is deliberately read-only. The editor may copy one suggestion
    into its unsaved identifier draft; only the existing metadata-save route
    persists that explicit choice.
    """
    guard = _require_edit()
    if guard:
        return guard
    book = _editable_book(book_id)
    if not book:
        return _err("not_found", "Book not found", 404)
    try:
        return jsonify(isbn_extract.extract_candidates(book))
    except isbn_extract.ISBNExtractionError as exc:
        messages = {
            "unsupported_storage": ("ISBN extraction is unavailable for Google Drive books", 409),
            "unsupported_platform": ("ISBN extraction is unavailable on this platform", 409),
            "sandbox_unavailable": ("ISBN extraction isolation is unavailable", 503),
            "unsafe_book_path": ("The stored book file is unavailable", 404),
            "file_unavailable": ("The stored book file is unavailable", 404),
            "scan_timeout": ("The file could not be scanned within the time limit", 422),
            "scan_failed": ("The file could not be scanned", 422),
            "scan_unavailable": ("ISBN extraction is temporarily unavailable", 503),
        }
        message, status = messages.get(
            exc.code, ("ISBN extraction is temporarily unavailable", 503)
        )
        return _err(exc.code, message, status)


@api_v1.route("/books/<int:book_id>/delete", methods=["POST"])
@login_required_if_no_ano
def delete_book(book_id):
    guard = _require_book_delete()
    if guard:
        return guard
    # Authorize against the caller's VISIBLE library, not the raw table: a user
    # with the (global) delete role but a language/tag/custom-column visibility
    # restriction must not be able to enumerate and delete a book they cannot
    # see. allow_show_archived/hidden keep their OWN archived/hidden books
    # deletable (hidden is a listing exclusion, not an access revocation — #319).
    if not _editable_book(book_id):
        return _err("not_found", "Book not found", 404)
    # delete_book_from_table re-checks the role and does the data-safe (DB-first,
    # files-last) whole-book delete + shelf cleanup. book_format="" = whole book.
    return _delete_api_response(delete_book_from_table(book_id, "", True))


@api_v1.route("/books/<int:book_id>/formats/<fmt>/delete", methods=["POST"])
@login_required_if_no_ano
def delete_format(book_id, fmt):
    """Delete a single format from a book while keeping its metadata record.

    The shared core re-checks the role, performs the sole visibility-scoped
    lookup, and stages storage deletion reversibly across the metadata commit.
    """
    guard = _require_book_delete()
    if guard:
        return guard
    return _delete_api_response(delete_book_from_table(book_id, fmt.upper(), True))


@api_v1.route("/books/<int:book_id>/convert", methods=["POST"])
@login_required_if_no_ano
def convert_format(book_id):
    """Queue a format conversion. Body: {from, to}. Reuses helper.convert_book_format."""
    guard = _require_edit()
    if guard:
        return guard
    book = _editable_book(book_id)
    if not book:
        return _err("not_found", "Book not found", 404)
    data = request.get_json(silent=True) or {}
    src = (data.get("from") or "").strip().upper()
    dst = (data.get("to") or "").strip().upper()
    if not src or not dst:
        return _err("invalid_request", "Source and target formats are required", 400)
    if src == dst:
        return _err("invalid_request", "Source and target formats are the same", 400)
    allowed_sources, allowed_targets = get_convert_options(book)
    allowed_sources = [f.upper() for f in allowed_sources]
    allowed_targets = [f.upper() for f in allowed_targets]
    if src not in allowed_sources:
        return _err("invalid_request", "Source format is not valid for conversion", 400)
    if dst not in allowed_targets:
        return _err("invalid_request", "Target format is not valid for conversion", 400)
    queued = []
    rtn = convert_book_format(book_id, config.get_book_path(), src, dst, current_user.name,
                              queued_tasks=queued)
    if rtn is None:
        # task_id matches /api/v1/tasks rows, so the book page can tell the
        # reader when the new format is ready or why it failed (#1110).
        task_id = str(queued[0].id) if queued else None
        return jsonify({"ok": True, "message": "Queued for conversion to %s" % dst,
                        "task_id": task_id})
    return _err("convert_failed", "There was an error converting this book: %s" % rtn, 400)


@api_v1.route("/books/<int:book_id>/cover", methods=["POST"])
@login_required_if_no_ano
def set_cover(book_id):
    """Replace a book's cover from an uploaded image (multipart `file`) or a
    remote URL (JSON {url}). Reuses helper.save_cover / save_cover_from_url so the
    size/format checks match the legacy edit page. The dedicated cover *picker*
    (provider candidate grid, e-reader padding preview) stays at /book/<id>/cover."""
    guard = _require_edit()
    if guard:
        return guard
    # Match the sibling endpoints in this module (and the detail endpoint the
    # edit page is opened from): a user may edit their OWN hidden or archived
    # book, so resolving with strict defaults 404s a page that opened fine.
    book = _editable_book(book_id)
    if not book:
        return _err("not_found", "Book not found", 404)

    # The per-book cover lock is a deliberate user decision, and every other
    # write path honours it -- the cover picker refuses with 409, the classic
    # editor skips the cover, and so does the ingest metadata fetch. Checked
    # BEFORE any bytes are written, so a refusal cannot leave a replaced file
    # on disk behind an error response.
    if book_cover_is_locked(book_id):
        return _err(
            "locked",
            "This book's cover is locked. Unlock it first.",
            409,
        )

    if request.files.get("file"):
        staged_cover, message = save_cover(request.files["file"], book.path)
    else:
        data = request.get_json(silent=True) or {}
        url = (data.get("url") or "").strip()
        if not url:
            return _err("invalid_request", "Provide an image file or a cover URL", 400)
        staged_cover, message = save_cover_from_url(url, book.path)

    if not staged_cover:
        return _err("cover_failed", str(message), 400)

    # A new cover IS a book change and has to be recorded as one. Writing
    # cover.jpg alone leaves Books.last_modified untouched, and that column is
    # what every cover URL is versioned by (jinjia's `last_modified` filter, the
    # /api/v1 serializers) AND what Kobo native sync re-selects on. Without this
    # the classic UI and every already-rendered SPA page kept asking for the old
    # cover URL, so the replaced cover only appeared on the one response below —
    # and with cover responses now cacheable, a stale image would survive in the
    # browser until it was evicted. cover_picker's apply path has always done
    # this; this one did not. Single source of truth: helper.mark_book_modified.
    #
    # NOT held under services.calibre_db_lock.metadata_db_write_lock, which
    # editbooks.do_edit_book and api.browse do take. That lock hard-codes
    # /config for its lock file rather than resolving the configured config dir,
    # so on an install without /config (any bare-metal deployment) acquiring it
    # raises — and adopting it here would turn a working cover upload into a 500
    # on exactly those installs. Recorded as a finding rather than papered over;
    # the fix belongs in the lock's path resolution, not in this caller.
    previous_has_cover = book.has_cover
    previous_last_modified = book.last_modified
    try:
        book.has_cover = 1
        mark_book_modified(book)
        calibre_db.session.commit()
    except Exception as exc:
        log.error("set_cover: failed to record cover change for book %s: %s", book_id, exc)
        staged_cover.discard()
        try:
            calibre_db.session.rollback()
        except Exception:
            pass
        book.has_cover = previous_has_cover
        book.last_modified = previous_last_modified
        return _err("cover_failed", "Cover save failed", 500)

    published, publish_error = staged_cover.publish()
    if not published:
        staged_cover.discard()
        book.has_cover = previous_has_cover
        book.last_modified = previous_last_modified
        try:
            calibre_db.session.commit()
        except Exception as compensation_exc:
            log.error(
                "set_cover: metadata compensation failed for book %s after "
                "publish failure %s: %s",
                book_id,
                publish_error,
                compensation_exc,
            )
            try:
                calibre_db.session.rollback()
            except Exception:
                pass
        return _err("cover_failed", "Cover save failed", 500)

    # Post-commit housekeeping, mirroring cover_picker's apply path. Runs AFTER
    # the commit on purpose: remove_synced_book writes to app.db, so doing it
    # first would leave it applied against a metadata.db change that never
    # landed. Separate try blocks — these are unrelated, and one failing must not
    # skip the other. Both are best-effort: the committed last_modified bump
    # already drives the cache-bust and Kobo's own re-selection
    # (Books.last_modified > sync_token.books_last_modified), and a resolution
    # request whose thumbnail is missing is answered from the original AND left
    # revalidating, so a browser does pick the regenerated thumbnail up.
    # #707: the cover should also be embedded into the book file, not only
    # written to cover.jpg. This QUEUES that work — log_metadata_change writes an
    # enforcement record for the metadata enforcer to consume, and it swallows
    # its own failures by design, so it expresses intent and cannot report
    # delivery. Written AFTER the commit: the enforcer reads the book back out
    # of metadata.db and re-embeds from it, so a record published ahead of the
    # transaction can be consumed against the pre-commit row — or survive a
    # rollback that means there is nothing to enforce.
    try:
        log_metadata_change(book, {'cover': True})
    except Exception as exc:
        log.error("set_cover: enforcement record failed for book %s: %s", book_id, exc)
    try:
        from .. import kobo_sync_status
        kobo_sync_status.remove_synced_book(book_id, all=True)
    except Exception as exc:
        log.error("set_cover: Kobo unsync failed for book %s: %s", book_id, exc)
    try:
        replace_cover_thumbnail_cache(book_id, book_path=book.path,
                                      last_modified=book.last_modified)
    except Exception as exc:
        log.error("set_cover: thumbnail refresh failed for book %s: %s", book_id, exc)

    # Answer with the same versioned URL shape the serializers emit, so the
    # SPA's optimistic preview and the next detail fetch agree on one URL.
    return jsonify({"ok": True, "cover_url": cover_url_for(book, "md") or
                    "/cover/%d/md?t=%d" % (book_id, int(time.time()))})


@api_v1.route("/metadata/next-series-index")
@login_required_if_no_ano
def next_series_index():
    """The number after the highest one in a series, or null when no other book
    is in it. ``book`` is the one being edited, which doesn't count (#3440)."""
    guard = _require_edit()
    if guard:
        return guard
    name = (request.args.get("series") or "").strip()
    if not name:
        return jsonify({"next": None})
    highest = (calibre_db.session.query(func.max(db.Books.series_index))
               .join(db.Books.series)
               .filter(func.lower(db.Series.name) == name.lower(),
                       db.Books.id != request.args.get("book", 0, type=int))
               .scalar())
    return jsonify({"next": None if highest is None else math.floor(float(highest)) + 1})
