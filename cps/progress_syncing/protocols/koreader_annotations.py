#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""KOReader annotation bridge — device-agnostic pull/push API (Phase 2).

Two routes on the existing ``kosync`` blueprint, reusing its auth + book
resolution verbatim (no new credentials for users):

    GET /kosync/syncs/annotations/<document>  -> pull (server -> device)
    PUT /kosync/syncs/annotations             -> push (device -> server)

``<document>`` is the KOReader partial-MD5 digest, resolved to a calibre book
via ``get_book_by_checksum`` exactly as progress sync does, so annotations
converge on the same book across formats/checksums.

The wire shape is the portable annotation dict (see
``cps/services/annotation_portable.py``); the plugin's device provider maps it
to device-native fields (KoboReader.sqlite). Pull includes ``hidden`` rows so
the device can delete locally; push records ``device_origin_id`` to suppress
feedback loops and fans out to enabled sync targets (Hardcover).

Deletions are NAMED by the device (``deleted: [annotation_id, ...]``), never
inferred from what a push omits. #906 tried the inference — a push could declare
itself ``complete`` and the server reaped every live row it omitted — but these
two pushes are byte-identical on the wire:

    the user deleted their last highlight   (#905, must delete)
    this device never had those highlights  (#920, must not delete)

and the KOReader-native provider was then push-only (``applyToDevice`` was a
no-op off Kobo), so a second device could never receive the first device's highlights yet
still declared its empty set complete — silently destroying them, permanently,
since ``apply_portable`` never un-hides a tombstone. Only the device can tell
the two apart, because only it knows what it used to have, so the decision lives
there and the server applies its source and device ownership checks.
``complete`` is still accepted and ignored.

The route handlers are thin; ``build_pull_payload`` + ``apply_push`` hold the
testable logic. See notes/2026-05-25-annotation-two-way-phase1-phase2-DESIGN.md §4.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import has_request_context, request
from sqlalchemy import and_, or_
from sqlalchemy.exc import SQLAlchemyError

from ... import csrf, logger, ub
from ...annotations import _commit_required
from ...services import highlight_sharing
from .kosync import (
    kosync,
    authenticate_user,
    get_book_by_checksum,
    create_sync_response,
    is_valid_key_field,
    _require_kosync_enabled,
    ERROR_INTERNAL,
    ERROR_UNAUTHORIZED_USER,
    ERROR_DOCUMENT_FIELD_MISSING,
)

log = logger.create()

# Sources a push may delete from. A device may only delete rows of the source it
# actually owns, so a KOReader sync can never touch a Kobo-native or web-reader
# highlight. A push names its own source in ``delete_source`` (KOReader's plugin
# never sends it, so a push without one is KOReader's), and only that one
# source's rows are deletable by that push -- a word-based client and KOReader
# cannot delete each other's highlights either.
_DELETABLE_SOURCES = {"koreader", "textquote"}

# Keep ``annotation_id IN (...)`` below SQLite's historical 999-variable
# ceiling after the user/book/source predicates take their own bind slots.
_DELETE_ID_CHUNK_SIZE = 900

# Between devices that share highlights, one device's delete reaches a
# highlight whichever of them made it.
_SHARED_SOURCES = {"koreader", "textquote", "crosspoint", "webreader", "kobo"}


def _now():
    return datetime.now(timezone.utc)


def _device_annotations_predicate(device, session):
    """What a device may read and change: its own rows, and those it shares.

    Ownership shared by pull and push, including pre-provenance rows.

    Both branches produce a boolean even for NULL provenance, so negating this
    predicate also finds legacy rows outside the device's original sources.
    """
    legacy_sources = (("koreader", "textquote", "crosspoint")
                      if device.kind == "koreader" else ())
    return or_(
        and_(ub.Annotation.origin_device_id.isnot(None),
             ub.Annotation.origin_device_id == device.id),
        and_(ub.Annotation.origin_device_id.is_(None),
             ub.Annotation.source.isnot(None),
             ub.Annotation.source.in_(legacy_sources)),
        highlight_sharing.shared_rows(device, session),
    )


def _shared_annotations(annotation_ids, *, user, book, session, device):
    """``(made_elsewhere, edited_elsewhere)`` among a sharing device's ids.

    The first were made on another ticked device. The second were made here and
    last edited or deleted on another ticked device.
    """
    origins = highlight_sharing.shared_origin_ids(device, session)
    made, edited = set(), set()
    if not origins:
        return made, edited
    ids = sorted(set(annotation_ids))
    for start in range(0, len(ids), _DELETE_ID_CHUNK_SIZE):
        for aid, origin, source, editor in session.query(
                ub.Annotation.annotation_id, ub.Annotation.origin_device_id,
                ub.Annotation.source, ub.Annotation.last_editor_device_id).filter(
                ub.Annotation.user_id == user.id, ub.Annotation.book_id == book.id,
                highlight_sharing.shared_rows(device, session),
                ub.Annotation.annotation_id.in_(ids[start:start + _DELETE_ID_CHUNK_SIZE])):
            if origin != device.id:
                made.add(aid)
            elif editor in origins - {device.id}:
                edited.add(aid)
    return made, edited


def _payload_id(payload):
    aid = payload.get("annotation_id") if isinstance(payload, dict) else None
    return aid.strip() if isinstance(aid, str) else None


def _shared_change(payload, *, made_elsewhere):
    """The part of a sharing device's upload that is a change it made.

    A highlight made elsewhere keeps the anchor and words of the device that
    made it: only the note, the colour and a deletion are taken. One made here
    and edited elsewhere is sent back whole on every sync, so its note and
    colour count only when the device says it changed them since it last saw
    the server's copy (``unchanged`` names the ones it did not).
    """
    if made_elsewhere:
        return {k: v for k, v in payload.items()
                if k in ("annotation_id", "note_text", "color", "hidden")}
    same = payload.get("unchanged")
    if not isinstance(same, list):
        same = ["note_text", "color"]
    return {k: v for k, v in payload.items()
            if k not in ("note_text", "color") or k not in same}


def _foreign_annotation_ids(annotation_ids, *, user, book, session, device):
    """Existing, account/book-scoped ids this identified device cannot change."""
    if device is None:
        return set()
    ids = sorted(set(annotation_ids))
    query = session.query(ub.Annotation.annotation_id).filter(
        ub.Annotation.user_id == user.id, ub.Annotation.book_id == book.id,
        ~_device_annotations_predicate(device, session),
    )
    foreign = set()
    for start in range(0, len(ids), _DELETE_ID_CHUNK_SIZE):
        chunk = ids[start:start + _DELETE_ID_CHUNK_SIZE]
        foreign.update(aid for (aid,) in query.filter(
            ub.Annotation.annotation_id.in_(chunk)).all())
    return foreign


# ---------------------------------------------------------------------------
# Testable core
# ---------------------------------------------------------------------------


def build_pull_payload(user_id: int, book_id: int, session, *,
                       book=None, book_format=None, quotes=False) -> dict:
    """Portable annotations for one user + book, INCLUDING hidden rows so the
    device can mirror deletions locally.

    ``book``/``book_format`` identify the file the device holds (the format its
    checksum matched); with them, highlights anchored only by a CFI also carry
    the XPointers KOReader needs to place them (see ``_add_device_xpointers``).
    """
    from ...services.annotation_portable import to_portable
    query = session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user_id, ub.Annotation.book_id == book_id)
    device = None
    foreign_ids = None
    if has_request_context():
        from ...services.device_registry import find_koreader_device
        raw_id = request.headers.get("X-CWNG-Device-ID")
        device = (find_koreader_device(user_id=user_id, device_id=raw_id,
                                      session=session) if raw_id else None)
        if device is not None:
            # Only an attributed origin is proof. Include hidden rows; local
            # cleanup does not delete or modify these authoritative records.
            foreign_ids = [aid for (aid,) in session.query(ub.Annotation.annotation_id)
                           .filter(ub.Annotation.user_id == user_id,
                                   ub.Annotation.book_id == book_id,
                                   ub.Annotation.origin_device_id.isnot(None),
                                   ub.Annotation.origin_device_id != device.id,
                                   ~_device_annotations_predicate(device, session))
                           .order_by(ub.Annotation.id)]
            query = query.filter(_device_annotations_predicate(device, session))
    rows = query.order_by(ub.Annotation.id.asc()).all()
    annotations = [to_portable(r) for r in rows]
    origins = highlight_sharing.shared_origin_ids(device, session)
    for row, wire in zip(rows, annotations) if origins else ():
        if row.origin_device_id == device.id:
            # Tells the plugin to follow the server on a highlight made there.
            wire["edited_elsewhere"] = row.last_editor_device_id in origins - {device.id}
        elif row.origin_device_id is not None or row.source == "webreader":
            wire["shared"] = True
        else:
            continue
        # A removed note, said so: the plugin reads a missing one as no news.
        wire["note_text"] = wire["note_text"] or ""
    if book is not None and book_format:
        _add_device_xpointers(rows, annotations, book, book_format)
    if book is not None and quotes:
        # Reading the book's text is file work; keep it off the request greenlet.
        from ...services.parallel import run_blocking
        run_blocking(lambda: _add_text_quotes(rows, annotations, book))
    payload = {"annotations": annotations, "annotation_count": len(annotations)}
    if foreign_ids is not None:
        payload["foreign_annotation_ids"] = foreign_ids
    return payload


def _add_text_quotes(rows, annotations, book) -> None:
    """Name each pulled highlight by its words, for clients that hold no DOM.

    A row keeps the quote its own client sent. Any other row is named from
    its anchor in the library EPUB -- a Kobo highlight through the KEPUB's
    text, which is the EPUB's (``kepub_alignment``) -- and only when the words
    found there are the row's ``highlighted_text``: an anchor from another
    copy of the book gives no quote, never other words.
    """
    from ...annotations import _book_format_path, _cfi_source_path
    from ...services import kepub_alignment
    from ...services import koreader_xpointer as kx
    from ...services import text_anchor
    from ...services.kobo_position import _extract_kobospan_id

    epub = _book_format_path(book, "EPUB")
    if not epub:
        return
    kepub = _book_format_path(book, "KEPUB")
    for row, wire in zip(rows, annotations):
        if row.hidden or wire.get("text_quote") or not row.highlighted_text:
            continue
        try:
            pair = None
            span = _extract_kobospan_id(row.start_container_path or "")
            if row.position_type == "koreader_xpointer" and row.start_xpointer and row.end_xpointer:
                pair = (row.start_xpointer, row.end_xpointer)
            elif span and kepub and "!!" in (row.content_id or ""):
                # The Kobo's offset counts characters of a DOM this server does
                # not rebuild, so the words place the highlight inside the span.
                text_range = kepub_alignment.span_text_range(
                    epub, kepub, row.content_id.split("!!", 1)[1], span)
                placed = text_anchor.place_in_text_range(epub, text_range, row.highlighted_text)
                pair = placed[:2] if placed else None
            elif row.cfi_range and _cfi_source_path(row, book) == epub:
                pair = kx.cfi_range_to_xpointers(epub, row.cfi_range)
            if not pair:
                continue
            quote = text_anchor.quote_at(epub, *pair)
        except Exception:  # pragma: no cover - a derived quote is optional
            log.warning("Annotation pull: could not name %s by its words",
                        row.annotation_id, exc_info=True)
            continue
        if quote and text_anchor.fold(quote["exact"]) == text_anchor.fold(row.highlighted_text):
            wire["text_quote"] = quote


def _add_device_xpointers(rows, annotations, book, book_format) -> None:
    """Put crengine XPointers on pulled highlights that only have a CFI (#324).

    A highlight made in the web reader (or a Kobo one with a computed CFI) is
    stored as a CFI, which KOReader cannot place. The device applies any pulled
    highlight carrying ``start_xpointer``/``end_xpointer``, so derive them here
    per request -- they belong to the device's file, not to the row, and a
    replaced book simply derives again. ``position_type`` and ``cfi_range`` are
    left as stored.

    Only a CFI expressed against the very file the device holds is converted
    (the web reader's CFIs are EPUB coordinates, a Kobo row's may be KEPUB), and
    ``derive_xpointers`` refuses unless the result frames the row's
    ``highlighted_text`` -- a near miss is dropped here, not drawn on the wrong
    words.
    """
    from ...annotations import _book_format_path, _cfi_source_path
    from ...services.kobo_shared_placement import koreader_range
    from ...services.koreader_xpointer import derive_xpointers

    device_path = _book_format_path(book, book_format)
    if not device_path:
        return
    for row, wire in zip(rows, annotations):
        if (row.hidden or not row.highlighted_text
                or wire.get("start_xpointer") or wire.get("end_xpointer")):
            continue
        try:
            if row.cfi_range and _cfi_source_path(row, book) == device_path:
                pair = derive_xpointers(device_path, row.cfi_range, row.highlighted_text)
            elif wire.get("shared") and row.source == "kobo":
                pair = koreader_range(row, book, device_path)
            else:
                continue
        except Exception:  # pragma: no cover - a derived anchor is optional
            log.warning("KOReader pull: could not derive XPointers for %s",
                        row.annotation_id, exc_info=True)
            continue
        if pair:
            wire["start_xpointer"], wire["end_xpointer"] = pair


def apply_push(annotations, *, user, book, session, commit,
               deleted_ids=None, delete_source="koreader",
               origin_device_id=None, epub_path=None) -> dict:
    """Upsert each pushed portable annotation, fan out to enabled sync targets,
    and return counts by action (created/updated/deleted/unchanged/skipped).

    ``deleted_ids`` names the annotations the device knows it used to have and
    the user has since deleted; they are soft-deleted (see
    :func:`_apply_deletes`). Omission from ``annotations`` means nothing on its
    own — see the module docstring for why the server never infers a delete.
    An identified device cannot edit or hide another device's row, including
    copies retained from an earlier pull, unless both share their highlights
    (``services/highlight_sharing``). Its own and legacy rows retain the
    pushing source's existing delete authority (``delete_source``).

    A pushed ``text_quote`` with no XPointer or KoboSpan is placed in
    ``epub_path`` (the library EPUB, when the user may read it); the summary's
    ``resolved``/``unresolved`` list the quoted annotations by outcome. A
    rejected foreign quote is resolved as terminal handling, not a content
    write: retrying cannot grant ownership, and its action is ``unchanged``.
    """
    from ...services.annotation_portable import apply_portable
    from ...services import annotation_sync

    authority = {delete_source}
    summary = {"created": 0, "updated": 0, "deleted": 0, "unchanged": 0, "skipped": 0}
    if not isinstance(annotations, list):
        return summary
    device = (session.query(ub.Device).filter(
        ub.Device.user_id == user.id, ub.Device.id == origin_device_id,
    ).first() if origin_device_id is not None else None)
    ids = {_payload_id(payload) for payload in annotations} - {None}
    foreign = _foreign_annotation_ids(ids, user=user, book=book, session=session, device=device)
    shared, edited = _shared_annotations(ids, user=user, book=book, session=session, device=device)
    allowed, rejected_quotes = [], []
    for payload in annotations:
        aid = payload.get("annotation_id") if isinstance(payload, dict) else None
        if isinstance(aid, str) and aid.strip() in foreign:
            summary["unchanged"] += 1
            if payload.get("text_quote") is not None:
                rejected_quotes.append(aid)
        elif _payload_id(payload) in shared | edited:
            made_elsewhere = _payload_id(payload) in shared
            if made_elsewhere and payload.get("text_quote") is not None:
                rejected_quotes.append(aid)
            allowed.append(_shared_change(payload, made_elsewhere=made_elsewhere))
        else:
            allowed.append(payload)
    annotations = allowed
    placed = _place_quotes(annotations, epub_path,
                           _anchored_elsewhere(annotations, user=user, book=book, session=session,
                                               authority=authority))
    if placed is not None:
        annotations, summary["resolved"], summary["unresolved"] = placed
    if rejected_quotes:
        # Like _place_quotes retaining another reader's established anchor,
        # this outcome needs no further placement attempt by the client.
        summary.setdefault("resolved", []).extend(rejected_quotes)
        summary.setdefault("unresolved", [])
    for payload in annotations:
        row, action = apply_portable(
            payload, user_id=user.id, book=book, session=session, commit=commit,
            origin_device_id=origin_device_id,
            # This protocol owns the single authority decision. The portable
            # helper receives the decision; it does not grow a second source
            # list that could drift from named-delete enforcement.
            deletable_sources=_SHARED_SOURCES if _payload_id(payload) in shared else authority,
        )
        summary[action] = summary.get(action, 0) + 1
        if row is None or action in ("skipped", "unchanged"):
            continue
        try:
            if action == "deleted":
                annotation_sync.dispatch_annotation_deletes(
                    [row.annotation_id], user, book_id=book.id,
                    deletable_sources=(_SHARED_SOURCES if row.annotation_id in shared
                                       else authority),
                )
            else:
                annotation_sync.dispatch_existing_annotation_sync(row, book, user)
        except Exception:  # pragma: no cover - fan-out must never fail the push
            log.exception("koreader annotation push fan-out failed for %s", row.annotation_id)

    if deleted_ids:
        deleted, unchanged = _apply_deletes(
            deleted_ids, user=user, book=book, session=session, commit=commit,
            source=delete_source, device=device,
        )
        summary["deleted"] += deleted
        summary["unchanged"] += unchanged
    return summary


def _has_native_anchor(payload) -> bool:
    return bool(payload.get("start_xpointer") or payload.get("start_kobospan"))


def _anchored_elsewhere(annotations, *, user, book, session, authority) -> set:
    """Ids of quoted rows another reader already anchors: never re-placed.

    A client may send back a quote for another reader's highlight (an edited
    note). Placing it would replace that reader's own anchor -- a web CFI, a
    KoboSpan -- with the client's idea of the words. A CrossPoint clipping is
    another reader's row for every push without the ``crosspoint`` authority
    of the clippings route, also when it has no anchor.
    """
    ids = {
        payload.get("annotation_id") for payload in annotations
        if isinstance(payload, dict) and payload.get("text_quote") is not None
        and isinstance(payload.get("annotation_id"), str)
    }
    if not ids:
        return set()
    from ...services.annotation_portable import QUOTE_SOURCES
    own = QUOTE_SOURCES if "crosspoint" in authority else QUOTE_SOURCES - {"crosspoint"}
    rows = session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user.id, ub.Annotation.book_id == book.id,
        ub.Annotation.annotation_id.in_(sorted(ids)),
        ~ub.Annotation.source.in_(sorted(own)),
    ).all()
    return {
        row.annotation_id for row in rows
        if row.source == "crosspoint"
        or row.start_xpointer or row.start_container_path or row.cfi_range
    }


