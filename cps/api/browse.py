# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Entity-list browse endpoints for /api/v1."""
import re

from ..unicode_collation import locale_sort_key
from flask import abort, jsonify, request
from flask_babel import gettext as _
from sqlalchemy import Float, cast, func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import aliased, lazyload, load_only

from . import api_v1
from .serializers import cover_url_for
from .. import calibre_db, constants, db, helper, logger, tag_hierarchy
from ..cw_login import current_user
from ..services import change_sets
from ..services.calibre_db_lock import metadata_db_write_lock
from ..usermanagement import login_required_if_no_ano


@api_v1.route("/authors")
@login_required_if_no_ano
def list_authors():
    return _list_browse_entities(db.Authors, db.books_authors_link, 'author', authors=True)


@api_v1.route("/series")
@login_required_if_no_ano
def list_series():
    return _list_browse_entities(db.Series, db.books_series_link, 'series')


def _list_browse_entities(entity, link, foreign_key, authors=False, order_column=None):
    """Filter grouped book counts before paging; legacy callers omit limit."""
    try:
        values = {}
        for key, minimum, maximum in (('limit', 1, 500), ('offset', 0, None), ('min_count', 1, None)):
            raw = request.args.get(key)
            if raw is not None:
                if not raw.isascii() or not raw.isdecimal():
                    raise ValueError(key)
                value = int(raw)
                if value < minimum or (maximum is not None and value > maximum):
                    raise ValueError(key)
                values[key] = value
        # Reject ambiguous repeated parameters, including q on the legacy path.
        if any(len(request.args.getlist(key)) > 1 for key in ('limit', 'offset', 'q', 'min_count')):
            raise ValueError('Repeated browse parameter')
        needle = request.args.get('q', '')
        if '\x00' in needle:
            raise ValueError('Invalid name filter')
    except ValueError:
        return jsonify({"error": {"code": "bad_request", "message": "Invalid browse parameters"}}), 400

    count = func.count(link.c.book)
    visible_books = calibre_db.common_filters()
    base = (calibre_db.session.query(entity, count.label('count'))
            .join(link)
            .join(db.Books)
            .filter(visible_books)
            .group_by(link.c[foreign_key]))
    query = base
    if needle:
        displayed_name = func.replace(entity.name, '|', ',') if authors else entity.name
        # SQLAlchemy's SQLite REGEXP handles Unicode case, without the accent
        # transliteration of this database's custom lower(). Escape the input
        # so punctuation (including SQL LIKE wildcards) stays literal. Words
        # match in any order: "Brandon Sanderson" is also "Sanderson, Brandon".
        for word in needle.split() or [needle]:
            query = query.filter(displayed_name.regexp_match('(?i)' + re.escape(word)))
    if 'min_count' in values:
        # SQLite counts are signed 64-bit integers, even for a larger input.
        query = query.having(count >= min(values['min_count'], 2**63 - 1))

    def total_rows(grouped):
        return calibre_db.session.query(func.count()).select_from(
            grouped.with_entities(entity.id).subquery()).scalar()

    order = entity.sort if order_column is None else order_column
    response = {}
    ordered = query.order_by(locale_sort_key(order), order, entity.id)
    if 'limit' in values:
        total = total_rows(query)
        unfiltered_total = total_rows(base) if needle or 'min_count' in values else total
        offset = values.get('offset', 0)
        next_offset = offset + values['limit']
        response.update(total=total, unfiltered_total=unfiltered_total,
                        next_offset=next_offset if next_offset < total else None)
        if offset >= total:
            return dict(response, items=[])
        ordered = ordered.limit(values['limit']).offset(offset)
    if entity is db.Series and 'limit' in values:
        response['items'] = _series_page_items(ordered, visible_books)
    else:
        response['items'] = [{"id": row.id, "name": row.name.replace('|', ',') if authors else row.name,
                              "count": books} for row, books in ordered.all()]
    return response


