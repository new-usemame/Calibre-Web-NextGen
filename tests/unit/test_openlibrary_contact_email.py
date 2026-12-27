# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Optional Open Library contact email: storage, API and request headers.

The address is not a secret, but it is personal data: these tests pin the
precedence, the admin-only read-back, the validation and the header/limiter
switch. No network is touched.
"""
from __future__ import annotations

import json

import pytest
from flask import Flask

from cps import constants
from cps.config_sql import ConfigSQL, normalize_contact_email
from cps.services import openlibrary_edition as ol

pytestmark = pytest.mark.unit

ENV_NAMES = (
    "OPENLIBRARY_CONTACT_EMAIL",
    "OPENLIBRARY_CONTACT_EMAIL_FILE",
)


def _bare_config():
    cfg = ConfigSQL()
    for name in ("config_hardcover_token", "config_google_books_api_key",
                 "config_comicvine_api_key", "config_openlibrary_contact_email"):
        setattr(cfg, name, None)
    return cfg


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("value, expected", [
    (" me@example.org ", "me@example.org"),
    ("me@example.org", "me@example.org"),
    ("foo", ""),
    ("a b@c.d", ""),
    ("x@y.z)", ""),
    ("<me@example.org>", ""),
    ("me@@example.org", ""),
    ("", ""),
    (None, ""),
])
def test_contact_email_validation(value, expected):
    assert normalize_contact_email(value) == expected


def test_long_address_is_rejected():
    assert normalize_contact_email("a" * 250 + "@example.org") == ""


def test_precedence_column_then_env_then_file(monkeypatch, tmp_path):
    secret = tmp_path / "email"
    secret.write_text("file@example.org\nignored\n", encoding="utf-8")
    monkeypatch.setenv("OPENLIBRARY_CONTACT_EMAIL", "env@example.org")
    monkeypatch.setenv("OPENLIBRARY_CONTACT_EMAIL_FILE", str(secret))
    cfg = _bare_config()

    assert cfg.resolved_openlibrary_contact_email() == "env@example.org"

    cfg.config_openlibrary_contact_email = "db@example.org"
    assert cfg.resolved_openlibrary_contact_email() == "db@example.org"

    # A bad column value must not mask a good env/file value.
    cfg.config_openlibrary_contact_email = "not an email"
    assert cfg.resolved_openlibrary_contact_email() == "env@example.org"

    monkeypatch.delenv("OPENLIBRARY_CONTACT_EMAIL")
    assert cfg.resolved_openlibrary_contact_email() == "file@example.org"


def test_invalid_file_value_resolves_to_empty(monkeypatch, tmp_path):
    secret = tmp_path / "email"
    secret.write_text("not-an-email\n", encoding="utf-8")
    monkeypatch.setenv("OPENLIBRARY_CONTACT_EMAIL_FILE", str(secret))
    assert _bare_config().resolved_openlibrary_contact_email() == ""


def _keys_payload(monkeypatch, cfg, admin=True):
    import cps.search_metadata as sm

    monkeypatch.setattr(sm, "config", cfg)
    monkeypatch.setattr(sm, "_is_admin_user", lambda: admin)
    app = Flask(__name__)
    with app.test_request_context("/metadata/keys"):
        resp = sm.metadata_keys.__wrapped__()
    return json.loads(resp.get_data(as_text=True))


def _entry(payload, pid):
    entry = next((e for e in payload if e["id"] == pid), None)
    assert entry is not None, payload
    return entry


def test_admin_sees_the_email_value_but_not_secret_keys(monkeypatch):
    cfg = _bare_config()
    cfg.config_openlibrary_contact_email = "me@example.org"
    cfg.config_hardcover_token = "super-secret"
    payload = _keys_payload(monkeypatch, cfg, admin=True)

    openlibrary = _entry(payload, "openlibrary")
    assert openlibrary["configured"] is True
    assert openlibrary["value"] == "me@example.org"
    assert openlibrary["kind"] == "email"
    assert openlibrary["secret"] is False
    assert openlibrary["label"] == "Contact email (optional)"
    assert openlibrary["placeholder"] == "you@example.org"
    assert openlibrary["signup_label"] == "Open Library API policy"

    hardcover = _entry(payload, "hardcover")
    assert "value" not in hardcover
    assert "super-secret" not in json.dumps(payload)


def test_non_admin_sees_only_configured_not_the_email(monkeypatch):
    cfg = _bare_config()
    cfg.config_openlibrary_contact_email = "me@example.org"
    payload = _keys_payload(monkeypatch, cfg, admin=False)

    openlibrary = _entry(payload, "openlibrary")
    assert openlibrary["configured"] is True
    assert "value" not in openlibrary
    assert "me@example.org" not in json.dumps(payload)


def test_existing_providers_keep_their_shape(monkeypatch):
    cfg = _bare_config()
    cfg.config_google_books_api_key = "gb-key"
    payload = _keys_payload(monkeypatch, cfg, admin=True)

    google = _entry(payload, "google")
    assert google["configured"] is True
    assert google["kind"] == "key"
    assert google["secret"] is True
    assert google["label"] == "API key"
    assert google["signup_label"] == "Get key"
    assert "value" not in google


def _save(monkeypatch, cfg, pid, payload, admin=True):
    import cps.search_metadata as sm

    monkeypatch.setattr(sm, "config", cfg)
    monkeypatch.setattr(sm, "_is_admin_user", lambda: admin)
    cfg.save = lambda: None
    app = Flask(__name__)
    with app.test_request_context(
            f"/metadata/keys/{pid}", method="POST", json=payload):
        return sm.metadata_keys_save.__wrapped__(pid)


def test_save_stores_a_valid_email(monkeypatch):
    cfg = _bare_config()
    resp = _save(monkeypatch, cfg, "openlibrary", {"value": " me@example.org "})
    body = json.loads(resp.get_data(as_text=True))

    assert resp.status_code == 200
    assert cfg.config_openlibrary_contact_email == "me@example.org"
    assert body["configured"] is True


@pytest.mark.parametrize("value", ["foo", "a b@c.d", "x@y.z)", "<x@y.z>"])
def test_save_rejects_an_invalid_email_and_stores_nothing(monkeypatch, value):
    cfg = _bare_config()
    resp = _save(monkeypatch, cfg, "openlibrary", {"value": value})
    body = json.loads(resp.get_data(as_text=True))

    assert resp.status_code == 400
    assert body == {"error": "invalid email"}
    assert cfg.config_openlibrary_contact_email is None


def test_blank_save_clears_the_email(monkeypatch):
    cfg = _bare_config()
    cfg.config_openlibrary_contact_email = "me@example.org"
    resp = _save(monkeypatch, cfg, "openlibrary", {"value": ""})
    body = json.loads(resp.get_data(as_text=True))

    assert resp.status_code == 200
    assert cfg.config_openlibrary_contact_email is None
    assert body["configured"] is False


def test_clearing_the_column_while_env_is_set_stays_configured(monkeypatch):
    monkeypatch.setenv("OPENLIBRARY_CONTACT_EMAIL", "env@example.org")
    cfg = _bare_config()
    cfg.config_openlibrary_contact_email = "db@example.org"
    resp = _save(monkeypatch, cfg, "openlibrary", {"value": ""})
    body = json.loads(resp.get_data(as_text=True))

    assert cfg.config_openlibrary_contact_email is None
    assert body["configured"] is True


def test_non_admin_cannot_save(monkeypatch):
    cfg = _bare_config()
    resp = _save(monkeypatch, cfg, "openlibrary", {"value": "me@example.org"},
                 admin=False)
    assert resp.status_code == 403
    assert cfg.config_openlibrary_contact_email is None


def test_headers_are_anonymous_without_an_email(monkeypatch):
    monkeypatch.setattr(ol, "_contact_email", lambda: "")
    assert ol.build_headers() == {"User-Agent": constants.USER_AGENT}


def test_headers_identify_the_server_with_an_email(monkeypatch):
    monkeypatch.setattr(ol, "_contact_email", lambda: "me@example.org")
    assert ol.build_headers() == {
        "User-Agent": f"{constants.USER_AGENT} (me@example.org)"}


def test_the_limiter_switches_to_the_identified_interval(monkeypatch):
    monkeypatch.setattr(ol, "_contact_email", lambda: "")
    assert ol.OL_LIMITER._interval_fn() == pytest.approx(1.1)

    monkeypatch.setattr(ol, "_contact_email", lambda: "me@example.org")
    assert ol.OL_LIMITER._interval_fn() == pytest.approx(0.4)
