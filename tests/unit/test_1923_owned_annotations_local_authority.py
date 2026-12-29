# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Owned Kobo annotation requests are answered by CWNG on the wire (#1923)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from flask import Flask, g, make_response
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from cps import ub
import cps.readingservices as rs
from cps.services import kobo_annotation_authority as authority
from cps.services import kobo_post_download_restore as ledger_module
from cps.services.kobo_annotation_capture import extract_object_member_value


OWNED = "9e5251ad-d530-4e58-9121-8b8336099fdd"
BOOK_ID = 347
USER_ID = 7
DEVICE_ID = 91


@pytest.fixture
def session(monkeypatch):
    engine = create_engine("sqlite:///:memory:", future=True)
    ub.Base.metadata.create_all(engine)
    database = sessionmaker(bind=engine, future=True)()
    monkeypatch.setattr(ub, "session", database)
    monkeypatch.setattr(ub, "session_commit", lambda: database.commit() or True)
    yield database
    database.close()
    engine.dispose()


@pytest.fixture
def app(monkeypatch):
    application = Flask(__name__)
    monkeypatch.setattr(
        rs, "current_user",
        SimpleNamespace(
            id=USER_ID, name="reader", is_authenticated=True,
            kobo_two_way_annotation_sync=True,
        ),
    )
    monkeypatch.setattr(
        rs.config, "config_kobo_two_way_annotation_sync", True, raising=False,
    )
    monkeypatch.setattr(
        "cps.services.kobo_annotation_stage0.schema_capable",
        lambda _engine: True,
    )
    monkeypatch.setattr(rs, "_begin_exchange_capture", lambda *_a, **_k: None)
    authority.reset_skip_log_for_testing()
    return application


def _annotation(annotation_id, annotation_type="highlight", **overrides):
    values = {
        "user_id": USER_ID,
        "book_id": BOOK_ID,
        "annotation_id": annotation_id,
        "source": "kobo",
        "annotation_type": annotation_type,
        "highlighted_text": "measured passage" if annotation_type == "highlight" else "",
        "highlight_color": "#F6F3B3" if annotation_type == "highlight" else None,
        "note_text": None,
        "content_id": f"{OWNED}!!OEBPS/chapter.xhtml",
        "chapter_progress": 0.25,
        "start_container_path": "p/1",
        "end_container_path": "p/1",
        "start_offset": 2,
        "end_offset": 18,
        "context_string": "surrounding context",
        "client_modified_at": datetime(2026, 8, 28, 5, 0, 0),
        "hidden": False,
        "content_revision": 1,
    }
    values.update(overrides)
    return ub.Annotation(**values)


def _owned(monkeypatch, session, annotation_count):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("owned annotations request contacted Kobo"),
    )
    state = ub.KoboAnnotationBookState(
        user_id=USER_ID,
        book_id=BOOK_ID,
        content_id=OWNED,
        authority_status="authoritative",
        authority_revision=1,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="absent",
        seeded_at=datetime(2026, 8, 28, tzinfo=timezone.utc),
    )
    session.add(state)
    session.flush()
    session.add(ub.KoboAnnotationSeedCapture(
        book_state_id=state.id,
        device_id=DEVICE_ID,
        completed_at=datetime(2026, 8, 28, tzinfo=timezone.utc),
        annotation_count=annotation_count,
        page_count=1,
        result="accepted",
    ))
    return book


def test_fallback_field_sets_match_measured_highlight_and_dogear_shapes():
    highlight, exact_highlight, _reason = authority._fallback_object(
        _annotation("highlight-1"), OWNED,
    )
    dogear, exact_dogear, dogear_reason = authority._fallback_object(
        _annotation("dogear-1", "dogear"), OWNED,
    )

    assert exact_highlight is True
    assert set(highlight) == {
        "attachments", "clientLastModifiedUtc", "context", "highlightColor",
        "highlightedText", "id", "location", "type",
    }
    assert set(highlight["location"]["span"]) == {
        "chapterFilename", "chapterProgress", "endChar", "endPath",
        "startChar", "startPath",
    }
    assert exact_dogear is False
    assert dogear_reason == "dogear_chapter_title_unavailable"
    assert set(dogear) == {
        "clientLastModifiedUtc", "context", "highlightedText", "id",
        "location", "type",
    }
    assert set(dogear["location"]["span"]) == {
        "chapterFilename", "chapterProgress", "chapterTitle", "endChar",
        "endPath", "startChar", "startPath",
    }
    assert "attachments" not in dogear
    assert "highlightColor" not in dogear


def test_note_column_fallback_preserves_note_text_and_identity():
    note, faithful, reason = authority._fallback_object(
        _annotation(
            "note-1", "note", highlighted_text="", note_text="Do not lose this note",
            highlight_color=None,
        ),
        OWNED,
    )

    assert faithful is False
    assert reason == "note_wire_shape_unproven"
    assert note["id"] == "note-1"
    assert note["type"] == "note"
    assert note["noteText"] == "Do not lose this note"
    assert note["location"]["span"]["chapterFilename"] == "OEBPS/chapter.xhtml"


def test_owned_patch_ack_has_measured_response_shape(app):
    with app.test_request_context(f"/annotations/{OWNED}", method="PATCH"):
        response = rs._owned_annotation_patch_ack(
            None, SimpleNamespace(id=BOOK_ID), OWNED,
        )

    assert response.status_code == 204
    assert response.get_data() == b""
    assert response.headers["Content-Type"] == "text/html"
    assert response.headers["Content-Length"] == "0"


