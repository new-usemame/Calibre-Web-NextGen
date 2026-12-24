# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Highlights shared between one account's own devices (#3310).

Every device keeps its highlights to itself unless ``Share my highlights`` is
ticked for it (``device.share_highlights``, off by default). The ticked devices
of an account hold one set: each is served, and may edit and delete, the
highlights made on any of them. An unticked device neither gives nor takes.

A device removed from the Devices page keeps its choice, so replacing a broken
reader doesn't take its highlights off the others.

Kobo's own reader replaces its whole set for a book with whatever it is sent;
``kobo_shared_highlights`` decides when that is safe.
"""

from sqlalchemy import and_, false, or_

from .. import ub


def can_share(device) -> bool:
    """The web reader, a Kobo, and a KOReader whose plugin names itself on every request."""
    return device.kind in ("webreader", "kobo") or (
        device.kind == "koreader" and device.cwng_header_seen_at is not None)


def shared_origin_ids(device, session) -> set:
    """Devices whose highlights ``device`` shares, itself included; empty when unticked."""
    if device is None or not device.share_highlights:
        return set()
    return {device_id for (device_id,) in session.query(ub.Device.id).filter(
        ub.Device.user_id == device.user_id, ub.Device.share_highlights.is_(True))}


def shared_rows(device, session):
    """SQL condition for the highlights ``device`` may use because they are shared."""
    ids = shared_origin_ids(device, session)
    if not ids:
        return false()
    rows = and_(ub.Annotation.origin_device_id.isnot(None),
                ub.Annotation.origin_device_id.in_(sorted(ids)),
                # A Kobo's page corners and stylus drawings mean nothing elsewhere.
                or_(ub.Annotation.source.is_(None), ub.Annotation.source != "kobo",
                    and_(ub.Annotation.highlighted_text.isnot(None),
                         ub.Annotation.highlighted_text != "")))
    if session.query(ub.Device.id).filter(
            ub.Device.id.in_(sorted(ids)), ub.Device.kind == "webreader").first():
        # Made before origins were recorded; an account has one web reader.
        rows = or_(rows, and_(ub.Annotation.origin_device_id.is_(None),
                              ub.Annotation.source.isnot(None),
                              ub.Annotation.source == "webreader"))
    return rows