def _series_page_items(query, visible_books):
    # Pick from the same book scope as the count, only for series on this page.
    page = query.subquery()
    cover = aliased(db.Books)
    cover_id = (select(db.Books.id)
                .join(db.books_series_link)
                .where(db.books_series_link.c.series == page.c.id, visible_books, db.Books.has_cover == 1)
                .order_by(cast(db.Books.series_index, Float), db.Books.id)
                .limit(1).scalar_subquery())
    rows = (calibre_db.session.query(page.c.id, page.c.name, page.c.count, cover)
            .select_from(page)
            .outerjoin(cover, cover.id == cover_id)
            .options(load_only(cover.id, cover.has_cover, cover.last_modified), lazyload('*'))
            .order_by(locale_sort_key(page.c.sort), page.c.sort, page.c.id).all())
    items = []
    for series_id, name, count, book in rows:
        item = {"id": series_id, "name": name, "count": count}
        if book is not None:
            item['cover_url'] = cover_url_for(book, 'sm')
        items.append(item)
    return items


@api_v1.route("/tags")
@login_required_if_no_ano
def list_tags():
    rows = (calibre_db.session.query(db.Tags, func.count('books_tags_link.book').label('count'))
            .join(db.books_tags_link)
            .join(db.Books)
            .filter(calibre_db.common_filters())
            .group_by(db.Tags.id)
            .order_by(locale_sort_key(db.Tags.name), db.Tags.name, db.Tags.id)
            .all())
    items = [{"id": t.id, "name": t.name, "count": cnt} for t, cnt in rows]
    return {"items": items}


@api_v1.route("/tags/tree")
@login_required_if_no_ano
def tag_tree():
    """Configured built-in tag groups; the flat maintenance API stays intact."""
    if not current_user.check_visibility(constants.SIDEBAR_CATEGORY):
        abort(404)
    try:
        tree = tag_hierarchy.read_tree(calibre_db)
    except (SQLAlchemyError, ValueError, TypeError):
        abort(503, description=_("Tag hierarchy temporarily unavailable. Please try again."))
    return jsonify({"hierarchical": tree.hierarchical, "items": tree.items})