def test_owned_get_is_full_200_raw_exact_if_none_match_ignored_and_etag_moves(
    app, session, monkeypatch,
):
    _owned(monkeypatch, session, 3)
    raw = (
        b'{ "type" : "highlight", "id" : "a-raw", '
        b'"clientLastModifiedUtc" : "2026-08-28T05:00:00Z", '
        b'"context" : "raw context", "highlightedText" : "raw text", '
        b'"highlightColor" : "#E8AFCF", "attachments" : {}, '
        b'"location" : {"span":{"chapterFilename":"OEBPS/raw.xhtml",'
        b'"chapterProgress":0.5,"endChar":9,"endPath":"p/2",'
        b'"startChar":1,"startPath":"p/2"}} }'
    )
    raw_row = _annotation("a-raw", highlighted_text="parsed copy", highlight_color="#E8AFCF")
    mapped_row = _annotation("b-mapped")
    legacy_visible_row = _annotation("c-legacy-null", hidden=None)
    hidden_row = _annotation("d-hidden", hidden=True)
    session.add_all([raw_row, mapped_row, legacy_visible_row, hidden_row])
    session.flush()
    raw_location = extract_object_member_value(raw, "location")
    session.add(ub.KoboAnnotationMaterialization(
        annotation_id=raw_row.id,
        raw_annotation_json=raw,
        raw_location_json=raw_location,
        raw_client_modified_utc="2026-08-28T05:00:00Z",
        payload_sha256=hashlib.sha256(raw).hexdigest(),
        materialization_revision=1,
        provenance="kobo_patch",
        attachments_state="empty",
        serveable=False,
    ))
    session.commit()

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
        headers={"If-None-Match": 'W/"CWNG:ignored:1:ignored"'},
    ):
        g.annotation_origin_device_id = DEVICE_ID
        first = rs.handle_annotations.__wrapped__(OWNED)

    assert first.status_code == 200
    assert first.headers["Content-Type"] == "application/json"
    assert first.get_data().count(raw) == 1
    first_payload = json.loads(first.get_data())
    assert [row["id"] for row in first_payload["annotations"]] == [
        "a-raw", "b-mapped", "c-legacy-null",
    ]
    assert first_payload["nextPageOffsetToken"] is None
    assert re.fullmatch(
        r'W/"CWNG:[0-9a-f-]{36}:2:[0-9a-f]{16}"', first.headers["ETag"],
    )
    first_etag = first.headers["ETag"]

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
        headers={"If-None-Match": first_etag},
    ):
        g.annotation_origin_device_id = DEVICE_ID
        matched = rs.handle_annotations.__wrapped__(OWNED)

    assert matched.status_code == 200
    assert matched.get_data() == first.get_data()
    assert matched.headers["ETag"] == first_etag

    mapped_row.highlighted_text = "changed set"
    mapped_row.content_revision += 1
    session.commit()
    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        changed = rs.handle_annotations.__wrapped__(OWNED)

    assert changed.status_code == 200
    assert changed.headers["ETag"] != first_etag
    assert re.fullmatch(
        r'W/"CWNG:[0-9a-f-]{36}:3:[0-9a-f]{16}"', changed.headers["ETag"],
    )


def test_owned_get_over_limit_proxies_instead_of_violating_page_contract(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    state = ub.KoboAnnotationBookState(
        user_id=USER_ID,
        book_id=BOOK_ID,
        content_id=OWNED,
        authority_status="authoritative",
        authority_revision=1,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="absent",
    )
    session.add(state)
    session.flush()
    session.add(ub.KoboAnnotationSeedCapture(
        book_state_id=state.id, device_id=DEVICE_ID,
        completed_at=datetime(2026, 8, 28, tzinfo=timezone.utc),
        annotation_count=101, page_count=2, result="accepted",
    ))
    session.add_all([_annotation(f"row-{index:03d}") for index in range(101)])
    session.commit()

    upstream_body = b'{"upstream":"paginated"}'
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: make_response(
            upstream_body, 206, {"X-Upstream-Pagination": "preserved"},
        ),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 206
    assert response.get_data() == upstream_body
    assert response.headers["X-Upstream-Pagination"] == "preserved"


def test_renderer_rechecks_limit_after_eligibility_probe(app, session, monkeypatch):
    """A concurrent 101st row cannot slip between eligibility and rendering."""
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(authority, "local_get_is_eligible", lambda **_kwargs: True)
    monkeypatch.setattr(authority, "_render_count_is_safe", lambda **_kwargs: True)
    session.add_all([_annotation(f"race-row-{index:03d}") for index in range(101)])
    session.commit()

    upstream_body = b'{"upstream":"race-safe"}'
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: make_response(upstream_body, 207),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 207
    assert response.get_data() == upstream_body


def test_owned_unseeded_get_proxies_without_serving_partial_local_set(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    session.add_all([
        ub.KoboAnnotationBookState(
            user_id=USER_ID,
            book_id=BOOK_ID,
            content_id=OWNED,
            authority_status="unseeded",
            authority_revision=0,
            generation_id="00000000-0000-0000-0000-000000000001",
            opaque_content_status="unknown",
        ),
        _annotation("local-partial", highlighted_text="not a complete set"),
    ])
    session.commit()

    upstream_body = b'{"annotations":[{"id":"cloud-complete"}]}'
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: make_response(
            upstream_body, 200, {"ETag": 'W/"kobo-cloud"'},
        ),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 200
    assert response.get_data() == upstream_body
    assert response.headers["ETag"] == 'W/"kobo-cloud"'


def test_owned_unseeded_patch_is_persisted_then_proxied(app, session, monkeypatch):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)
    session.add(ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id=OWNED,
        authority_status="unseeded", authority_revision=0,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="unknown",
    ))
    session.commit()
    dispatched = []
    monkeypatch.setattr(
        "cps.services.annotation_sync.dispatch_annotation_sync",
        lambda rows, *_a, **_k: dispatched.extend(rows) or True,
    )
    upstream_body = b'{"upstream":"patch-preserved"}'
    proxy_calls = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: proxy_calls.append(True) or make_response(upstream_body, 202),
    )
    payload = {"updatedAnnotations": [{
        "id": "unseeded-upload", "type": "highlight",
        "highlightedText": "must still reach Kobo", "location": {"span": {}},
    }]}

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH", json=payload,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert [row["id"] for row in dispatched] == ["unseeded-upload"]
    assert proxy_calls == [True]
    assert response.status_code == 202
    assert response.get_data() == upstream_body


