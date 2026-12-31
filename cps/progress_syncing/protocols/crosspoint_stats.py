# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""CrossPoint reading sessions and reset-aware CrossInk counters."""

import base64
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from flask import request
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import SQLAlchemyError

from ... import csrf, logger, ub
from ..models import KOSyncProgress
from .crosspoint_clippings import MAX_PUT_BYTES, UINT32, _uint
from .koreader_annotations import _book_for_document
from .kosync import (kosync, authenticate_user, create_sync_response, _require_kosync_enabled,
                     ERROR_UNAUTHORIZED_USER, _is_ascii_book_id)

log = logger.create()
EPOCH = date(2000, 1, 1)
LEGACY = '0' * 32
FIELDS = ('seconds', 'sessions', 'pages', 'completed')
BUCKETS = {'tod': 4, 'dow': 7}


def _document(item):
    doc = item.get('document')
    if not isinstance(doc, str) or not (_is_ascii_book_id(doc) or re.fullmatch('[a-fA-F0-9]{32}', doc)):
        raise ValueError
    return doc.lower()


def _row(user, device, key, doc, now):
    # Take SQLite's write lock before reading the previous checkpoint.
    model = ub.CrossPointStat
    ub.session.execute(insert(model).values(user_id=user.id, device_id=device, record_key=key,
                                           document=doc, updated_at=now, payload={}).on_conflict_do_nothing())
    row = ub.session.get(model, (user.id, device, key))
    if doc and row.document == doc and not row.book_id:
        row.book_id = _book_for_document(doc, user)[0]
    return row


def _sessions(user, device, items, now, clock):
    accepted, refused, valid = [], [], []
    lead = clock - now if _uint(clock, UINT32) else 0
    shift = lead if 60 <= lead <= 86400 else 0
    for item in items:
        sid = item.get('session_id')
        if not isinstance(sid, str) or not re.fullmatch('[A-Za-z0-9_-]{1,64}', sid):
            raise ValueError
        accepted.append(sid)
        try:
            doc = _document(item)
            start, end, seconds = item['started_at'], item['ended_at'], item['seconds']
            offset = item['utc_offset_minutes']
            if (not all(_uint(v, UINT32) for v in (start, end, seconds))
                    or start < 946684800 or not 10 <= seconds <= end - start <= 604800
                    or type(offset) is not int or not -720 <= offset <= 840):
                raise ValueError
        except (KeyError, ValueError):
            refused.append(dict(session_id=sid, reason='invalid'))
            continue
        if end > now + 86400:
            refused.append(dict(session_id=sid, reason='future'))
            continue
        row = _row(user, device, 'session:' + sid, doc, now)
        if row.document != doc or (row.payload and abs(start - row.payload['started_at']) > 86400):
            refused.append(dict(session_id=sid, reason='conflict'))
            continue
        shift = max(shift, end - now)
        valid.append((row, item))
    for row, item in valid:
        old = row.payload
        if old and item['seconds'] <= old['seconds'] and item['ended_at'] <= old['ended_at']:
            continue
        seconds = max(item['seconds'], old.get('seconds', 0))
        end = max(item['ended_at'] - shift, old.get('ended_at', 0))
        row.payload = dict(item, seconds=seconds, ended_at=end,
                           started_at=min(old.get('started_at', item['started_at'] - shift), end - seconds))
        row.updated_at = now
    return dict(accepted_session_ids=accepted, refused=refused)


