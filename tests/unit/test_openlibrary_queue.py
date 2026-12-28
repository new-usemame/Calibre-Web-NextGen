# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Queueing is deduplicated per book, hidden from Tasks, and never raises."""
from __future__ import annotations

import pytest

import cps.services.openlibrary_save as save
import cps.tasks.openlibrary_savesearch as task_mod
from cps.services.worker import WorkerThread

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _clean_pending(monkeypatch):
    monkeypatch.setattr(save.config, "config_openlibrary_save_data", True, raising=False)
    save._PENDING.clear()
    yield
    save._PENDING.clear()


def _record(monkeypatch):
    calls = []

    def fake_add(user, task, hidden=False):
        calls.append((user, task, hidden))

    monkeypatch.setattr(WorkerThread, "add", fake_add)
    return calls


def test_three_requests_queue_one_hidden_task(monkeypatch):
    calls = _record(monkeypatch)
    for _ in range(3):
        save.queue_save_search_data(5)
    assert len(calls) == 1
    user, task, hidden = calls[0]
    assert user is None
    assert task.book_id == 5
    assert hidden is True


def test_none_is_ignored(monkeypatch):
    calls = _record(monkeypatch)
    save.queue_save_search_data(None)
    assert calls == []


def test_disabled_setting_queues_nothing(monkeypatch):
    calls = _record(monkeypatch)
    monkeypatch.setattr(save.config, "config_openlibrary_save_data", False, raising=False)
    save.queue_save_search_data(5)
    assert calls == []
    assert save._PENDING == {}


def test_forget_pending_allows_a_new_request(monkeypatch):
    calls = _record(monkeypatch)
    save.queue_save_search_data(5)
    save.forget_pending(5)
    save.queue_save_search_data(5)
    assert len(calls) == 2


def test_a_queue_failure_clears_the_pending_entry(monkeypatch):
    calls = []
    state = {"fail": True}

    def fake_add(user, task, hidden=False):
        calls.append((user, task, hidden))
        if state["fail"]:
            state["fail"] = False
            raise RuntimeError("worker unavailable")

    monkeypatch.setattr(WorkerThread, "add", fake_add)
    save.queue_save_search_data(5)
    assert 5 not in save._PENDING
    save.queue_save_search_data(5)
    assert len(calls) == 2


def test_the_pending_entry_expires(monkeypatch):
    calls = _record(monkeypatch)
    clock = [1000.0]
    monkeypatch.setattr(save.time, "monotonic", lambda: clock[0])
    save.queue_save_search_data(5)
    clock[0] += save._PENDING_TTL + 1
    save.queue_save_search_data(5)
    assert len(calls) == 2


def test_the_task_forgets_pending_as_its_first_action(monkeypatch):
    calls = _record(monkeypatch)
    save.queue_save_search_data(5)
    task = calls[0][1]

    class FakeDB:
        def __init__(self, **_kwargs):
            self.session = None

        def get_book(self, _book_id):
            return type("B", (), {"id": 5, "identifiers": []})()

    monkeypatch.setattr(task_mod.db, "CalibreDB", lambda **_kwargs: FakeDB())
    monkeypatch.setattr(task, "_save_book", lambda _book, _isbn: "saved")

    task.run(None)
    assert 5 not in save._PENDING