def _unseeded_owned_book(monkeypatch, session):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)
    session.add(ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id=OWNED,
        authority_status="unseeded", authority_revision=0,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="unknown",
    ))
    session.commit()
    return book


_PROXY_OFF_PAYLOAD = {"updatedAnnotations": [{
    "id": "proxy-off-upload", "type": "highlight",
    "highlightedText": "saved here, never sent to Kobo", "location": {"span": {}},
}]}


def _first_download_recorded(session, tracked=True, device_id=DEVICE_ID, proven=False,
                             delivered=True):
    """The Kobo's download row; ``tracked`` is the first-download marker (#3035).

    ``delivered`` adds the delivery record that shows the Kobo could not have held
    the book before this download (stamped ahead of the marker)."""
    if delivered:
        session.add(ub.KoboDeviceBookEntitlement(
            device_id=device_id, book_id=BOOK_ID, fingerprint="f" * 64,
            new_after_cursor_at=datetime(2026, 12, 2, 9, 58),
        ))
    session.add(ub.KoboDeviceBookDownload(
        device_id=device_id, book_id=BOOK_ID,
        restore_state="served",  # the post-download GET was already answered
        downloaded_at=datetime(2026, 12, 2, 9, 59),
        completed_at=datetime(2026, 12, 2, 10, 0),  # the whole file was delivered
        annotation_empty_start_at=datetime(2026, 12, 2, 10, 0) if tracked else None,
        annotation_set_proven_at=datetime(2026, 12, 2, 10, 0) if proven else None,
        annotation_set_proven_for=datetime(2026, 12, 2, 9, 59) if proven else None,
    ))
    session.commit()


def _two_way_gates_off(monkeypatch):
    """The defaults: both two-way annotation options off (the #3035 setup)."""
    monkeypatch.setattr(
        rs.config, "config_kobo_two_way_annotation_sync", False, raising=False,
    )
    monkeypatch.setattr(
        rs, "current_user",
        SimpleNamespace(
            id=USER_ID, name="reader", is_authenticated=True,
            kobo_two_way_annotation_sync=False,
        ),
    )


def test_proxy_off_owned_unseeded_patch_is_persisted_and_acknowledged_locally(
        app, session, monkeypatch, caplog):
    """#3035: with the proxy off Kobo rejects every CWNG token, so a saved
    upload gets the local 204 instead of a forward that only returns 401."""
    caplog.set_level("DEBUG", logger=rs.log.name)
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _first_download_recorded(session, proven=True)
    _two_way_gates_off(monkeypatch)
    dispatched = []
    monkeypatch.setattr(
        "cps.services.annotation_sync.dispatch_annotation_sync",
        lambda rows, *_a, **_k: dispatched.extend(rows) or True,
    )
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("proxy off: a CWNG token can never succeed at Kobo"),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH",
        json=_PROXY_OFF_PAYLOAD,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert [row["id"] for row in dispatched] == ["proxy-off-upload"]
    assert response.status_code == 204
    assert response.get_data() == b""
    assert response.headers["Content-Length"] == "0"
    assert any(
        "store proxy is off; acknowledging the annotation PATCH locally" in m
        for m in (r.getMessage() for r in caplog.records)
    )


def test_proxy_off_patch_that_was_not_persisted_is_still_refused(
        app, session, monkeypatch):
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    monkeypatch.setattr(
        "cps.services.annotation_sync.dispatch_annotation_sync",
        lambda *_a, **_k: False,
    )
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("a failed local write must not be acknowledged"),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH",
        json=_PROXY_OFF_PAYLOAD,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 503


def test_proxy_off_patch_for_unowned_content_is_still_forwarded(
        app, session, monkeypatch):
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: None)
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)
    proxy_calls = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: proxy_calls.append(True) or make_response(b"{}", 202),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH",
        json=_PROXY_OFF_PAYLOAD,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert proxy_calls == [True]
    assert response.status_code == 202


