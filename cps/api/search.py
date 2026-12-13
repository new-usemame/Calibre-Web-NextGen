# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Advanced search endpoints for /api/v1.

Reuses cps/search.py's build_adv_search_query (the same query builder the HTML
advanced-search view uses) so the structured search behaves identically across
the legacy UI and the SPA.
"""
import re
from datetime import datetime
from operator import eq, ge, le

from ..unicode_collation import locale_sort_key
from flask import jsonify, request
from flask_babel import gettext as _
from sqlalchemy import func, or_

from . import api_v1
from .books import (MAX_SELECT_ALL_BOOKS, _can_browse_global, _mark_library_membership,
                    _rows_to_items, _selection_response, _sort_context, _with_sort)
from .. import calibre_db, config, db, ub, user_library
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
from ..search import build_adv_search_query

# SPA read-status value -> the term value build_adv_search_query expects.
_READ_STATUS = {"all": "Any", "read": "True", "unread": "False",
                "in_progress": "in_progress", "did_not_finish": "did_not_finish",
                "on_hold": "on_hold"}
_SHELF_COUNT_OPERATORS = {"exactly": (eq, "="), "at_least": (ge, "≥"), "at_most": (le, "≤")}


def _parse_shelf_count(value):
    if value is None:
        return None
    operator = value.get("operator") if isinstance(value, dict) else None
    count = value.get("count") if isinstance(value, dict) else None
    if (not isinstance(operator, str) or operator not in _SHELF_COUNT_OPERATORS
            or type(count) is not int or not 0 <= count <= 2**31 - 1):
        raise ValueError(_("Choose a shelf count comparison and a non-negative whole number."))
    return operator, count


def _filter_shelf_count(query, shelf_count):
    if shelf_count is None:
        return query
    operator, count = shelf_count
    visibility = ub.Shelf.is_public == 1
    if current_user.is_authenticated and not current_user.is_anonymous:
        visibility = or_(visibility, ub.Shelf.user_id == int(current_user.id))
    counts = (calibre_db.session.query(
        ub.BookShelf.book_id,
        func.count(ub.BookShelf.shelf.distinct()).label("shelf_count"),
    ).join(ub.Shelf, ub.Shelf.id == ub.BookShelf.shelf)
      .filter(visibility)
      .group_by(ub.BookShelf.book_id)
      .subquery())
    compare, _symbol = _SHELF_COUNT_OPERATORS[operator]
    return query.outerjoin(counts, counts.c.book_id == db.Books.id).filter(
        compare(func.coalesce(counts.c.shelf_count, 0), count)
    )


def search_scope(value):
    """The library an advanced search covers: None for the user's own library,
    ``global`` for the whole archive, ``unowned`` for the archive minus their
    library (#3028). Raises ValueError for anything else and PermissionError
    when the user may not browse the archive."""
    if value in (None, ""):
        return None
    if value not in ("global", "unowned"):
        raise ValueError("scope must be 'global' or 'unowned'")
    if not _can_browse_global():
        raise PermissionError("Global library access required")
    return value


def scoped_adv_search_query(term, scope):
    """``build_adv_search_query`` over the books ``scope`` names."""
    if scope is None:
        return build_adv_search_query(term)
    query, criteria = build_adv_search_query(term, allow_show_global=True)
    if scope == "unowned":
        query = query.filter(user_library.global_missing_filter(current_user, cdb=calibre_db))
    return query, criteria


def _as_str_list(value):
    """Coerce an incoming JSON value to a list of strings (ids/format codes).
    The query builders iterate these, so a missing field must become []."""
    if not value:
        return []
    if not isinstance(value, list):
        value = [value]
    return [str(v) for v in value]


# Custom-column datatypes the shared builder can search, and the form field each
# one posts (mirrors search_form.html). Composite columns have no input there.
_CC_RANGE = {"int": ("_low", "_high"), "float": ("_low", "_high"), "datetime": ("_start", "_end")}
_CC_SINGLE = {"bool", "text", "series", "comments", "enumeration", "rating"}
_CC_KEY = re.compile(r"^custom_column_(\d+)(_low|_high|_start|_end)?$")
# The New UI's Yes/No choices -> the values the builder expects. "Empty" (flag
# never set) is "" there, which a URL or JSON form would read as "unset".
_CC_BOOL = {"Any": "Any", "True": "True", "False": "False", "Empty": ""}


def _custom_value(datatype, suffix, raw):
    """The builder-ready value for one custom-column field, or None to drop it.

    The builder parses dates with strptime and ratings with float(), so a
    malformed value that reached it would 500 the whole search; the classic
    form's inputs can't produce one, but a URL or a saved default view can."""
    text = str(raw).strip()
    if not text:
        return None
    if datatype in _CC_RANGE:
        if suffix not in _CC_RANGE[datatype]:
            return None
        try:
            if datatype == "datetime":
                datetime.strptime(text, "%Y-%m-%d")
                return text
            return int(text) if datatype == "int" else float(text)
        except ValueError:
            return None
    if suffix:
        return None
    if datatype == "bool":
        return _CC_BOOL.get(text)
    if datatype == "rating":
        try:
            stars = float(text)
        except ValueError:
            return None
        return text if 0 < stars <= 5 else None
    return text


def _custom_terms(value, columns):
    """Translate the SPA's ``custom`` map ({"custom_column_<id>[_low|_high|
    _start|_end]": value}) into builder term keys. Only columns the user may
    see (``columns``) and the field shapes their datatype has are accepted."""
    if not isinstance(value, dict):
        return {}
    datatypes = {c.id: c.datatype for c in columns
                 if c.datatype in _CC_SINGLE or c.datatype in _CC_RANGE}
    out = {}
    for key, raw in value.items():
        match = _CC_KEY.match(str(key))
        if not match or raw is None:
            continue
        datatype = datatypes.get(int(match.group(1)))
        if datatype is None:
            continue
        parsed = _custom_value(datatype, match.group(2) or "", raw)
        if parsed is not None:
            out[key] = parsed
    return out


def _json_to_term(data, columns=()):
    """Translate the SPA's JSON search payload into the ``term`` dict shape that
    build_adv_search_query consumes (mirrors the HTML form field names)."""
    return {
        "title": data.get("title", "") or "",
        "authors": data.get("authors", "") or "",
        "publisher": data.get("publisher", "") or "",
        "comments": data.get("comments", "") or "",
        "publishstart": data.get("publishstart", "") or "",
        "publishend": data.get("publishend", "") or "",
        # NB: build_adv_search_query maps ratinghigh->rating_low internally
        # (an upstream quirk we preserve for parity); pass through verbatim.
        "ratinghigh": data.get("rating_high", "") or "",
        "ratinglow": data.get("rating_low", "") or "",
        "read_status": _READ_STATUS.get(data.get("read_status", "all"), "Any"),
        "include_tag": _as_str_list(data.get("include_tag")),
        "exclude_tag": _as_str_list(data.get("exclude_tag")),
        "include_serie": _as_str_list(data.get("include_serie")),
        "exclude_serie": _as_str_list(data.get("exclude_serie")),
        "include_language": _as_str_list(data.get("include_language")),
        "exclude_language": _as_str_list(data.get("exclude_language")),
        "include_extension": _as_str_list(data.get("include_extension")),
        "exclude_extension": _as_str_list(data.get("exclude_extension")),
        "include_shelf": _as_str_list(data.get("include_shelf")),
        "exclude_shelf": _as_str_list(data.get("exclude_shelf")),
        **_custom_terms(data.get("custom"), columns),
    }


def _humanize_bool_criteria(criteria, columns):
    """The shared builder renders a Yes/No column criterion with its raw term
    value ("Finished: True", or "Finished: " for a never-set flag). Show the
    choice the user made instead. Display only; segment-exact, so a text
    column's criterion that happens to read "True" is untouched."""
    names = [c.name for c in columns if c.datatype == "bool"]
    if not criteria or not names:
        return criteria
    shown = {"True": _("Yes"), "False": _("No"), "": _("Empty")}
    labels = {"{}: {}".format(name, raw): "{}: {}".format(name, label)
              for name in names for raw, label in shown.items()}
    return " + ".join(labels.get(part, part) for part in criteria.split(" + "))