def _place_quotes(annotations, epub_path, anchored=frozenset()):
    """Pushed annotations with each text quote placed, or None if none quote.

    Returns ``(annotations, resolved_ids, unresolved_ids)``. A quote found in
    the library EPUB becomes the KOReader XPointer pair every reader already
    consumes, with the book's own words as ``highlighted_text`` (what KOReader
    compares before drawing); one not found is kept as the row's only anchor
    (``position_type`` 'text_quote') rather than guessed at or dropped. A
    payload that already carries a native anchor is left as sent, and a quote
    for a row another reader anchors (``anchored``) is dropped, the row kept.
    """
    from ...services import text_anchor
    from ...services.parallel import run_blocking

    quoted = [
        i for i, payload in enumerate(annotations)
        if isinstance(payload, dict) and not _has_native_anchor(payload)
        and text_anchor.parse_quote(payload.get("text_quote")) is not None
    ]
    if not quoted:
        return None
    out, resolved, unresolved = list(annotations), [], []
    for i in [i for i in quoted if annotations[i].get("annotation_id") in anchored]:
        out[i] = {k: v for k, v in annotations[i].items()
                  if k not in ("text_quote", "percentage", "position_type",
                               "highlighted_text")}
        resolved.append(out[i].get("annotation_id"))
        quoted.remove(i)

    def place_all():
        found = {}
        for i in quoted:
            payload = annotations[i]
            quote = text_anchor.parse_quote(payload["text_quote"])
            percentage = payload.get("percentage")
            try:
                found[i] = text_anchor.place_quote(
                    epub_path, quote,
                    None if percentage is None else percentage * 100.0,
                ) if epub_path and quote else None
            except Exception:
                log.warning("Could not place a text quote in %s", epub_path, exc_info=True)
                found[i] = None
        return found

    found = run_blocking(place_all) if quoted else {}
    for i in quoted:
        payload = dict(annotations[i])
        quote = text_anchor.parse_quote(payload["text_quote"])
        point = payload.get("type") == "dogear"
        if found.get(i):
            start, end, passage, _percent = found[i]
            payload.update(position_type="koreader_xpointer",
                           start_xpointer=start, end_xpointer=end)
            if not point:
                payload["highlighted_text"] = passage
            resolved.append(payload.get("annotation_id"))
        else:
            payload["position_type"] = "text_quote"
            if not point and not payload.get("highlighted_text"):
                payload["highlighted_text"] = quote["exact"]
            unresolved.append(payload.get("annotation_id"))
        out[i] = payload
    return out, resolved, unresolved