def test_proxy_off_owned_unseeded_get_is_answered_from_cwng_rows(
        app, session, monkeypatch, caplog):
    """#3035: the GET is answered here whenever the PATCH is, or a lone PATCH
    ack makes the Kobo start GETting and the forwarded 401 empties its set."""
    caplog.set_level("INFO", logger=rs.log.name)
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _first_download_recorded(session)
    _two_way_gates_off(monkeypatch)
    session.add(_annotation("saved-here", highlighted_text="kept for the device"))
    session.commit()
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("proxy off: a CWNG token can never succeed at Kobo"),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 200
    assert [a["id"] for a in json.loads(response.get_data())["annotations"]] == ["saved-here"]
    assert any(
        "store proxy is off; answering the annotation GET" in m
        for m in (r.getMessage() for r in caplog.records)
    )
    # The trace says whether the device presented a validator (none here).
    assert any("device_etag=none served_etag=" in r.getMessage() for r in caplog.records)
    # An expected proxy-off answer is not a degradation: no ERROR line.
    assert not [r for r in caplog.records if r.levelname == "ERROR"]


def test_proxy_off_owned_unseeded_get_with_no_rows_is_the_empty_set(
        app, session, monkeypatch):
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _first_download_recorded(session)
    _two_way_gates_off(monkeypatch)
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("proxy off: a CWNG token can never succeed at Kobo"),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 200
    assert json.loads(response.get_data())["annotations"] == []


def _download_row(session):
    session.expire_all()
    return session.query(ub.KoboDeviceBookDownload).filter_by(
        device_id=DEVICE_ID, book_id=BOOK_ID).one()


def _get(app, headers=None):
    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
        headers=headers or {},
    ):
        g.annotation_origin_device_id = DEVICE_ID
        return rs.handle_annotations.__wrapped__(OWNED)


def _patch(app):
    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH", json=_PROXY_OFF_PAYLOAD,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        return rs.handle_annotations.__wrapped__(OWNED)


def _reset_proof(session):
    """What staging the next download does."""
    row = _download_row(session)
    row.annotation_set_proven_at = None
    session.commit()


def _proxy_off_world(monkeypatch, session):
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _two_way_gates_off(monkeypatch)
    _first_download_recorded(session)
    monkeypatch.setattr(
        "cps.services.annotation_sync.dispatch_annotation_sync", lambda *_a, **_k: True,
    )
    return _proxy_counter(monkeypatch)


def test_first_get_with_no_validator_and_nothing_served_proves_the_set_and_enables_the_patch_ack(
        app, session, monkeypatch, caplog):
    """#3035: a first download presents no If-None-Match and CWNG has never
    served the book, so the Kobo holds no set for it from any server."""
    caplog.set_level("INFO", logger=rs.log.name)
    proxied = _proxy_off_world(monkeypatch, session)
    assert _download_row(session).annotation_set_proven_at is None

    before = _patch(app)  # no proof yet: the PATCH keeps the existing behaviour
    assert proxied == [True]

    response = _get(app)

    assert response.status_code == 200
    assert proxied == [True]  # the GET was answered here
    assert _download_row(session).annotation_set_proven_at is not None
    assert any("evidence=no_validator_and_no_set_served" in r.getMessage()
               for r in caplog.records)
    assert before.status_code == 200
    ack = _patch(app)
    assert ack.status_code == 204
    assert proxied == [True]  # and now the PATCH is acknowledged, not forwarded


def test_get_whose_validator_is_the_last_served_etag_is_proven_again_after_a_download(
        app, session, monkeypatch, caplog):
    """The Kobo's set is the one CWNG served, so every change since reached
    CWNG as an upload or deletion."""
    caplog.set_level("INFO", logger=rs.log.name)
    proxied = _proxy_off_world(monkeypatch, session)
    first = _get(app)
    etag = first.headers["ETag"]
    _reset_proof(session)  # the book is downloaded again

    response = _get(app, headers={"If-None-Match": etag})

    assert response.status_code == 200 and proxied == []
    assert _download_row(session).annotation_set_proven_at is not None
    assert any("evidence=validator_matches_last_served" in r.getMessage()
               for r in caplog.records)


@pytest.mark.parametrize("case", ["foreign_validator", "no_validator_after_a_set_was_served"])
def test_get_without_evidence_keeps_the_existing_behaviour_and_the_patch_stays_forwarded(
        app, session, monkeypatch, caplog, case):
    """A validator CWNG never served, or none after it served a set, may mean
    the Kobo holds highlights CWNG never received: do not replace its set."""
    caplog.set_level("INFO", logger=rs.log.name)
    proxied = _proxy_off_world(monkeypatch, session)
    _get(app)
    _reset_proof(session)
    proxied.clear()
    headers = {"If-None-Match": 'W/"CWNG:from-somewhere-else:9:00ff"'} \
        if case == "foreign_validator" else {}

    response = _get(app, headers=headers)

    assert proxied == [True]  # forwarded exactly as before
    assert response.status_code == 200
    assert _download_row(session).annotation_set_proven_at is None
    assert any("not answering the annotation GET from CWNG rows" in r.getMessage()
               for r in caplog.records)
    _patch(app)
    assert proxied == [True, True]  # PATCH and GET are forwarded together


