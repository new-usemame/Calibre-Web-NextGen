# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Admin control for archiving Open Library data with books.

The setting starts off, survives an upgrade, is read by the Keys panel, and
can only be changed by an administrator. Queue and task gating live in the
Open Library queue/task tests.
"""
from __future__ import annotations

import json

import pytest
from flask import Flask
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from cps import config_sql
from cps.config_sql import ConfigSQL

pytestmark = pytest.mark.unit


def _bare_config():
    cfg = ConfigSQL()
    for name in ("config_hardcover_token", "config_google_books_api_key",
                 "config_comicvine_api_key", "config_openlibrary_contact_email"):
        setattr(cfg, name, None)
    cfg.config_openlibrary_save_data = False
    return cfg


def _entry(payload, pid):
    entry = next((e for e in payload if e["id"] == pid), None)
    assert entry is not None, payload
    return entry


def _keys_payload(monkeypatch, cfg, admin=True):
    import cps.search_metadata as sm

    monkeypatch.setattr(sm, "config", cfg)
    monkeypatch.setattr(sm, "_is_admin_user", lambda: admin)
    app = Flask(__name__)
    with app.test_request_context("/metadata/keys"):
        resp = sm.metadata_keys.__wrapped__()
    return json.loads(resp.get_data(as_text=True))


def _save_setting(monkeypatch, cfg, payload, admin=True):
    import cps.search_metadata as sm

    monkeypatch.setattr(sm, "config", cfg)
    monkeypatch.setattr(sm, "_is_admin_user", lambda: admin)
    app = Flask(__name__)
    with app.test_request_context(
            "/metadata/openlibrary/save-data", method="POST", json=payload):
        return sm.metadata_openlibrary_save_data.__wrapped__()


def test_settings_column_is_added_on_upgrade_and_defaults_off(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'app.db'}")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE settings (id INTEGER PRIMARY KEY)"))
        connection.execute(text("INSERT INTO settings VALUES (1)"))
    with Session(engine) as session:
        config_sql._migrate_table(session, config_sql._Settings)
        row = session.query(config_sql._Settings).one()
        assert row.config_openlibrary_save_data is False
        row.config_openlibrary_save_data = True
        session.commit()
    with Session(engine) as session:
        config_sql._migrate_table(session, config_sql._Settings)
        assert session.query(config_sql._Settings).one().config_openlibrary_save_data is True
    engine.dispose()


def test_keys_payload_reports_the_setting(monkeypatch):
    cfg = _bare_config()
    payload = _keys_payload(monkeypatch, cfg, admin=True)
    openlibrary = _entry(payload, "openlibrary")
    assert openlibrary["save_data"] is False
    assert openlibrary["can_edit"] is True

    cfg.config_openlibrary_save_data = True
    payload = _keys_payload(monkeypatch, cfg, admin=True)
    assert _entry(payload, "openlibrary")["save_data"] is True


def test_non_admin_keys_payload_stays_read_only(monkeypatch):
    cfg = _bare_config()
    cfg.config_openlibrary_save_data = True
    payload = _keys_payload(monkeypatch, cfg, admin=False)
    openlibrary = _entry(payload, "openlibrary")
    assert openlibrary["can_edit"] is False
    assert "value" not in openlibrary


def test_admin_can_turn_the_setting_on_and_off(monkeypatch):
    cfg = _bare_config()
    saved = []
    cfg.save = lambda: saved.append(cfg.config_openlibrary_save_data)

    resp = _save_setting(monkeypatch, cfg, {"save_data": True})
    assert resp.status_code == 200
    assert json.loads(resp.get_data(as_text=True)) == {"save_data": True}
    assert cfg.config_openlibrary_save_data is True
    assert saved == [True]

    resp = _save_setting(monkeypatch, cfg, {"save_data": False})
    assert resp.status_code == 200
    assert json.loads(resp.get_data(as_text=True)) == {"save_data": False}
    assert cfg.config_openlibrary_save_data is False
    assert saved == [True, False]


def test_non_admin_cannot_change_the_setting(monkeypatch):
    cfg = _bare_config()
    resp = _save_setting(monkeypatch, cfg, {"save_data": True}, admin=False)
    assert resp.status_code == 403
    assert cfg.config_openlibrary_save_data is False


@pytest.mark.parametrize("payload", [{}, {"save_data": "true"}, {"save_data": 1}])
def test_invalid_setting_payload_is_rejected(monkeypatch, payload):
    cfg = _bare_config()
    resp = _save_setting(monkeypatch, cfg, payload)
    assert resp.status_code == 400
    assert cfg.config_openlibrary_save_data is False
