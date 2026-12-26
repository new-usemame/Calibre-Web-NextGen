# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Who uses the server and what it did, for its administrators (#584)."""

import csv
import io
import json
import os
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

from flask import jsonify, make_response, request
from sqlalchemy import func

from . import api_v1
from .admin import _err, _require_admin
from .books import _safe_csv_cell
from .reading_year import _local_day, _zone, visible_books
from .serializers import cover_url_for
from .. import calibre_db, db, ub
from ..cwa_db_loader import load_cwa_db
from ..usermanagement import login_required_if_no_ano

PERIODS = ("week", "month", "year", "all")
MOST_USED = 10
LATEST = 20
MONTHS_ON_ONE_CHART = 36

#: What the server did by itself: its table and the columns that say to what.
#: Those tables hold the server's own clock; what people did is in UTC.
SERVER_WORK = {
    "imported": ("cwa_import", ("filename",)),
    "converted": ("cwa_conversions", ("filename", "end_format")),
    "repaired": ("epub_fixes", ("filename",)),
    "written": ("cwa_enforcement", ("book_title", "author")),
}


def _first_day(period, today):
    if period == "all":
        return None
    if period == "year":   # this month and the eleven before it
        return date(today.year - (today.month < 12), today.month % 12 + 1, 1)
    return today - timedelta(days=6 if period == "week" else 29)


def _moment(text):
    """A stored UTC time, or None for the odd dates some libraries hold."""
    try:
        moment = datetime.fromisoformat(str(text).strip().replace(" ", "T")[:19])
    except ValueError:
        return None
    return moment.replace(tzinfo=timezone.utc) if moment.year >= 1990 else None


def _iso(moment):
    return moment.astimezone(timezone.utc).isoformat() if moment else None


def _columns(by_hour, first, today, zone):
    """Counts per hour as one column per day, month or year, empty ones included."""
    days = Counter()
    for hour, count in by_hour:
        moment = _moment(f"{hour}:00:00")
        if moment:
            days[_local_day(moment, zone)] += count
    if first is None:
        first = min(days, default=today)
        months = (today.year - first.year) * 12 + today.month - first.month
        unit, length = ("month", 7) if months < MONTHS_ON_ONE_CHART else ("year", 4)
    else:
        unit, length = ("day", 10) if (today - first).days < 31 else ("month", 7)
    totals = Counter()
    day = first
    while day <= today:
        totals[day.isoformat()[:length]] += days[day]
        day += timedelta(days=1)
    return {"unit": unit, "points": list(totals.items())}