@pytest.mark.parametrize("already_proven", [False, True])
@pytest.mark.parametrize("second_transfer_completed", [False, True])
def test_overlapping_download_keeps_its_own_annotation_proof_and_response(
        app, session, monkeypatch, already_proven, second_transfer_completed):
    proxied = _proxy_off_world(monkeypatch, session)
    previous_etag = _get(app).headers["ETag"] if already_proven else None
    session.add(_annotation("new-highlight", origin_device_id=DEVICE_ID))
    session.commit()
    real_render = authority.render_authoritative_complete_set

    def render_while_the_next_download_starts(**kwargs):
        row = _download_row(session)
        row.downloaded_at += timedelta(seconds=3)
        row.completed_at = (
            row.downloaded_at + timedelta(seconds=1)
            if second_transfer_completed else None
        )
        row.annotation_set_proven_at = None
        row.annotation_set_proven_for = None
        session.commit()
        return real_render(**kwargs)

    monkeypatch.setattr(
        authority, "render_authoritative_complete_set",
        render_while_the_next_download_starts,
    )

    response = _get(app)

    assert response.status_code == 503
    assert "ETag" not in response.headers
    assert "annotations" not in response.get_json()
    assert not proxied
    state = session.query(ub.KoboAnnotationBookState).filter_by(
        user_id=USER_ID, book_id=BOOK_ID,
    ).one_or_none()
    assert (state.last_served_etag if state else None) == previous_etag

    row = _download_row(session)
    row.completed_at = row.downloaded_at + timedelta(seconds=1)
    session.commit()
    assert _download_row(session).annotation_set_proven_at is None
    _patch(app)
    assert proxied == [True]


def _download_still_arriving(session, age=timedelta(seconds=5)):
    row = _download_row(session)
    row.completed_at = None
    row.kepub_file_identity = "library-kepub"
    row.downloaded_at = (datetime.now(timezone.utc) - age).replace(tzinfo=None)
    session.commit()


def test_proxy_off_get_returns_stylus_ink_and_chapter_titles_as_uploaded(
        app, session, monkeypatch):
    """#3035: the answer replaces the Kobo's set, so it carries the stored
    originals; rebuilding them from columns turned ink into an empty note."""
    _proxy_off_world(monkeypatch, session)
    uploaded = []
    for annotation_id, kind, attachments in (
            ("dogear", "dogear", {}), ("ink", "markup", {"svg": "ink-svg"})):
        original = {
            "id": annotation_id, "type": kind, "attachments": attachments,
            "clientLastModifiedUtc": "2026-12-02T10:00:00Z",
            "highlightedText": "", "context": "",
            "location": {"span": {
                "chapterFilename": "OEBPS/c.xhtml", "chapterTitle": "Chapter 1",
                "chapterProgress": 0.2, "startPath": "p/1", "startChar": 0,
                "endPath": "p/1", "endChar": 3,
            }},
        }
        uploaded.append(original)
        annotation = _annotation(annotation_id, origin_device_id=DEVICE_ID)
        session.add(annotation)
        session.flush()
        raw = json.dumps(original, separators=(",", ":")).encode()
        session.add(ub.KoboAnnotationMaterialization(
            annotation_id=annotation.id, raw_annotation_json=raw,
            raw_location_json=extract_object_member_value(raw, "location"),
            raw_client_modified_utc=original["clientLastModifiedUtc"],
            payload_sha256=hashlib.sha256(raw).hexdigest(),
            materialization_revision=1, provenance="kobo_patch",
            attachments_state="nonempty" if attachments else "empty",
            serveable=False,
        ))
    session.commit()

    assert _get(app).get_json()["annotations"] == uploaded


def test_get_waits_while_the_download_is_still_arriving_then_answers(
        app, session, monkeypatch):
    """#3035: a GET during the transfer must not send a replacement set; once the
    same download is confirmed the evidence is the same and it answers."""
    proxied = _proxy_off_world(monkeypatch, session)
    _download_still_arriving(session)

    response = _get(app)

    assert response.status_code == 503
    assert "ETag" not in response.headers
    assert "annotations" not in response.get_json()
    assert not proxied
    assert _download_row(session).annotation_set_proven_at is None

    row = _download_row(session)
    row.completed_at = row.downloaded_at + timedelta(seconds=1)
    session.commit()
    assert _get(app).status_code == 200
    assert _download_row(session).annotation_set_proven_at is not None


def test_get_without_evidence_during_a_download_keeps_the_existing_behaviour(
        app, session, monkeypatch):
    """Nothing would be sent, so there is nothing to wait for: forwarded as before."""
    proxied = _proxy_off_world(monkeypatch, session)
    _download_still_arriving(session)
    session.query(ub.KoboDeviceBookEntitlement).delete()  # the delivery record
    session.commit()

    _get(app)

    assert proxied == [True]


def test_an_unconfirmed_download_is_not_waited_for_once_it_is_old(
        app, session, monkeypatch):
    proxied = _proxy_off_world(monkeypatch, session)
    _download_still_arriving(
        session, age=timedelta(seconds=ledger_module.DOWNLOAD_IN_FLIGHT_SECONDS + 60),
    )

    response = _get(app)

    assert response.status_code != 503
    assert proxied == [True]  # no completed download: unchanged, forwarded


def _proxy_counter(monkeypatch):
    calls = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: calls.append(True) or make_response(b"{}", 200),
    )
    return calls


