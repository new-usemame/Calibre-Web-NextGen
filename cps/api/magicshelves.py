# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Magic-shelf (smart collection) read endpoints for /api/v1.

List the user's smart shelves and serve a shelf's matching books — reusing
cps/magic_shelf.build_query_from_rules (the same rule→SQL engine the legacy view
uses). Create/edit/duplicate/delete reuse the existing /magicshelf routes.
"""
from datetime import datetime, timezone

from flask import jsonify, request
from flask_babel import get_locale
from flask_babel import gettext as _
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

from . import api_v1
from .books import (MAX_SELECT_ALL_BOOKS, _rows_to_items, _selection_response,
                    _list_custom_column_data, _mark_missing_from_library)
from .. import ub, config, db, calibre_db, logger, magic_shelf
from ..cw_login import current_user
from ..services import ereader_scope
from ..custom_column_sort import (
    custom_sort_options,
    load_configured_columns,
    resolve_magic_shelf_sort,
)
from ..usermanagement import login_required_if_no_ano, user_login_required

log = logger.create()


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _uid():
    return int(current_user.id) if current_user.is_authenticated else None


def _system_template_key(shelf):
    if not getattr(shelf, 'is_system', False):
        return None
    return next((key for key, template in magic_shelf.SYSTEM_SHELF_TEMPLATES.items()
                 if template['name'] == shelf.name), None)


def _shelf_item(shelf, viewer):
    """Serialize a shelf with request-local display text.

    Built-in shelf names are canonical English database identity, while custom
    shelf names are literal user data.  The translation helper distinguishes
    them so changing locale never mutates or accidentally translates a user's
    own shelf.
    """
    is_owner = magic_shelf.is_magic_shelf_owner(shelf, viewer)
    return {
        "id": shelf.id,
        "name": magic_shelf.system_magic_shelf_display_name(shelf),
        "icon": shelf.icon or "🪄",
        "is_public": bool(shelf.is_public),
        "is_owner": is_owner,
        "is_system": bool(getattr(shelf, "is_system", False)),
        "kobo_sync": bool(getattr(shelf, "kobo_sync", False)),
        "default_sort": getattr(shelf, "default_sort", None),
        "can_edit": magic_shelf.can_edit_magic_shelf(shelf, viewer),
        "can_delete": magic_shelf.can_delete_magic_shelf(shelf, viewer),
        "can_duplicate": magic_shelf.can_duplicate_magic_shelf(shelf, viewer),
        "can_kobo_sync": magic_shelf.can_kobo_sync_magic_shelf(shelf, viewer),
        "opds_expose": bool(getattr(viewer, 'opds_only_shelves_sync', False)
                            and ub.is_opds_magic_shelf_exposed_for_user(viewer.id, shelf.id)),
        "can_hide": bool(viewer.is_authenticated and (
            (is_owner and _system_template_key(shelf) is not None)
            or (not is_owner and shelf.is_public))),
    }


@api_v1.route("/magicshelves")
@login_required_if_no_ano
def list_magic_shelves():
    """The caller's visible smart shelves — own + public, minus the ones the
    user hid via the classic "Magic Shelves Visibility" settings (#667).

    Delegates to magic_shelf.get_visible_magic_shelves_for_user so the SPA
    honours the same hidden_magic_shelf_templates filtering the classic sidebar
    (cps/__init__.py) and OPDS already apply — one source of truth. Anonymous
    callers have no user row to hide against, so they get the public shelves.

    ``?manage=1`` is the Smart shelves page: hidden shelves too, in the same
    saved order as the sidebar, because dragging there sets both (#3281).
    """
    order_mode = magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE
    uid = _uid()
    if uid is not None:
        shelves = magic_shelf.get_visible_magic_shelves_for_user(uid)
        visible_ids = {shelf.id for shelf in shelves}
        if request.args.get('manage') == '1':
            shelves = _accessible_shelves(uid)
        magic_shelf.sort_for_viewer(shelves, current_user)
        order_mode = magic_shelf.saved_order_mode(current_user)
    else:
        shelves = ub.session.query(ub.MagicShelf).filter(
            ub.MagicShelf.is_public == 1).order_by(ub.MagicShelf.name).all()
    items = [{**_shelf_item(s, current_user),
              "is_hidden": uid is not None and s.id not in visible_ids}
             for s in shelves]
    return jsonify({"items": items, "order_mode": order_mode})


def _accessible_shelves(uid):
    """Every smart shelf this user may open, hidden from navigation or not."""
    return ub.session.query(ub.MagicShelf).filter(or_(
        ub.MagicShelf.user_id == uid, ub.MagicShelf.is_public == 1)).all()


@api_v1.route("/magicshelves/order", methods=["POST"])
@user_login_required
def set_magic_shelf_order():
    """Save the caller's own smart-shelf order (#3281).

    Body: ``{"order": [shelf_id, ...]}`` for a manual order, or
    ``{"order": null}`` to go back to A to Z. It is the preference behind
    "Order Mode" on the classic profile page, so both sidebars follow it.

    Ids the caller cannot open are dropped without a word, whether the shelf
    was deleted, unshared, never existed or is somebody else's private one:
    a list loaded a minute ago must still save, and the answer must not tell
    those cases apart. Shelves missing from the list go after the listed ones.
    """
    if current_user.is_anonymous:
        # Guests share one user row, so nobody may set an order on it.
        return _err("unauthorized", "You must be signed in", 401)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "order" not in data:
        return _err("invalid_request", "order is required", 400)
    order = data["order"]
    if order is not None and (not isinstance(order, list)
                              or any(type(item) is not int for item in order)):
        return _err("invalid_request", "order must be a list of shelf ids", 400)
    try:
        shelves = _accessible_shelves(_uid())
        if order is not None:
            order = magic_shelf.normalize_magic_shelf_order(order, [s.id for s in shelves])
        magic_shelf.save_order(current_user, order)
        magic_shelf.sort_for_viewer(shelves, current_user)
        saved = [s.id for s in shelves]
        ub.session.commit()
    except SQLAlchemyError:
        ub.session.rollback()
        log.exception("Could not save smart-shelf order")
        return _err("db_error", _("Could not update shelf."), 500)
    return jsonify({"order": saved, "order_mode": magic_shelf.saved_order_mode(current_user)})


@api_v1.route("/magicshelves/rule-schema")
@user_login_required
def magic_shelf_rule_schema():
    """The engine-owned field/operator contract consumed by both editors."""
    return jsonify({**magic_shelf.build_rule_schema_for_locale(get_locale()),
                    "custom_sort_options": custom_sort_options(config)})


@api_v1.route("/magicshelf/<int:shelf_id>")
@login_required_if_no_ano
def magic_shelf_books(shelf_id):
    """Books matching a smart shelf's rules (paginated)."""
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if shelf is None:
        return _err("not_found", "Smart shelf not found", 404)
    uid = _uid()
    if shelf.user_id != uid and not shelf.is_public:
        return _err("forbidden", "You are not allowed to view this shelf", 403)

    select_all = request.args.get("select_all", "").strip().lower() in (
        "1", "true", "yes", "on"
    )
    page = 1 if select_all else max(1, request.args.get("page", 1, type=int))
    # The SPA sends rows x measured columns (#980). Bound a hand-made value the
    # way the author/series lists do: SQLite reads LIMIT -1 as "every match".
    per_page = (MAX_SELECT_ALL_BOOKS + 1 if select_all else max(1, min(200, request.args.get(
        "per_page", config.config_books_per_page, type=int
    ))))
    configured_sort_columns = load_configured_columns(config)
    resolved_sort = resolve_magic_shelf_sort(
        request.args.get("sort") or shelf.default_sort or "new", config, configured_sort_columns
    )
    sort_options = custom_sort_options(config, configured_sort_columns)

    try:
        # "Currently reading" on a shared shelf is what its owner is reading,
        # as in the classic view (#2719).
        query_filter = magic_shelf.build_query_from_rules(shelf.rules, user_id=shelf.user_id)
    except Exception:
        log.error("Bad magic-shelf rules for shelf %s", shelf_id, exc_info=True)
        query_filter = None
    shelf_item = _shelf_item(shelf, current_user)
    if query_filter is None:
        if select_all:
            return _selection_response([], 0)
        return jsonify({**shelf_item,
                        "rules": shelf.rules or {"condition": "AND", "rules": []},
                        "items": [], "page": 1,
                        "per_page": per_page, "total": 0,
                        "sort": resolved_sort.key,
                        "sort_persistable": resolved_sort.persistable,
                        "custom_sort_options": sort_options})

    series_join = (db.books_series_link, db.Books.id == db.books_series_link.c.book, db.Series)
    entries, _random, pagination = calibre_db.fill_indexpage(
        page, per_page, db.Books, query_filter, list(resolved_sort.order_by),
        True, config.config_read_column, *series_join, *resolved_sort.join,
        ids_only=select_all,
        allow_show_global=magic_shelf.shows_whole_library(shelf, current_user))
    if select_all:
        return _selection_response(entries, pagination.total_count)
    custom_column_definitions, _custom_values = _list_custom_column_data([])
    return jsonify({
        **shelf_item,
        # rules included so the builder can load this shelf for editing
        "rules": shelf.rules or {"condition": "AND", "rules": []},
        "items": _mark_missing_from_library(_rows_to_items(entries), shelf),
        "custom_column_definitions": custom_column_definitions,
        "sort": resolved_sort.key,
        "sort_persistable": resolved_sort.persistable,
        "custom_sort_options": sort_options,
        "page": pagination.page, "per_page": pagination.per_page, "total": pagination.total_count,
    })


@api_v1.route("/magicshelf/<int:shelf_id>/kobo-sync", methods=["POST"])
@user_login_required
def set_magic_shelf_kobo_sync(shelf_id):
    """Flip a smart shelf's Kobo-sync mark (#870).

    The classic /magicshelf/<id>/edit route only accepts a whole-shelf save
    (name + icon + rules + flags), so the SPA's shelf view had no way to toggle
    this one flag without round-tripping the rule set. This is that narrow
    write; everything downstream (collection materialisation, DeletedTag
    tombstones) is already wired in cps/kobo.py.

    Owner-only: cps/kobo.py selects magic shelves by ``user_id == current_user``,
    so marking someone else's public shelf could never sync to your device.
    ``last_modified`` is bumped on every flip because the Kobo tag/tombstone
    payloads carry it as the change timestamp — without it a device that
    already synced would ignore the change.
    """
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if shelf is None:
        return _err("not_found", "Smart shelf not found", 404)
    if not magic_shelf.can_kobo_sync_magic_shelf(shelf, current_user):
        return _err("forbidden", "You are not allowed to edit this shelf", 403)
    if not ereader_scope.shelf_marks_enabled(config):
        return _err("forbidden", "E-reader sync is not enabled on this server", 403)

    data = request.get_json(silent=True)
    # A JSON boolean, not Python truthiness: bool("false") is True, so coercing
    # would let {"kobo_sync": "false"} perform the opposite write. A top-level
    # scalar body (`42`) would also raise on the membership test, so require a
    # mapping before looking inside it.
    if not isinstance(data, dict) or "kobo_sync" not in data:
        return _err("invalid_request", "kobo_sync is required", 400)
    if not isinstance(data["kobo_sync"], bool):
        return _err("invalid_request", "kobo_sync must be a boolean", 400)
    enabled = data["kobo_sync"]

    shelf.kobo_sync = enabled
    shelf.last_modified = datetime.now(timezone.utc)
    try:
        ub.session.commit()
    except SQLAlchemyError:
        # ub.session is a long-lived global session, so a commit that fails
        # without a rollback leaves it in a pending-rollback state that breaks
        # unrelated later requests. Catch the whole family, never just the two
        # we happened to think of. The driver error is logged, not returned —
        # it can carry schema and environment detail.
        ub.session.rollback()
        log.exception("magic shelf %s: kobo_sync commit failed", shelf_id)
        return _err("db_error", "Could not update shelf", 500)

    body = {"id": shelf.id, "kobo_sync": enabled}
    # Mirror of the classic edit route: intent is stored, but it stays inert
    # until an admin enables the magic-shelf half of Kobo sync (#359).
    if enabled and not config.config_kobo_sync_magic_shelves:
        body["warning"] = ereader_scope.magic_shelves_off_warning()
    return jsonify(body)


@api_v1.route("/magicshelves/<int:shelf_id>/visibility", methods=["POST"])
@user_login_required
def set_magic_shelf_visibility(shelf_id):
    """Use the Classic profile preference, with restoration from the overview."""
    shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if shelf is None:
        return _err("not_found", _("Smart shelf not found."), 404)
    owner = magic_shelf.is_magic_shelf_owner(shelf, current_user)
    if not owner and not shelf.is_public:
        return _err("forbidden", _("You are not allowed to view this shelf"), 403)
    template_key = _system_template_key(shelf) if owner else None
    if owner and template_key is None:
        return _err("invalid_request", _("You cannot hide your own shelves. Delete them instead if you don't want them."), 400)
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('visible'), bool):
        return _err("invalid_request", _("visible must be a boolean"), 400)
    identity = {"template_key": template_key} if template_key else {"shelf_id": shelf_id}
    rows = ub.session.query(ub.HiddenMagicShelfTemplate).filter_by(
        user_id=current_user.id, **identity)
    try:
        if data['visible']:
            rows.delete(synchronize_session=False)
        elif rows.first() is None:
            ub.session.add(ub.HiddenMagicShelfTemplate(user_id=current_user.id, **identity))
        ub.session.commit()
    except SQLAlchemyError:
        ub.session.rollback()
        log.exception("Could not save smart-shelf visibility")
        return _err("db_error", _("Could not update shelf."), 500)
    return jsonify({"id": shelf_id, "is_hidden": not data['visible']})
