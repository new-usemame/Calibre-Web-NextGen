# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Only an editor may queue the archive from /metadata/search.

The search response itself must stay available to every logged-in user, and a
malformed book id must be ignored rather than raising or queuing.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from flask import Flask

import cps.search_metadata as sm
import cps.services.openlibrary_save as save_mod

pytestmark = pytest.mark.unit


@pytest.fixture
def app():
    return Flask(__name__)


def _call(app, monkeypatch, data, *, editor=True, role_error=False):
    queued = []

    def role_edit():
        if role_error:
            raise RuntimeError("no role information")
        return editor

    monkeypatch.setattr(sm, "current_user", SimpleNamespace(
        view_settings={}, role_edit=role_edit))
    monkeypatch.setattr(sm, "cl", [])
    monkeypatch.setattr(sm, "get_locale", lambda: "en")
    monkeypatch.setattr(sm, "_get_global_provider_enabled_map", lambda: {})
    monkeypatch.setattr(sm, "_get_provider_hierarchy", lambda: [])
    monkeypatch.setattr(save_mod, "queue_save_search_data", queued.append)

    with app.test_request_context("/metadata/search", method="POST", data=data):
        response = sm.metadata_search.__wrapped__()
    return response, queued


def test_an_editor_with_a_valid_id_queues_one_save(app, monkeypatch):
    response, queued = _call(app, monkeypatch, {"query": "dune", "book_id": "2898"})
    assert response.status_code == 200
    assert queued == [2898]


@pytest.mark.parametrize("book_id", ["abc", "-5", "0", "", "1.5", "  ", None])
def test_an_invalid_id_is_ignored(app, monkeypatch, book_id):
    response, queued = _call(app, monkeypatch, {"query": "dune", "book_id": book_id})
    assert response.status_code == 200
    assert queued == []


def test_a_missing_id_queues_nothing(app, monkeypatch):
    response, queued = _call(app, monkeypatch, {"query": "dune"})
    assert response.status_code == 200
    assert queued == []


def test_a_non_editor_can_search_but_cannot_queue(app, monkeypatch):
    response, queued = _call(
        app, monkeypatch, {"query": "dune", "book_id": "2898"}, editor=False)
    assert response.status_code == 200
    assert response.get_json()["results"] == []
    assert queued == []


def test_an_unreadable_role_is_treated_as_no_edit(app, monkeypatch):
    response, queued = _call(
        app, monkeypatch, {"query": "dune", "book_id": "2898"}, role_error=True)
    assert response.status_code == 200
    assert queued == []