@pytest.mark.parametrize("setup", [
    pytest.param("no_download_row", id="book-already-on-the-kobo-or-first-download-not-seen"),
    pytest.param("row_without_start", id="re-download-or-re-sent-book"),
    pytest.param("other_device", id="tracked-on-another-kobo-only"),
    pytest.param("proxy_on", id="store-proxy-on"),
])
def test_untracked_book_keeps_the_existing_patch_and_get_behaviour(
        app, session, monkeypatch, setup):
    """#3035: only a book whose first download CWNG saw on this Kobo is answered
    locally with the proxy off. Everything else is forwarded exactly as before,
    PATCH and GET together."""
    monkeypatch.setattr(
        rs.config, "config_kobo_proxy", setup == "proxy_on", raising=False,
    )
    _unseeded_owned_book(monkeypatch, session)
    _two_way_gates_off(monkeypatch)
    if setup == "row_without_start":
        _first_download_recorded(session, tracked=False)
    elif setup == "other_device":
        _first_download_recorded(session, device_id=DEVICE_ID + 1)
    elif setup == "proxy_on":
        _first_download_recorded(session)
    proxied = _proxy_counter(monkeypatch)
    monkeypatch.setattr(
        "cps.services.annotation_sync.dispatch_annotation_sync",
        lambda *_a, **_k: True,
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH",
        json=_PROXY_OFF_PAYLOAD,
    ):
        g.annotation_origin_device_id = DEVICE_ID
        patch = rs.handle_annotations.__wrapped__(OWNED)
    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        get = rs.handle_annotations.__wrapped__(OWNED)

    assert proxied == [True, True]  # both forwarded, as before this change
    assert patch.status_code == 200 and get.status_code == 200


def _kobo_answers(monkeypatch, status):
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: make_response(b"from kobo", status),
    )


@pytest.mark.parametrize("download_seen", [False, True])
def test_proxy_off_get_kobo_refuses_is_answered_with_this_kobos_own_highlights(
        app, session, monkeypatch, download_seen):
    """#3035: Nickel empties the book on the 401. CWNG had stored the highlight
    before that GET, for books of a Kobo's first sync and older ones too."""
    monkeypatch.setattr(rs.config, "config_kobo_proxy", False, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _two_way_gates_off(monkeypatch)
    if download_seen:
        _first_download_recorded(session, tracked=False)
    session.add_all([
        _annotation("made-on-this-kobo", origin_device_id=DEVICE_ID),
        _annotation("made-on-another-kobo", origin_device_id=DEVICE_ID + 1),
    ])
    session.commit()
    _kobo_answers(monkeypatch, 401)

    first, second = _get(app), _get(app)

    for response in (first, second):
        assert response.status_code == 200
        assert [a["id"] for a in response.get_json(force=True)["annotations"]] \
            == ["made-on-this-kobo"]
    assert first.headers["ETag"] == second.headers["ETag"]
    # Kobo is still asked first: this proves nothing about the Kobo's whole set.
    _kobo_answers(monkeypatch, 200)
    assert _get(app).get_data() == b"from kobo"


@pytest.mark.parametrize("proxy_on, status, rows", [
    pytest.param(True, 401, 1, id="proxy-on-so-the-kobo-signs-in-again"),
    pytest.param(False, 503, 1, id="kobo-is-down-not-refusing"),
    pytest.param(False, 401, 0, id="nothing-saved-for-this-kobo"),
])
def test_a_refusal_cwng_cannot_improve_on_is_passed_on(
        app, session, monkeypatch, proxy_on, status, rows):
    monkeypatch.setattr(rs.config, "config_kobo_proxy", proxy_on, raising=False)
    _unseeded_owned_book(monkeypatch, session)
    _two_way_gates_off(monkeypatch)
    session.add(_annotation("made-on-another-kobo", origin_device_id=DEVICE_ID + 1))
    if rows:
        session.add(_annotation("made-on-this-kobo", origin_device_id=DEVICE_ID))
    session.commit()
    _kobo_answers(monkeypatch, status)

    response = _get(app)

    assert (response.status_code, response.get_data()) == (status, b"from kobo")


def test_owned_seeded_patch_is_answered_locally(app, session, monkeypatch):
    _owned(monkeypatch, session, 0)
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations", method="PATCH", json={},
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 204
    assert response.get_data() == b""
    assert response.headers["Content-Length"] == "0"


def test_owned_unseeded_raw_materialization_still_proxies_get(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    state = ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id=OWNED,
        authority_status="unseeded", authority_revision=0,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="unknown",
    )
    row = _annotation("raw-but-unseeded")
    session.add_all([state, row])
    session.flush()
    raw = b'{"id":"raw-but-unseeded","type":"highlight","highlightedText":"partial"}'
    session.add(ub.KoboAnnotationMaterialization(
        annotation_id=row.id, raw_annotation_json=raw,
        raw_location_json=b"null",
        raw_client_modified_utc="2026-08-28T05:00:00Z",
        payload_sha256=hashlib.sha256(raw).hexdigest(),
        materialization_revision=1, provenance="kobo_patch",
        attachments_state="missing", serveable=False,
    ))
    session.commit()
    upstream_body = b'{"annotations":[{"id":"cloud-complete"}]}'
    proxy_calls = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: proxy_calls.append(True) or make_response(upstream_body, 200),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert proxy_calls == [True]
    assert response.get_data() == upstream_body


def test_device_seed_count_guard_keeps_both_verbs_upstream(
    app, session, monkeypatch,
):
    _owned(monkeypatch, session, 3)
    session.add_all([_annotation("only-a"), _annotation("only-b")])
    session.commit()
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)
    proxy_methods = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: proxy_methods.append(rs.request.method)
        or make_response(b'{"upstream":true}', 200),
    )

    for method in ("GET", "PATCH"):
        with app.test_request_context(
            f"/api/v3/content/{OWNED}/annotations?limit=100",
            method=method, json={} if method == "PATCH" else None,
        ):
            g.annotation_origin_device_id = DEVICE_ID
            response = rs.handle_annotations.__wrapped__(OWNED)
        assert response.status_code == 200

    assert proxy_methods == ["GET", "PATCH"]