def _apply_deletes(deleted_ids, *, user, book, session, commit, source,
                   device=None) -> tuple[int, int]:
    """Soft-delete the rows the device reported as deleted.

    KOReader leaves no tombstone when a highlight is deleted — the entry just
    disappears from its annotation collection — so the plugin reconstructs the
    deletion by diffing its live set against the watermark of what it last
    pushed, and names the missing ids here (#905).

    Scoped hard, because deleting is destructive-in-effect:
      - only this ``(user, book)``;
      - only this device's own and legacy rows when identified;
      - only rows of ``source`` (a KOReader sync must never delete a
        Kobo-native or web-reader highlight — those devices own their own);
      - only rows that are still live (an already-hidden row is left alone, so
        the delete fan-out fires once, not on every subsequent sync).

    Soft-deletes rather than deleting: pull deliberately includes hidden rows so
    other devices can mirror the deletion locally. Returns deleted and foreign
    unchanged counts; already-hidden own rows retain their existing no-op.
    """
    from ...services import annotation_sync

    wanted = {
        aid.strip() for aid in deleted_ids
        if isinstance(aid, str) and aid.strip()
    }
    if not wanted:
        return 0, 0
    foreign = _foreign_annotation_ids(
        wanted, user=user, book=book, session=session, device=device,
    )
    wanted -= foreign
    shared, _edited = _shared_annotations(
        wanted, user=user, book=book, session=session, device=device,
    )

    base_query = session.query(ub.Annotation).filter(
        ub.Annotation.user_id == user.id,
        ub.Annotation.book_id == book.id,
    ).filter(
        (ub.Annotation.hidden.is_(None))
        | (ub.Annotation.hidden == False)  # noqa: E712 — SQLA needs ==
    )
    wanted_ids = sorted(wanted)
    stale = []
    for start in range(0, len(wanted_ids), _DELETE_ID_CHUNK_SIZE):
        chunk = wanted_ids[start:start + _DELETE_ID_CHUNK_SIZE]
        stale.extend(
            row for row in base_query.filter(ub.Annotation.annotation_id.in_(chunk))
            if row.source == source
            or (row.annotation_id in shared and row.source in _SHARED_SOURCES)
        )
    if not stale:
        return 0, len(foreign)

    for row in stale:
        row.hidden = True
        row.last_synced = _now()
        if device is not None:
            row.last_editor_device_id = device.id
    _commit_required(commit)

    for row in stale:
        try:
            annotation_sync.dispatch_annotation_deletes(
                [row.annotation_id], user, book_id=book.id,
                deletable_sources={row.source},
            )
        except Exception:  # pragma: no cover - fan-out must never fail the push
            log.exception("koreader annotation delete fan-out failed for %s", row.annotation_id)
    log.debug(
        "koreader delete: soft-deleted %d row(s) reported as %s for user=%s book=%s",
        len(stale), source, user.id, book.id,
    )
    return len(stale), len(foreign)