def _activity(period, user_id, zone):
    """The WHERE clause and its values for what people did in the period."""
    today = datetime.now(zone).date()
    first = _first_day(period, today)
    where, values = ["1 = 1"], []
    if first:
        where.append("timestamp >= ?")
        values.append(datetime.combine(first, time(), zone).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    if user_id is not None:
        where.append("user_id = ?")
        values.append(user_id)
    return today, first, " AND ".join(where), values


def _asked():
    period = request.args.get("period", "month")
    if period not in PERIODS:
        return None
    return period, request.args.get("user", type=int), _zone(request.args.get("tz"))


def _most_used(query, where, values):
    rows = query(f"""SELECT item_id, item_title, MAX(timestamp), COUNT(DISTINCT user_id),
        SUM(event_type = 'READ'), SUM(event_type = 'DOWNLOAD'), SUM(event_type = 'EMAIL')
        FROM cwa_user_activity WHERE {where} AND item_id IS NOT NULL
        AND event_type IN ('READ', 'DOWNLOAD', 'EMAIL')
        GROUP BY item_id ORDER BY 4 DESC, COUNT(*) DESC, 3 DESC LIMIT {MOST_USED}""", values)
    books = visible_books([row[0] for row in rows])
    return [{
        "id": book_id if book_id in books else None,
        "title": books[book_id].title if book_id in books else title or "",
        "cover_url": cover_url_for(books[book_id], "sm") if book_id in books else None,
        "people": people, "opened": opened, "downloads": downloads, "sent": sent,
    } for book_id, title, _last, people, opened, downloads, sent in rows]


def _people(query, where, values, names):
    found = {}
    for user_id, name, event, count, last in query(
            f"""SELECT user_id, user_name, event_type, COUNT(*), MAX(timestamp) FROM cwa_user_activity
            WHERE {where} AND user_id IS NOT NULL GROUP BY user_id, event_type""", values):
        person = found.setdefault(user_id, {
            "id": user_id if user_id in names else None, "name": names.get(user_id) or name, "last": "", "events": {}})
        person["events"][event] = count
        person["last"] = max(person["last"], last)
    people = sorted(found.values(), key=lambda person: person["last"], reverse=True)
    return [{**person, "last": _iso(_moment(person["last"]))} for person in people]


def _failed_sign_ins(query, where, values):
    tries = {}
    for extra, stamp in query(f"""SELECT extra_data, timestamp FROM cwa_user_activity
            WHERE {where} AND event_type = 'LOGIN_FAILED' ORDER BY timestamp DESC""", values):
        try:
            data = json.loads(extra or "{}")
        except ValueError:
            data = {}
        key = str(data.get("username_attempted") or ""), str(data.get("ip") or "").removeprefix("::ffff:")   # IPv4 as an IPv6 socket names it
        tries.setdefault(key, {"name": key[0], "address": key[1], "times": 0, "last": _iso(_moment(stamp))})["times"] += 1
    return {"times": sum(one["times"] for one in tries.values()), "latest": list(tries.values())[:LATEST]}


def _server_work(query, first, zone):
    since = (datetime.combine(first, time(), zone).astimezone().strftime("%Y-%m-%d %H:%M:%S") if first else "")
    done = []
    for key, (table, columns) in SERVER_WORK.items():
        latest = []
        for stamp, *about in query(f"SELECT timestamp, {', '.join(columns)} FROM {table} "
                                   f"WHERE timestamp >= ? ORDER BY timestamp DESC LIMIT {LATEST}", [since]):
            moment = _moment(stamp)
            about[0] = os.path.basename(str(about[0]))
            latest.append({"at": _iso(moment.replace(tzinfo=None).astimezone()) if moment else None,
                           "about": [str(part) for part in about if part]})
        done.append({"key": key, "times": query(f"SELECT COUNT(*) FROM {table} WHERE timestamp >= ?", [since])[0][0],
                     "latest": latest})
    return done


def _library(first, today, zone):
    added = calibre_db.session.query(func.substr(db.Books.timestamp, 1, 13).label("hour"), func.count(db.Books.id))
    if first:
        added = added.filter(db.Books.timestamp >= datetime.combine(first, time(), zone)
                             .astimezone(timezone.utc).replace(tzinfo=None))
    return {
        "books": calibre_db.session.query(func.count(db.Books.id)).scalar(),
        "formats": [list(row) for row in calibre_db.session.query(db.Data.format, func.count(db.Data.id))
                    .group_by(db.Data.format).order_by(func.count(db.Data.id).desc(), db.Data.format)],
        "added": _columns(added.group_by("hour"), first, today, zone),
    }


@api_v1.route("/admin/statistics")
@login_required_if_no_ano
def admin_statistics():
    guard = _require_admin()
    if guard:
        return guard
    asked = _asked()
    if not asked:
        return _err("invalid_period", "Pick one of: " + ", ".join(PERIODS), 400)
    period, user_id, zone = asked
    today, first, where, values = _activity(period, user_id, zone)
    cursor = load_cwa_db().CWA_DB().cur

    def query(sql, params):
        return cursor.execute(sql, params).fetchall()

    names = {user.id: user.name for user in ub.session.query(ub.User.id, ub.User.name)}
    answer = {
        "accounts": [{"id": key, "name": name} for key, name in sorted(names.items(), key=lambda one: one[1].lower())],
        "events": dict(query(f"SELECT event_type, COUNT(*) FROM cwa_user_activity WHERE {where} GROUP BY 1", values)),
        "used": _columns(query(f"""SELECT substr(timestamp, 1, 13), COUNT(*) FROM cwa_user_activity WHERE {where}
            AND event_type IN ('READ', 'DOWNLOAD', 'EMAIL') GROUP BY 1""", values), first, today, zone),
        "books": _most_used(query, where, values),
        "people": _people(query, where, values, names),
    }
    if user_id is None:   # the rest is about the server, whoever uses it
        answer.update(library=_library(first, today, zone), server=_server_work(query, first, zone),
                      failed=_failed_sign_ins(query, where, values))
    return jsonify(answer)


@api_v1.route("/admin/statistics/activity.csv")
@login_required_if_no_ano
def admin_statistics_csv():
    """Everything people did in the period, one line each, for a spreadsheet."""
    guard = _require_admin()
    if guard:
        return guard
    asked = _asked()
    if not asked:
        return _err("invalid_period", "Pick one of: " + ", ".join(PERIODS), 400)
    period, user_id, zone = asked
    today, _first, where, values = _activity(period, user_id, zone)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(("time", "person", "event", "book_id", "title", "details"))
    for stamp, *rest in load_cwa_db().CWA_DB().cur.execute(
            f"""SELECT timestamp, user_name, event_type, item_id, item_title, extra_data
            FROM cwa_user_activity WHERE {where} ORDER BY timestamp""", values):
        moment = _moment(stamp)
        when = moment.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S") if moment else stamp
        writer.writerow([when, *(_safe_csv_cell("" if value is None else value) for value in rest)])
    response = make_response("\ufeff" + out.getvalue())
    response.headers["Content-Type"] = "text/csv; charset=utf-8"
    response.headers["Content-Disposition"] = f"attachment; filename=activity-{today.isoformat()}.csv"
    return response