def _custom_column_options(columns):
    """The searchable custom columns, in the order the classic form lists them."""
    out = []
    for c in columns:
        if c.datatype not in _CC_SINGLE and c.datatype not in _CC_RANGE:
            continue
        entry = {"id": c.id, "name": c.name, "datatype": c.datatype}
        if c.datatype == "enumeration":
            try:
                entry["enum_values"] = list(c.get_display_dict().get("enum_values") or [])
            except (TypeError, ValueError, AttributeError):
                entry["enum_values"] = []
        out.append(entry)
    return out


@api_v1.route("/search/options")
@login_required_if_no_ano
def search_options():
    """Picker options for the advanced-search form, in the exact id shape the
    query builder expects: tags/series by row id, languages by row id (NOT
    lang_code — that's what adv_search_language filters on), formats by code."""
    tags = (calibre_db.session.query(db.Tags)
            .order_by(locale_sort_key(db.Tags.name), db.Tags.name, db.Tags.id).all())
    series = (calibre_db.session.query(db.Series)
              .order_by(locale_sort_key(db.Series.sort), db.Series.sort, db.Series.id).all())
    languages = (calibre_db.session.query(db.Languages).all())
    formats = (calibre_db.session.query(db.Data.format).distinct().order_by(db.Data.format).all())

    from .. import isoLanguages
    from flask_babel import get_locale
    lang_items = []
    for lang in languages:
        try:
            name = isoLanguages.get_language_name(get_locale(), lang.lang_code)
        except Exception:
            name = lang.lang_code
        lang_items.append({"id": lang.id, "name": name})
    lang_items.sort(key=lambda x: x["name"].lower())

    return jsonify({
        "tags": [{"id": t.id, "name": t.name} for t in tags],
        "series": [{"id": s.id, "name": s.name} for s in series],
        "languages": lang_items,
        "formats": [row[0] for row in formats if row[0]],
        "custom_columns": _custom_column_options(
            calibre_db.get_cc_columns(config, filter_config_custom_read=True)),
    })