def test_authoritative_without_device_seed_count_keeps_both_verbs_upstream(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(rs, "_stage_patch_for_recovery", lambda *_a, **_k: None)
    session.add(ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id=OWNED,
        authority_status="authoritative", authority_revision=1,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="absent",
        seeded_at=datetime(2026, 8, 28, tzinfo=timezone.utc),
    ))
    session.commit()
    proxy_methods = []
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: proxy_methods.append(rs.request.method)
        or make_response(b'{"upstream":true}', 200),
    )

    for method in ("GET", "PATCH"):
        with app.test_request_context(
            f"/api/v3/content/{OWNED}/annotations?limit=100",
            method=method, json={} if method == "PATCH" else None,
        ):
            g.annotation_origin_device_id = DEVICE_ID
            response = rs.handle_annotations.__wrapped__(OWNED)
        assert response.status_code == 200

    assert proxy_methods == ["GET", "PATCH"]


def test_authority_skip_logs_once_per_book_with_structural_reason(
    app, session, monkeypatch,
):
    state = ub.KoboAnnotationBookState(
        user_id=USER_ID, book_id=BOOK_ID, content_id=OWNED,
        authority_status="unseeded", authority_revision=0,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="unknown",
    )
    session.add(state)
    session.commit()
    records = []
    structural_log = SimpleNamespace(
        info=lambda *args: records.append(args),
    )
    user = SimpleNamespace(id=USER_ID, kobo_two_way_annotation_sync=True)
    settings = SimpleNamespace(config_kobo_two_way_annotation_sync=True)

    for _attempt in range(2):
        assert authority.local_get_is_eligible(
            settings=settings, user=user, book_id=BOOK_ID,
            entitlement_id=OWNED, page_limit=100, device_id=DEVICE_ID,
            log=structural_log,
        ) is False

    assert len(records) == 1
    assert records[0][-1] == "authority_status_unseeded"


def test_owned_unseeded_get_forwards_upstream_failure_unchanged(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    session.add(ub.KoboAnnotationBookState(
        user_id=USER_ID,
        book_id=BOOK_ID,
        content_id=OWNED,
        authority_status="unseeded",
        authority_revision=0,
        generation_id="00000000-0000-0000-0000-000000000001",
        opaque_content_status="unknown",
    ))
    session.commit()

    upstream_body = b'{"error":"upstream unavailable"}'
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: make_response(
            upstream_body, 503,
            {"Retry-After": "17", "X-Upstream-Failure": "preserved"},
        ),
    )

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 503
    assert response.get_data() == upstream_body
    assert response.headers["Retry-After"] == "17"
    assert response.headers["X-Upstream-Failure"] == "preserved"


def test_book_state_insert_uses_contained_savepoint_on_active_session(
    session, monkeypatch,
):
    active_connection = session.connection()
    original_begin_contained_nested = ub.begin_contained_nested
    containment_calls = []

    def track_contained_nested(db_session):
        connection = db_session.connection()
        nested = original_begin_contained_nested(db_session)
        containment_calls.append((
            db_session is session,
            connection is active_connection,
            connection.connection.driver_connection.in_transaction,
        ))
        return nested

    monkeypatch.setattr(ub, "begin_contained_nested", track_contained_nested)

    state, normalized_content_id, failure = authority._book_state(
        USER_ID, BOOK_ID, OWNED,
    )

    assert failure is None
    assert normalized_content_id == OWNED
    assert state in session
    assert containment_calls == [(True, True, True)]


def test_owned_get_survives_normalized_book_state_insert_integrity_error(
    app, session, monkeypatch,
):
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    monkeypatch.setattr(
        rs, "proxy_to_kobo_reading_services",
        lambda **_kwargs: pytest.fail("renderer containment must not contact Kobo"),
    )
    monkeypatch.setattr(authority, "local_get_is_eligible", lambda **_kwargs: True)
    monkeypatch.setattr(authority, "_render_count_is_safe", lambda **_kwargs: True)
    session.add_all([
        _annotation("state-race-a", highlighted_text="private state text A"),
        _annotation("state-race-b", highlighted_text="private state text B"),
    ])
    session.commit()

    original_flush = session.flush
    inserted_content_ids = []

    def fail_book_state_flush(*args, **kwargs):
        pending = [
            row for row in session.new
            if isinstance(row, ub.KoboAnnotationBookState)
        ]
        if pending:
            inserted_content_ids.extend(row.content_id for row in pending)
            raise IntegrityError("simulated race", {}, RuntimeError("duplicate"))
        return original_flush(*args, **kwargs)

    monkeypatch.setattr(session, "flush", fail_book_state_flush)
    errors = []
    monkeypatch.setattr(rs.log, "error", lambda *args, **kwargs: errors.append(args))
    decorated_entitlement = f" {{ {OWNED.upper()} }} "

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        response = rs.handle_annotations.__wrapped__(decorated_entitlement)

    payload = response.get_json()
    assert response.status_code == 200
    assert [row["id"] for row in payload["annotations"]] == [
        "state-race-a", "state-race-b",
    ]
    assert [row["highlightedText"] for row in payload["annotations"]] == [
        "private state text A", "private state text B",
    ]
    assert re.fullmatch(
        r'W/"CWNG:[0-9a-f-]{36}:[0-9]+:[0-9a-f]{16}"',
        response.headers["ETag"],
    )
    first_etag = response.headers["ETag"]
    first_body = response.get_data()
    assert inserted_content_ids == [OWNED]
    assert len(errors) == 1
    assert errors[0][3] == 2
    assert "book_state" in repr(errors[0])
    assert "private state text" not in repr(errors[0])

    errors.clear()
    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        repeated = rs.handle_annotations.__wrapped__(decorated_entitlement)

    assert repeated.status_code == 200
    assert repeated.get_data() == first_body
    assert repeated.headers["ETag"] == first_etag
    assert inserted_content_ids == [OWNED, OWNED]
    assert len(errors) == 1
    assert errors[0][3] == 2
    assert "private state text" not in repr(errors[0])