def _history(item):
    bits = base64.b64decode(item.get('history_b64', ''), validate=True)
    anchor = item.get('anchor_day', 0)
    if not _uint(anchor, 36524) or (bits and (len(bits) != 92 or bits[-1] > 3)):
        raise ValueError
    return {anchor - i for i in range(len(bits) * 8) if bits[i // 8] & (1 << (i % 8))}


def _counter_id(item, required):
    cid = item.get('counter_id', None if required else LEGACY)
    if not isinstance(cid, str) or not re.fullmatch('[0-9a-f]{32}', cid):
        raise ValueError
    return cid


def _snapshot(user, device, item, doc, now, required):
    cid = _counter_id(item, required)
    daily = item.pop('daily', [])
    if not isinstance(daily, list) or len(daily) > 20 or not _uint(item.get('seconds'), UINT32):
        raise ValueError
    name = item.get('device', '')
    if not isinstance(name, str) or len(name.encode()) > 128 or not _uint(item.get('streak', 0), 65535):
        raise ValueError
    row = _row(user, device, f'total:{doc}:{cid}', doc, now)
    old = row.payload
    for field in FIELDS + ('streak',):
        value = item.get(field, 0)
        if not (_uint(value, UINT32) or (doc and field == 'completed' and isinstance(value, bool))):
            raise ValueError
        item[field] = max(value, old.get(field, 0))
    for field, size in BUCKETS.items():
        values = item.get(field, [0] * size)
        if not isinstance(values, list) or len(values) != size or not all(_uint(v, UINT32) for v in values):
            raise ValueError
        item[field] = list(map(max, values, old.get(field, values)))
    item['days'] = sorted(_history(item).union(old.get('days', [])))
    item['anchor_day'] = max(item.get('anchor_day', 0), old.get('anchor_day', 0))
    row.payload, row.updated_at = item, now
    seen = set()
    for entry in daily:
        day = entry['date']
        if (not isinstance(day, str) or not re.fullmatch(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}', day)
                or date.fromisoformat(day).isoformat() != day or day in seen or not _uint(entry['seconds'], UINT32)):
            raise ValueError
        seen.add(day)
        key = f'day:{doc}:{day}:{_counter_id(entry, required)}'
        row = _row(user, device, key, doc, now)
        row.payload = dict(date=day, seconds=max(entry['seconds'], row.payload.get('seconds', 0)))
        row.updated_at = now
    return len(daily)


def _upload(user, kind):
    if (request.content_length or 0) > MAX_PUT_BYTES or len(request.get_data()) > MAX_PUT_BYTES:
        raise ValueError
    body = request.get_json(silent=True)
    device = body['device_id']
    if not isinstance(device, str) or not re.fullmatch('[a-zA-Z0-9_.-]{1,64}', device):
        raise ValueError
    books = kind.endswith('books')
    items = body['items'] if books or kind == 'sessions' else [body]
    if not isinstance(items, list) or not 1 <= len(items) <= 20 or not all(isinstance(i, dict) for i in items):
        raise ValueError
    now = int(time.time())
    if kind == 'sessions':
        reply = _sessions(user, device, items, now, body.get('device_time'))
    else:
        count = sum(_snapshot(user, device, item, _document(item) if books else '', now,
                              kind.startswith('counters/')) for item in items)
        reply = dict(counter_ids=1, accepted_daily=count, accepted=len(items))
    ub.session.commit()
    return dict(until=now, **reply)


def _calendar(days, today):
    anchor = (today - EPOCH).days
    longest = run = bits = 0
    previous = -2
    for day in sorted(d for d in days if 0 <= d <= anchor):
        run = run + 1 if previous + 1 == day else 1
        previous = day
        longest = max(longest, run)
        if anchor - day < 730:
            bits |= 1 << (anchor - day)
    return dict(v=1, anchor_day=anchor, streak=longest, current_streak=run if previous >= anchor - 1 else 0,
                history_b64=base64.b64encode(bits.to_bytes(92, 'little')).decode())


def _session_time(data, zone, counts, recorded, calendar):
    """Split active seconds proportionally at local hour boundaries, including New Year's Eve."""
    start, end, seconds = data['started_at'], data['ended_at'], data['seconds']
    local = timezone(timedelta(minutes=data['utc_offset_minutes']))
    counts['seconds'] += seconds
    counts['sessions'] += 1
    at, allocated = start, 0
    while at < end:
        captured = datetime.fromtimestamp(at, local)
        shown = captured.astimezone(zone) if zone else captured
        step = min(3600 - moment.minute * 60 - moment.second for moment in (captured, shown))
        at = min(end, at + step)
        cumulative = round(seconds * (at - start) / (end - start))
        part, allocated = cumulative - allocated, cumulative
        if part:
            recorded[captured.date()] += part
            calendar[shown.date()] += part
            counts['dow', captured.weekday()] += part
            counts['tod', (captured.hour // 6 - 1) % 4] += part


def reading_stats(user, zone=None):
    """Local daily totals and the account summary. Undated counters have no calendar year."""
    totals, books, measured = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    daily, book_days, session_days = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    devices, matches, days = {}, {}, set()
    combined, calendar = Counter(), Counter()
    longest = anchor = 0
    for row in ub.session.query(ub.CrossPointStat).filter_by(user_id=user.id):
        device, data = row.device_id, row.payload
        if row.document and not row.book_id:
            if row.document not in matches:
                matches[row.document] = _book_for_document(row.document, user)[0]
            row.book_id = matches[row.document]
        info = devices.setdefault(device, dict(device_id=device, device='', updated_at=0))
        info['updated_at'] = max(info['updated_at'], row.updated_at)
        if row.record_key.startswith('session:'):
            _session_time(data, zone, measured[device], session_days[device], calendar)
        elif row.record_key.startswith('day:'):
            (book_days if row.document else daily)[device][date.fromisoformat(data['date'])] += data['seconds']
        else:
            if not row.document and data.get('device'):
                info['device'] = data['device']
            counts = (books if row.document else totals)[device]
            counts.update({key: data[key] for key in FIELDS})
            for key in BUCKETS:
                counts.update({(key, i): v for i, v in enumerate(data[key])})
            anchor = max(anchor, data['anchor_day'])
            days.update(data['days'])
            longest = max(longest, data['streak'])
    if any(matches.values()):
        ub.session.commit()
    for device in devices:
        # CrossInk sends the same time in sessions and counters with no shared ID,
        # so take the larger total per reader and per recorded day.
        dated = daily[device] | book_days[device] | session_days[device]
        # Remove overlap on the capture date before moving sessions into the browser’s zone.
        calendar.update(dated - session_days[device])
        combined.update(totals[device] | books[device] | measured[device] | Counter(seconds=sum(dated.values())))
    days.update((day - EPOCH).days for day in calendar)
    # Summary follows the newest history, while the streak screen always ends today.
    last = datetime.now(zone).date() if zone else EPOCH + timedelta(days=max(anchor, max(days, default=0)))
    summary = _calendar(days, last)
    summary['streak'] = max(summary['streak'], longest)
    summary.update({key: combined[key] for key in FIELDS})
    summary.update({key: [combined[key, i] for i in range(size)] for key, size in BUCKETS.items()})
    summary['devices'] = list(devices.values())
    return summary, calendar


@csrf.exempt
@kosync.route('/kosync/api/v1/stats/<path:kind>', methods=['GET', 'PUT'])
def crosspoint_stats(kind):
    allowed = (('summary', 'streak') if request.method == 'GET' else
               ('sessions', 'global', 'books', 'counters/global', 'counters/books'))
    if kind not in allowed:
        return create_sync_response({'error': 'not_found'}, 404)
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return create_sync_response({'error': ERROR_UNAUTHORIZED_USER, 'message': 'Unauthorized'}, 401)
    try:
        if request.method == 'PUT':
            return create_sync_response(_upload(user, kind))
        tz = int(request.args.get('tz', 0))
        if abs(tz) > 840:
            raise ValueError
        summary, daily = reading_stats(user, timezone(timedelta(minutes=-tz)) if kind == 'streak' else None)
        if kind == 'streak':
            fields = ('v', 'anchor_day', 'history_b64', 'streak', 'current_streak')
            return create_sync_response({k: summary[k] for k in fields})
        for device in summary['devices']:
            if not device['device']:
                device['device'] = (ub.session.query(KOSyncProgress.device)
                                    .filter_by(user_id=user.id, device_id=device['device_id'])
                                    .filter(KOSyncProgress.device != '')
                                    .order_by(KOSyncProgress.timestamp.desc()).limit(1).scalar() or '')
        summary['daily'] = [dict(date=d.isoformat(), seconds=s, minutes=s / 60) for d, s in sorted(daily.items())]
        return create_sync_response(summary)
    except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
        ub.session.rollback()
        return create_sync_response({'error': 2003, 'message': 'Invalid request'}, 403)
    except SQLAlchemyError:
        ub.session.rollback()
        log.exception('CrossPoint stats database error')
        return create_sync_response({'error': 'internal', 'message': 'Database error'}, 503)