# ---------------------------------------------------------------------------
# Routes (thin; reuse kosync auth + book resolution)
# ---------------------------------------------------------------------------


def _loggable(value, limit=80):
    """Render a device-supplied value safe to put in a log line.

    The rejection paths below log the field they refused, and by definition
    that field failed validation — a `document` containing a newline would
    otherwise let a device forge log lines, which is exactly the surface a
    reporter and we both read to diagnose a sync. ``repr`` escapes the
    separators and the cap keeps one bad push from flooding the log.
    """
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "...'"


def _describe_count(value):
    """How many entries the device sent, for a value that has NOT been shape-
    checked yet.

    The unmatched-book reply is returned *before* the ``annotations`` /
    ``deleted`` validation runs, so this sees whatever JSON carried — a scalar,
    a bool, an object. A bare ``len()`` there turns a request that has always
    answered 200 into a 500, and counting a dict's keys reports "2
    annotation(s)" for something that is not an annotation array at all. Report
    a count only for a real array, and name the shape otherwise.
    """
    if isinstance(value, list):
        return str(len(value))
    if value is None or value == {}:
        # Lua has no empty-list/empty-object distinction, so the plugin's JSON
        # encoder emits `{}` for an empty table and the handler below accepts it
        # as an empty set. Calling that "not an array" would flag the single
        # most common shape KOReader actually sends.
        return "0"
    return "0 (not an array: %s)" % type(value).__name__