def _require_metadata_editor():
    """Return an error response when the caller may not edit metadata, else None."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return jsonify({"error": {"code": "unauthorized", "message": _("You must be signed in")}}), 401
    if not current_user.role_edit():
        return jsonify({"error": {"code": "forbidden", "message": _("You are not allowed to edit metadata")}}), 403
    return None


def _rename_or_merge(model, link_attr, obj_id, name, merge, messages):
    """Rename one calibre list value (tag, publisher) for every linked book.

    ``model`` is the calibre table, ``link_attr`` the ``Books`` relationship
    that holds it, ``messages`` the translated texts for this kind of value
    (``not_found``, ``exists``). A name collision is the de-duplication case
    (#973), not merely an error: renaming a value onto its near-duplicate is
    how you consolidate the two. So the 409 carries the conflicting value (id,
    name, how many books it holds) and the caller can repeat the request with
    ``merge: true`` to fold this value into it. The merge stays opt-in and must
    be boolean ``true``: folding two values together destroys the distinction
    between them, so a typo that happens to match an existing value must not
    silently consume it.

    The History entry, and the rule when an admin asked for one, are recorded
    before the lock is released: two renames in a row must store their rules
    in the order the books changed.
    """
    add_rule = _wants_rule()
    with metadata_db_write_lock():
        obj = calibre_db.session.get(model, obj_id)
        if obj is None:
            return jsonify({"error": {"code": "not_found", "message": messages["not_found"]}}), 404
        if obj.name == name:
            return jsonify({"id": obj.id, "name": obj.name})

        # Recheck under the process-shared writer lock so two Flask workers
        # cannot both pass the uniqueness check before either commits.
        # SQL lowers both sides: the app's lower() also drops accents (db.lcase),
        # so against Python's lower() an existing "Éditions" was never found.
        # An exact match comes first, since "Editions" may exist beside it.
        duplicate = (calibre_db.session.query(model)
                     .filter(func.lower(model.name) == func.lower(name), model.id != obj_id)
                     .order_by((model.name == name).desc())
                     .first())
        if duplicate is not None and not merge:
            # The count is the raw link count, i.e. the true blast radius of the
            # merge this 409 is offering — deliberately not narrowed by
            # common_filters(), which would under-report what actually moves.
            # Counted in the database: len(duplicate.books) would load every
            # book of a large publisher or tag only to count them.
            holding = (calibre_db.session.query(func.count(db.Books.id))
                       .join(getattr(db.Books, link_attr)).filter(model.id == duplicate.id).scalar())
            return jsonify({"error": {
                "code": "conflict",
                "message": messages["exists"],
                "conflict": {"id": duplicate.id, "name": duplicate.name, "count": holding},
            }}), 409

        # Materialize the exact linked-book set while association writers are
        # excluded, then mutate and dirty that same set in one transaction.
        affected_books = list(obj.books)
        old_name = obj.name
        before = {b.id: [v.name for v in getattr(b, link_attr)] for b in affected_books}
        try:
            if duplicate is not None:
                # Merge: move every book off this value onto the survivor, whose
                # own spelling wins, then drop the now-empty value. A book already
                # carrying both must end up with one link, not two.
                for book in affected_books:
                    linked = getattr(book, link_attr)
                    if duplicate not in linked:
                        linked.append(duplicate)
                    linked.remove(obj)
                    helper.mark_book_modified(book, metadata_only=True)
                calibre_db.session.delete(obj)
                result = {"id": duplicate.id, "name": duplicate.name,
                          "merged": True, "books": len(affected_books)}
            else:
                obj.name = name
                if hasattr(obj, "sort"):
                    obj.sort = name
                for book in affected_books:
                    helper.mark_book_modified(book, metadata_only=True)
                result = {"id": obj.id, "name": obj.name}
            calibre_db.session.commit()
        except IntegrityError:
            calibre_db.session.rollback()
            return jsonify({"error": {"code": "conflict", "message": messages["exists"]}}), 409
        except Exception:
            calibre_db.session.rollback()
            raise

        # The commit expired every book. Read them again in batches, or each one
        # costs ten queries of its own when its values are listed below.
        change_sets.load_books(calibre_db.session, list(before))
        journal = [{"book_id": b.id, "field": link_attr, "old": before[b.id],
                    "new": [v.name for v in getattr(b, link_attr)]} for b in affected_books]
        rule = None
        if add_rule:
            def rule(vm, session, user_id):
                vm.record_rename(session, link_attr, old_name, result["name"], user_id)
        recorded = _record_page_edit(link_attr, journal, rule, old_name)
        if recorded is not None:
            result["rule"] = recorded

    # File-level enforcement is best-effort and must only be queued after the
    # database transaction succeeds. Every linked book now carries the surviving
    # name (or, after a merge, no longer carries the one that was folded in).
    for book in affected_books:
        helper.log_metadata_change(
            book, {link_attr: ", ".join(item.name for item in getattr(book, link_attr))})
    return jsonify(result)


log = logger.create()


def _wants_rule():
    """The Tags and Publishers pages' "Also add a rule" box. Honoured for admins only: the
    value map is admin-managed, so an editor's rename stays a one-off edit."""
    payload = request.get_json(silent=True)
    asked = (isinstance(payload, dict) and payload.get("add_rule") is True) or request.args.get("add_rule") == "1"
    return asked and bool(getattr(current_user, "role_admin", lambda: False)())


def _record_page_edit(field, journal, rule=None, subject=None):
    """Store a Tags or Publishers page edit as an applied change set, so the clean-up page's
    History lists it and Undo can reverse it. When ``rule`` is given (an admin
    ticked "Also add a rule"), the rule goes into the value map in the same
    commit. Best-effort: the edit itself has already succeeded and is never
    failed here. Returns the edited value's rule as stored, or None."""
    from .. import ub
    try:
        from ..services import change_sets as cs
        from ..services import value_map as vm
        user_id = getattr(current_user, "id", None)
        rule_changes, recorded = [], None
        if rule is not None:
            before = vm.rules_snapshot(ub.session, field)
            rule(vm, ub.session, user_id)
            after = vm.rules_snapshot(ub.session, field)
            rule_changes = cs.rule_diff(field, before, after)
            # The edited value's own rule first; rules that pointed at it after.
            rule_changes.sort(key=lambda rc: vm.fold(rc["incoming"]) != vm.fold(subject or ""))
            # From the stored map, not the diff: the rule may have been there already.
            stored = after.get(vm.fold(subject or ""))
            recorded = {"incoming": stored[0], "targets": stored[1]} if stored else None
        if journal or rule_changes:
            cs.record_applied(ub.session, f"{field}_page", user_id, list(journal), rule_changes)
        return recorded
    except Exception as error:
        log.warning("Clean-up history not updated after a %s page edit: %s", field, error)
        try:
            ub.session.rollback()
        except Exception:
            pass
        return None


def _read_new_name(empty_message, type_message, comma_message=None):
    """``(name, merge, None)`` from the request body, or ``(None, None, error)``."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("name"), str):
        return None, None, (jsonify({"error": {"code": "invalid_request", "message": type_message}}), 400)
    name = payload["name"].strip()
    if not name:
        return None, None, (jsonify({"error": {"code": "invalid_request", "message": empty_message}}), 400)
    if comma_message and "," in name:
        return None, None, (jsonify({"error": {"code": "invalid_request", "message": comma_message}}), 400)
    return name, payload.get("merge") is True, None


@api_v1.route("/tags/<int:tag_id>", methods=["POST"])
@login_required_if_no_ano
def rename_tag(tag_id):
    """Rename one existing Calibre tag for every linked book (#973).

    See ``_rename_or_merge`` for the merge semantics.
    """
    guard = _require_metadata_editor()
    if guard is not None:
        return guard
    name, merge, error = _read_new_name(
        _("Tag name cannot be empty"), _("Tag name must be text"), _("Tag name cannot contain commas"))
    if error is not None:
        return error
    return _rename_or_merge(db.Tags, "tags", tag_id, name, merge, {
        "not_found": _("Tag not found"),
        "exists": _("A tag with that name already exists"),
    })


@api_v1.route("/publishers/<int:publisher_id>", methods=["POST"])
@login_required_if_no_ano
def rename_publisher(publisher_id):
    """Rename one existing Calibre publisher for every linked book; same
    semantics as tags, including the opt-in merge on a name collision."""
    guard = _require_metadata_editor()
    if guard is not None:
        return guard
    name, merge, error = _read_new_name(
        _("Publisher name cannot be empty"), _("Publisher name must be text"))
    if error is not None:
        return error
    return _rename_or_merge(db.Publishers, "publishers", publisher_id, name, merge, {
        "not_found": _("Publisher not found"),
        "exists": _("A publisher with that name already exists"),
    })


@api_v1.route("/tags/<int:tag_id>", methods=["DELETE"])
@login_required_if_no_ano
def delete_tag(tag_id):
    """Remove one Calibre tag from every book that carries it (#973).

    The Tag view offered no way to get rid of a tag at all — not from the list
    and not from the tag's own page — so a mistyped or obsolete tag was
    permanent. Only the tag is deleted; the books it pointed at are untouched
    apart from losing it.
    """
    guard = _require_metadata_editor()
    if guard is not None:
        return guard

    add_rule = _wants_rule()
    with metadata_db_write_lock():
        tag = calibre_db.session.get(db.Tags, tag_id)
        if tag is None:
            return jsonify({"error": {"code": "not_found", "message": _("Tag not found")}}), 404

        name = tag.name
        affected_books = list(tag.books)
        before = {b.id: [t.name for t in b.tags] for b in affected_books}
        try:
            for book in affected_books:
                book.tags.remove(tag)
                helper.mark_book_modified(book, metadata_only=True)
            calibre_db.session.delete(tag)
            calibre_db.session.commit()
        except Exception:
            calibre_db.session.rollback()
            return jsonify({"error": {"code": "server_error",
                                      "message": _("Tag could not be deleted")}}), 500

        # The commit expired every book. Read them again in batches, or each one
        # costs ten queries of its own when its values are listed below.
        change_sets.load_books(calibre_db.session, list(before))
        # Recorded under the same lock as the delete, see _rename_or_merge.
        journal = [{"book_id": b.id, "field": "tags", "old": before[b.id], "new": [t.name for t in b.tags]}
                   for b in affected_books]
        rule = (lambda vm, s, uid: vm.record_delete(s, "tags", name, uid)) if add_rule else None
        recorded = _record_page_edit("tags", journal, rule, name)

    for book in affected_books:
        helper.log_metadata_change(book, {"tags": ", ".join(item.name for item in book.tags)})
    result = {"id": tag_id, "name": name, "deleted": True, "books": len(affected_books)}
    if recorded is not None:
        result["rule"] = recorded
    return jsonify(result)


@api_v1.route("/publishers")
@login_required_if_no_ano
def list_publishers():
    # Calibre leaves publishers.sort empty, so publishers order by name.
    return _list_browse_entities(db.Publishers, db.books_publishers_link, 'publisher',
                                 order_column=db.Publishers.name)


@api_v1.route("/languages")
@login_required_if_no_ano
def list_languages():
    lang_list = calibre_db.speaking_language(with_count=True)
    # speaking_language returns [[Category, count], ...] where Category.id = lang_code, Category.name = display name
    items = [{"id": cat.id, "name": cat.name, "count": cnt} for cat, cnt in lang_list]
    return {"items": items}


@api_v1.route("/ratings")
@login_required_if_no_ano
def list_ratings():
    """Browse by star rating. Calibre stores rating as 0-10 (stars*2); the SPA
    filters books by the Ratings row id (matches list_books ?rating=)."""
    rows = (calibre_db.session.query(db.Ratings, func.count('books_ratings_link.book').label('count'))
            .join(db.books_ratings_link)
            .join(db.Books)
            .filter(calibre_db.common_filters())
            .group_by(text('books_ratings_link.rating'))
            .order_by(db.Ratings.rating.desc())
            .all())
    items = [{"id": r.id, "name": "%g★" % (r.rating / 2), "count": cnt} for r, cnt in rows]
    return {"items": items}


@api_v1.route('/personal-ratings')
@login_required_if_no_ano
def list_personal_ratings():
    """Personal score buckets use scores, leaving legacy Calibre row IDs intact."""
    from flask import jsonify
    from ..personal_ratings import personal_score
    from ..sort_orders import viewer_id
    uid = viewer_id(current_user)
    if uid is None:
        return jsonify({'error': {'code': 'unauthorized', 'message': 'You must be signed in'}}), 401
    score = personal_score(uid)
    rows = (calibre_db.session.query(score.label('score'), func.count(db.Books.id))
            .filter(calibre_db.common_filters()).group_by(score).order_by(score.desc()).all())
    response = jsonify({'items': [{'id': value, 'name': '%g★' % (value / 2) if value else _('Unrated'),
                                  'count': count} for value, count in rows]})
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Vary'] = 'Cookie, Authorization'
    return response


@api_v1.route("/formats")
@login_required_if_no_ano
def list_formats():
    """Browse by file format (EPUB, PDF, …). The format string is the id; the SPA
    filters books by it (matches list_books ?format=)."""
    rows = (calibre_db.session.query(db.Data.format, func.count(db.Data.book).label('count'))
            .join(db.Books, db.Books.id == db.Data.book)
            .filter(calibre_db.common_filters())
            .group_by(db.Data.format)
            .order_by(db.Data.format)
            .all())
    items = [{"id": fmt, "name": fmt, "count": cnt} for fmt, cnt in rows]
    return {"items": items}
