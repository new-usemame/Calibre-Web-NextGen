# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A reader's year in books: what they finished and when, for themselves only."""

from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

from flask import jsonify, request
from sqlalchemy import or_, update
from sqlalchemy.orm import selectinload

from . import api_v1
from .actions import _require_real_user
from .serializers import cover_url_for
from .. import calibre_db, db, ub, user_library
from ..cw_login import current_user
from ..services import user_cover
from ..usermanagement import login_required_if_no_ano

IDS_AT_ONCE = 500


def _err(code, message, status):
    return jsonify({"error": {"code": code, "message": message}}), status


def _zone(name):
    """New Year's Eve ends when it does for the reader, not in London."""
    try:
        return ZoneInfo(str(name))
    except (OSError, ValueError, KeyError):
        return timezone.utc


def _local_day(moment, zone):
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).astimezone(zone).date()


def visible_books(ids):
    try:
        everywhere = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        everywhere = False
    found = {}
    for start in range(0, len(ids), IDS_AT_ONCE):
        for book in (calibre_db.session.query(db.Books).options(selectinload(db.Books.authors))
                     .filter(db.Books.id.in_(ids[start:start + IDS_AT_ONCE]))
                     .filter(calibre_db.common_filters(
                         allow_show_archived=True, allow_show_hidden=True, return_all_languages=True,
                         allow_show_global=everywhere, allow_public_shelf_books=True))):
            found[book.id] = book
    return found


def _highlights(user_id, first, last):
    marks = ub.Annotation
    return ub.session.query(marks).filter(
        marks.user_id == user_id, or_(marks.hidden.is_(None), marks.hidden.is_(False)),
        marks.created_at >= first, marks.created_at < last).count()


def _kobo_minutes(user_id, ids):
    total = 0
    for start in range(0, len(ids), IDS_AT_ONCE):
        for (minutes,) in (ub.session.query(ub.KoboStatistics.spent_reading_minutes)
                           .join(ub.KoboReadingState,
                                 ub.KoboReadingState.id == ub.KoboStatistics.kobo_reading_state_id)
                           .filter(ub.KoboReadingState.user_id == user_id,
                                   ub.KoboReadingState.book_id.in_(ids[start:start + IDS_AT_ONCE]))):
            total += minutes or 0
    return total


@api_v1.route("/reading-year")
@login_required_if_no_ano
def reading_year():
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    zone, user_id = _zone(request.args.get("tz")), int(current_user.id)
    days = {book_id: _local_day(finished_at, zone) for book_id, finished_at in (
        ub.session.query(ub.ReadBook.book_id, ub.ReadBook.read_finished_at).filter(
            ub.ReadBook.user_id == user_id, ub.ReadBook.read_status == ub.ReadBook.STATUS_FINISHED,
            ub.ReadBook.read_finished_at.isnot(None)))}
    year = request.args.get("year", type=int) or datetime.now(zone).year
    if not 1 < year < 9999:
        return _err("invalid_year", "That is not a year", 400)
    ids = sorted((book_id for book_id, day in days.items() if day.year == year),
                 key=lambda book_id: (days[book_id], book_id))
    from ..progress_syncing.protocols.crosspoint_stats import reading_stats
    _, reading = reading_stats(current_user, zone)
    seconds = sum(value for day, value in reading.items() if day.year == year)
    books, covers = visible_books(ids), user_cover.overrides_for_user(user_id, ids)
    ids = [book_id for book_id in ids if book_id in books]
    first, last = (datetime.combine(date(y, 1, 1), time(), zone).astimezone(timezone.utc).replace(tzinfo=None)
                   for y in (year, year + 1))
    return jsonify({
        "year": year,
        "years": sorted({day.year for day in days.values()} | {day.year for day in reading} | {year}, reverse=True),
        "books": [{
            "id": book_id, "title": books[book_id].title,
            "authors": [author.name.replace("|", ",") for author in books[book_id].authors],
            "cover_url": cover_url_for(books[book_id], "sm", covers.get(book_id)),
            "large_cover_url": cover_url_for(books[book_id], "md", covers.get(book_id)),
            "finished_on": days[book_id].isoformat(),
        } for book_id in ids],
        "highlights": _highlights(user_id, first, last),
        **({"crosspoint_minutes": max(1, round(seconds / 60))} if seconds else {}),
        "kobo_minutes": _kobo_minutes(user_id, ids),
    })


@api_v1.route("/reading-year/finished-on", methods=["PUT"])
@login_required_if_no_ano
def set_finished_on():
    """Correct the day books were finished; ``null`` when the reader can't say."""
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or not all(type(book_id) is int for book_id in ids):
        return _err("invalid_ids", "Say which books", 400)
    zone, moment = _zone(data.get("tz")), None
    if data.get("date") is not None:
        try:
            day = date.fromisoformat(str(data["date"]))
        except ValueError:
            return _err("invalid_date", "That is not a date", 400)
        if day > datetime.now(zone).date() or day < date(1900, 1, 1):
            return _err("invalid_date", "That day is still to come or too long ago", 400)
        moment = datetime.combine(day, time(12), zone).astimezone(timezone.utc)
    row = ub.ReadBook.__table__
    # Not through the ORM: an edited date is no news about the reading itself,
    # and last_modified would tell the e-readers that it is.
    changed = sum(ub.session.execute(update(row).where(
        row.c.user_id == int(current_user.id), row.c.book_id.in_(ids[start:start + IDS_AT_ONCE]),
        row.c.read_status == ub.ReadBook.STATUS_FINISHED,
    ).values(read_finished_at=moment, last_modified=row.c.last_modified)).rowcount
        for start in range(0, len(ids), IDS_AT_ONCE))
    if not changed:
        ub.session.rollback()
        return _err("not_finished", "These books are not marked as read", 409)
    if not ub.session_commit():
        return _err("update_failed", "Could not save the date", 500)
    ub.session.expire_all()
    return jsonify({"changed": changed})