@api_v1.route("/search/advanced", methods=["POST"])
@login_required_if_no_ano
def advanced_search():
    data = request.get_json(silent=True) or {}
    try:
        shelf_count = _parse_shelf_count(data.get("shelf_count"))
    except ValueError as error:
        return jsonify({"error": {"code": "invalid_shelf_count", "message": str(error)}}), 400
    try:
        scope = search_scope(data.get("scope"))
    except ValueError as error:
        return jsonify({"error": {"code": "invalid_scope", "message": str(error)}}), 400
    except PermissionError as error:
        return jsonify({"error": {"code": "forbidden", "message": str(error)}}), 403
    select_all = bool(data.get("select_all"))
    page = max(1, int(data.get("page", 1) or 1))
    per_page = int(data.get("per_page", config.config_books_per_page) or config.config_books_per_page)
    if select_all:
        page = 1
        per_page = MAX_SELECT_ALL_BOOKS + 1
    sort_context = _sort_context(data.get("sort", "new"))

    columns = calibre_db.get_cc_columns(config, filter_config_custom_read=True)
    term = _json_to_term(data, columns)
    query, criteria = scoped_adv_search_query(term, scope)
    query = _filter_shelf_count(query, shelf_count)
    # build_adv_search_query always adds a BookShelf outerjoin (shelf include/
    # exclude support), so a book on N shelves yields N identical result rows.
    # DISTINCT collapses them — the selected (Books, is_archived, read_status)
    # tuple is identical per book — so total and items agree.
    if sort_context["join"]:
        query = query.outerjoin(*sort_context["join"])
    query = query.distinct().order_by(*sort_context["order"])

    total = query.count()
    if select_all:
        ids = [row[0] for row in query.with_entities(db.Books.id).distinct().limit(per_page).all()]
        return _selection_response(ids, total)
    rows = query.offset((page - 1) * per_page).limit(per_page).all()

    # build_adv_search_query returns the criteria summary as a joined string when
    # any filter ran, or an empty list when none did — normalize to a string.
    criteria_str = criteria if isinstance(criteria, str) else ""
    # The shared builder renders the read-status criterion as the raw term value
    # ("Read Status = 'True'/'False'"); humanize it for the summary line. Display
    # only — English best-effort; the structured filter itself is unaffected.
    criteria_str = (criteria_str
                    .replace("Read Status = 'True'", "Read")
                    .replace("Read Status = 'False'", "Unread"))
    criteria_str = _humanize_bool_criteria(criteria_str, columns)
    if shelf_count is not None:
        operator, count = shelf_count
        _compare, symbol = _SHELF_COUNT_OPERATORS[operator]
        shelf_criteria = _("Regular shelves %(symbol)s %(count)s", symbol=symbol, count=count)
        criteria_str = " + ".join(filter(None, (criteria_str, shelf_criteria)))

    items = _rows_to_items(rows)
    if scope is not None:
        _mark_library_membership(items)
    return jsonify(_with_sort({
        "items": items,
        "page": page,
        "per_page": per_page,
        "total": total,
        "criteria": criteria_str,  # human-readable "you searched for…" summary
    }, sort_context))
