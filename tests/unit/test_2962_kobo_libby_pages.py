# SPDX-License-Identifier: GPL-3.0-or-later
"""The Kobo opens Libby at ``reading_services_host``, which CWNG points at itself."""

import threading

import pytest
from flask import Flask

from cps import readingservices
from cps.api import api_v1
from .kobo_pairing_world import HEADERS
from .test_kobo_greenlet_offloads import _run_on_real_thread

HOME = "/api/v1/overdrive/thunder/libraries/lapl/pages/home"


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test"
    monkeypatch.setattr(readingservices.config, "config_kobo_sync", True, raising=False)
    monkeypatch.setattr(readingservices.config, "config_kobo_proxy", True, raising=False)
    app.register_blueprint(api_v1)  # shares the prefix
    app.register_blueprint(readingservices.readingservices_overdrive)
    return app.test_client()


def test_libby_pages_come_from_kobo(client, requests_mock):
    upstream = requests_mock.get(readingservices.KOBO_READING_SERVICES_URL + HOME,
                                 json={"rows": ["Available now"]},
                                 headers={"Content-Type": "application/json"})

    response = client.get(HOME + "?page=2", headers={
        **HEADERS, "Authorization": "Bearer kobo-token", "Cookie": "session=cwng"})

    assert (response.status_code, response.json) == (200, {"rows": ["Available now"]})
    sent = upstream.last_request
    assert sent.query == "page=2"
    assert sent.headers["Authorization"] == "Bearer kobo-token"
    assert "Cookie" not in sent.headers


def test_kobo_is_not_asked_when_the_store_proxy_is_off(client, monkeypatch, requests_mock):
    monkeypatch.setattr(readingservices.config, "config_kobo_proxy", False)

    assert client.get(HOME, headers=HEADERS).status_code == 404
    assert requests_mock.call_count == 0


def test_waiting_on_kobo_does_not_hold_up_other_requests(client, monkeypatch, requests_mock):
    # gevent runs unpatched: a socket wait on the request's own thread stops everyone.
    monkeypatch.setattr(readingservices.parallel, "run_blocking", _run_on_real_thread)
    waited_on = []

    def answer(request, context):
        waited_on.append(threading.get_ident())
        return "{}"

    requests_mock.get(readingservices.KOBO_READING_SERVICES_URL + HOME, text=answer,
                      headers={"Content-Type": "application/json"})
    assert client.get(HOME, headers=HEADERS).status_code == 200
    assert waited_on and waited_on[0] != threading.get_ident()