def _reject(user, document, error, message, status=400):
    """Refuse a device push, and say so in the log.

    KOReader shows the user one bit — "Server push failed" — and the plugin has
    only the HTTP status to go on, so it can never report *which* field the
    server objected to. The server log is the sole diagnostic surface for a
    highlight-sync report, and it used to be empty for every path below: #920
    took three wrong diagnoses and ten days of the reporter's testing precisely
    because a rejected push left no trace to send us. Every rejection returns
    through here so that can't regress to silence one branch at a time.
    """
    log.info(
        "KOReader annotation push rejected: user=%s document=%s error=%s (%s)",
        getattr(user, "id", "?"), _loggable(document), error, message,
    )
    return create_sync_response({"error": error, "message": message}, status)


def _book_for_document(document, user):
    """``(book_id, book_format)`` a ``document`` names for ``user``.

    ``document`` is a KOReader digest of a file the library holds, or -- for
    a client that read the book from OPDS and kept no copy of the library's
    file to digest -- a decimal Calibre book id, which resolves only to a book
    this user may see (as for progress, ``book_id_document``). A book id
    names no particular file, so its format is None.
    """
    from .kosync import _is_ascii_book_id
    if _is_ascii_book_id(document):
        from ... import calibre_db
        book = calibre_db.get_filtered_book(int(document), allow_show_archived=True,
                                            allow_show_hidden=True, user=user)
        return (book.id, None) if book is not None else (None, None)
    book_id, book_format, _title, _path, _ver = get_book_by_checksum(document)
    return book_id, book_format


