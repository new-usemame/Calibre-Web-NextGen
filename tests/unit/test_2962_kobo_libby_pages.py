# SPDX-License-Identifier: GPL-3.0-or-later
"""The Kobo opens Libby at ``reading_services_host``, which CWNG points at itself."""

import pytest
from flask import Flask

from cps import readingservices
from cps.api import api_v1
from .kobo_pairing_world import HEADERS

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