def test_owned_get_row_render_exception_keeps_every_identity_and_text(
    app, session, monkeypatch,
):
    _owned(monkeypatch, session, 2)
    session.add_all([
        _annotation("render-a", highlighted_text="private render text A"),
        _annotation("render-b", highlighted_text="private render text B"),
    ])
    session.commit()

    original_fallback = authority._fallback_object

    def fail_one_row(annotation, entitlement_id):
        if annotation.annotation_id == "render-a":
            raise RuntimeError("must not log private render text A")
        return original_fallback(annotation, entitlement_id)

    monkeypatch.setattr(authority, "_fallback_object", fail_one_row)
    errors = []
    monkeypatch.setattr(rs.log, "error", lambda *args, **kwargs: errors.append(args))

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100", method="GET",
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    payload = response.get_json()
    assert response.status_code == 200
    assert [row["id"] for row in payload["annotations"]] == [
        "render-a", "render-b",
    ]
    assert [row["highlightedText"] for row in payload["annotations"]] == [
        "private render text A", "private render text B",
    ]
    assert len(errors) == 1
    assert errors[0][3] == 2
    assert "row_render_RuntimeError" in repr(errors[0])
    assert "private render text" not in repr(errors[0])


def test_owned_seeding_proxy_withholds_the_devices_cache_validators(
    app, session, monkeypatch,
):
    """A proxied owned GET must fetch a body, never inherit the device's 304.

    MEASURED 2026-09-06 on a Kobo Clara: an unseeded owned book's re-download
    proxied the device's ``If-None-Match`` (Kobo's own manifest ETag, cached
    from an earlier proxied GET) upstream.  Kobo answered ``304`` with a
    zero-length body, CWNG passed it through, and Nickel -- which empties a
    book's rows for the download and repopulates them from the response -- was
    left with nothing: all 8 device annotation rows were lost.

    That same response is why the book could never escape: seeding captures it
    and rejects any non-2xx status outright, so the capture ends
    ``seed_response_invalid``.  The book cannot reach ``authoritative``, and
    therefore never gets the local-answer path that refuses to 304 -- the wipe
    and the deadlock are the same 304.

    Kobo can answer bodilessly for more than one reason: a 304 from either cache
    validator, a 412 from either precondition.  All four are withheld, so a
    firmware that starts sending a date validator cannot reopen this wipe.

    An owned GET we are proxying is a request for content, not a cache
    revalidation: CWNG is the authority for the book and the device's validator
    belongs to Kobo, so it must not be forwarded.
    """
    book = SimpleNamespace(id=BOOK_ID, uuid=OWNED, title="Flatland", identifiers=[])
    monkeypatch.setattr(rs, "resolve_entitlement_ownership", lambda _content_id: book)
    # No KoboAnnotationBookState row: the book is unseeded, so the GET proxies.
    session.commit()

    seen = {}
    body = b'{"annotations":[],"nextPageOffsetToken":null}'

    class _Upstream:
        status_code = 200
        content = body

        def __init__(self):
            self.headers = rs.requests.structures.CaseInsensitiveDict(
                {"Content-Type": "application/json"}
            )

    def fake_request(**kwargs):
        seen["headers"] = kwargs.get("headers")
        return _Upstream()

    monkeypatch.setattr(rs.requests, "request", fake_request)

    with app.test_request_context(
        f"/api/v3/content/{OWNED}/annotations?limit=100",
        method="GET",
        headers={
            "If-None-Match": 'W/"A:1408092558-kobo-manifest-etag"',
            "If-Modified-Since": "Sat, 06 Sep 2026 12:00:00 GMT",
            "If-Match": 'W/"A:1408092558-kobo-manifest-etag"',
            "If-Unmodified-Since": "Sat, 06 Sep 2026 12:00:00 GMT",
            "Authorization": "Bearer device-token",
        },
    ):
        g.annotation_origin_device_id = DEVICE_ID
        response = rs.handle_annotations.__wrapped__(OWNED)

    assert response.status_code == 200
    forwarded = {str(name).lower() for name in seen["headers"].keys()}
    leaked = forwarded & {
        "if-none-match", "if-modified-since", "if-match", "if-unmodified-since",
    }
    assert not leaked, (
        f"the device's cache validators {sorted(leaked)} were forwarded to Kobo; "
        "a bodyless reply empties the device's annotations for this book and "
        "starves the seed capture"
    )
    assert "authorization" in forwarded, (
        "withholding the validators must not strip the rest of the request"
    )