def _wants_quotes() -> bool:
    return request.args.get("text_quote", "").lower() in ("1", "true")


@csrf.exempt
@kosync.route("/kosync/syncs/annotations/<document>", methods=["GET"])
def pull_annotations(document: str):
    """Pull annotations for the book the digest resolves to (server -> device)."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return create_sync_response({"error": ERROR_UNAUTHORIZED_USER, "message": "Unauthorized"}, 401)
    if not is_valid_key_field(document):
        return _reject(user, document, ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")

    book_id, book_format = _book_for_document(document, user)
    if not book_id:
        # Unknown book: empty set, not an error (the device may have a book the
        # server doesn't know yet). Logged because from the device's side this
        # is indistinguishable from "the server has no highlights for me", and
        # it is the usual shape of a book that was never checksum-registered.
        log.info(
            "KOReader annotation pull: user=%s document=%s no matching book "
            "(returning empty set, book_known=false)", user.id, _loggable(document),
        )
        # `book_known` is the discriminator that makes "I don't know this book"
        # distinguishable from "this book genuinely has no annotations". Without
        # it the two are identical on the wire, and a client that reconciles
        # against an empty set would delete highlights that exist nowhere else --
        # exactly how a Kobo lost 87 of them on 2026-08-15 (see
        # notes/ANNOTATION-SYNC-PRINCIPLES-DESIGN.md, P1).
        #
        # Deliberately ADDITIVE rather than a status-code change: plugins already
        # in the field parse this shape, and breaking them to fix a hazard none
        # of them currently trip would trade a latent problem for a real one.
        # Emitted on BOTH branches so a client can tell a server that knows the
        # field from one that predates it -- absent means "cannot tell, be
        # conservative", never "known".
        return create_sync_response({
            "document": document,
            "annotations": [],
            "annotation_count": 0,
            "book_known": False,
        })

    from ... import calibre_db
    try:
        book = calibre_db.get_book(book_id)
    except Exception:  # pragma: no cover - XPointer derivation is optional
        log.warning("KOReader annotation pull: book %s lookup failed", book_id, exc_info=True)
        book = None
    # Naming highlights by their words reads the book's text, so it needs the
    # same right to read the book as anchors do (kosync._readable_epub).
    quotes = False
    if _wants_quotes() and book is not None:
        from .kosync import _readable_epub
        quotes = bool(_readable_epub(book_id, user))
    payload = build_pull_payload(user.id, book_id, ub.session,
                                 book=book, book_format=book_format, quotes=quotes)
    payload["document"] = document
    payload["calibre_book_id"] = book_id
    # See the unmatched branch above: present-and-true is what lets a client
    # trust an empty list here as a real "you have none".
    payload["book_known"] = True
    log.info(
        "KOReader annotation pull: user=%s book=%s document=%s annotations=%s",
        user.id, book_id, _loggable(document), payload.get("annotation_count", 0),
    )
    return create_sync_response(payload)


@csrf.exempt
@kosync.route("/kosync/syncs/annotations", methods=["PUT"])
def push_annotations():
    """Accept device-created/changed/deleted annotations (device -> server)."""
    blocked = _require_kosync_enabled()
    if blocked:
        return blocked
    user = authenticate_user()
    if not user:
        return create_sync_response({"error": ERROR_UNAUTHORIZED_USER, "message": "Unauthorized"}, 401)

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _reject(user, "?", "invalid_payload", "JSON object required")
    document = data.get("document")
    if not is_valid_key_field(document):
        return _reject(user, document, ERROR_DOCUMENT_FIELD_MISSING, "Invalid document field")

    def _unmatched():
        # HTTP 200 with `matched: false`, so the device reports the sync as a
        # success to the user while the server saved nothing at all. That is a
        # book the library has no checksum registered for — the most common
        # cause of "my highlights sync but never show up" — and it has to be
        # loud, because the device itself will never mention it.
        log.warning(
            "KOReader annotation push: user=%s document=%s matched NO book — "
            "%s annotation(s) and %s delete(s) were NOT saved",
            user.id, _loggable(document),
            _describe_count(data.get("annotations")),
            _describe_count(data.get("deleted")),
        )
        return create_sync_response({"document": document, "matched": False,
                                     "created": 0, "updated": 0, "deleted": 0, "skipped": 0})

    book_id, _fmt = _book_for_document(document, user)
    if not book_id:
        return _unmatched()

    from ... import calibre_db
    book = calibre_db.get_book(book_id)
    if book is None:
        return _unmatched()

    # Deletions are named, never inferred. `complete` (#906) is accepted and
    # ignored: it asked the server to reap every live row the push omitted, but
    # "the user deleted these" and "this device never had these" are the same
    # push on the wire, so the server cannot tell them apart and a push-only
    # device destroyed the other devices' highlights (#920). Only the device
    # knows which it means, so only the device may say.
    # Lua has no empty-list/empty-object distinction, so the plugin's JSON
    # encoder emits `{}` for an empty table. Normalise both fields, which is
    # safe now that an empty set asserts nothing. A null/missing `annotations`
    # stays malformed.
    annotations = data.get("annotations")
    if annotations == {}:
        annotations = []
    if not isinstance(annotations, list):
        return _reject(user, document, "invalid_annotations",
                       "annotations must be an array")

    deleted_ids = data.get("deleted")
    if deleted_ids == {} or deleted_ids is None:
        deleted_ids = []
    if not isinstance(deleted_ids, list) or any(
        not isinstance(aid, str) or not aid.strip() for aid in deleted_ids
    ):
        return _reject(user, document, "invalid_deleted",
                       "deleted must be an array of annotation_id strings")

    # Only meaningful when something is being deleted. Rejecting it on a push
    # that deletes nothing would throw away the annotations that push carries
    # over a field with no effect.
    delete_source = data.get("delete_source", "koreader")
    if not isinstance(delete_source, str) or delete_source not in _DELETABLE_SOURCES:
        if deleted_ids:
            return _reject(
                user, document, "invalid_delete_source",
                "delete_source must be one of: %s" % ", ".join(sorted(_DELETABLE_SOURCES)),
            )
        # Nothing named for deletion: the push still carries its annotations,
        # and it may delete only through the unchanged default authority.
        delete_source = "koreader"
    from ...services.annotation_portable import ECHO_ONLY_SOURCES, validate_portable_payload
    for index, payload in enumerate(annotations):
        existing_source = None
        if isinstance(payload, dict) and payload.get("source") in tuple(ECHO_ONLY_SOURCES):
            aid = payload.get("annotation_id")
            if isinstance(aid, str):
                # Legacy pulls include shared CrossPoint clippings, and any pull
                # highlights imported from Calibre. Accept an echo of this
                # book's existing row, never creation: that belongs to the
                # clippings route (with its layout sidecar) and the import.
                existing_source = ub.session.query(ub.Annotation.source).filter(
                    ub.Annotation.user_id == user.id,
                    ub.Annotation.book_id == book.id,
                    ub.Annotation.annotation_id == aid.strip(),
                ).scalar()
        error = validate_portable_payload(
            payload, book_uuid=getattr(book, "uuid", None), existing_source=existing_source,
        )
        if error:
            return _reject(user, document, "invalid_annotation",
                           f"annotations[{index}]: {error}")

    origin_device_id = None
    try:
        from ...services.device_registry import (
            register_koreader_device_best_effort,
            resolve_owned_device_best_effort,
        )
        if data.get("origin_device_id"):
            origin_device_id = resolve_owned_device_best_effort(
                user_id=user.id, public_id=data.get("origin_device_id"),
            )
        elif data.get("device_id"):
            origin_device_id = register_koreader_device_best_effort(
                user_id=user.id, device_id=data.get("device_id"),
                device_name=data.get("device"),
                # The plugin named itself in the header its pulls carry too, so
                # this device's settings can be honored.
                header_seen=request.headers.get("X-CWNG-Device-ID") == data.get("device_id"),
            )
    except Exception:
        log.warning("KOReader annotation attribution failed", exc_info=True)

    epub_path = None
    if any(isinstance(p, dict) and p.get("text_quote") is not None for p in annotations):
        # Placing a quote reads the book's text (see the pull route).
        from .kosync import _readable_epub
        epub_path = _readable_epub(book_id, user)
    try:
        summary = apply_push(
            annotations, user=user, book=book,
            session=ub.session, commit=ub.session_commit,
            deleted_ids=deleted_ids, delete_source=delete_source,
            origin_device_id=origin_device_id, epub_path=epub_path,
        )
    except (RuntimeError, SQLAlchemyError):
        ub.session.rollback()
        log.exception(
            "KOReader annotation push database write failed: user=%s book=%s document=%s",
            user.id, book_id, _loggable(document),
        )
        return _reject(user, document, ERROR_INTERNAL, "Database error", status=503)
    summary["document"] = document
    # `reconciled` means the device NAMED deletions on this push, not that any
    # row matched — naming an id that is already hidden or unknown is a no-op
    # and still reports reconciled with `deleted: 0`. Under #906 it meant "the
    # client declared itself complete", which no longer exists.
    summary["reconciled"] = bool(deleted_ids)
    summary["calibre_book_id"] = book_id
    summary["matched"] = True
    log.info(
        "KOReader annotation push: user=%s book=%s document=%s "
        "created=%s updated=%s deleted=%s unchanged=%s skipped=%s (pushed=%s named_deletes=%s)",
        user.id, book_id, _loggable(document),
        summary.get("created", 0), summary.get("updated", 0),
        summary.get("deleted", 0), summary.get("unchanged", 0), summary.get("skipped", 0),
        len(annotations), len(deleted_ids),
    )
    if summary.get("skipped"):
        # A skipped annotation is one the server declined to store while still
        # answering 200, so the device tells the user it synced and the
        # highlight is simply gone. Never let that be invisible.
        log.warning(
            "KOReader annotation push: user=%s book=%s document=%s skipped %s of "
            "%s pushed annotation(s) — they were NOT stored",
            user.id, book_id, _loggable(document), summary["skipped"], len(annotations),
        )
    if deleted_ids and not summary.get("deleted"):
        # The device named deletions and none matched a live row. Either they
        # were already tombstoned (benign, a repeat sync) or the device's ids
        # don't correspond to anything the server holds for this book — which
        # is the "deleting on the device does nothing" report.
        log.info(
            "KOReader annotation push: user=%s book=%s document=%s named %s "
            "delete(s) that matched no live %s row: %s",
            user.id, book_id, _loggable(document), len(deleted_ids), delete_source,
            ", ".join(_loggable(a) for a in sorted(deleted_ids)[:10]),
        )
    return create_sync_response(summary)
