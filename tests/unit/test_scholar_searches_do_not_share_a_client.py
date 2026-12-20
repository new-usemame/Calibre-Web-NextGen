# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""A Google Scholar search must never close a connection another search uses.

scholarly shares one HTTP client and closes it on every retry. The other
search's TLS data then lands in whatever file reused the socket's number; it
overwrote the header of cwa.db ("file is not a database").
"""

import threading

import httpx
import pytest

from cps.metadata_provider.scholar import google_scholar
from cps.services.Metadata import ProviderRefused

pytestmark = pytest.mark.unit

RESULT_PAGE = """
<div id="gs_res_glb" data-sva="/citations"></div>
<div class="gs_r gs_or gs_scl" data-cid="abc" data-rp="0"><div class="gs_ri">
  <h3 class="gs_rt"><a href="https://example.org/book">Found Book</a></h3>
  <div class="gs_a">A Writer - Some Press, 2020 - example.org</div>
  <div class="gs_rs">About the book</div>
  <div class="gs_fl"></div>
</div></div>
"""


@pytest.fixture
def scholar(monkeypatch):
    monkeypatch.setattr("scholarly._navigator.time.sleep", lambda _seconds: None)
    provider = google_scholar()
    provider.active = True
    return provider


def test_a_retrying_search_leaves_the_other_searchs_connection_open(scholar, monkeypatch):
    waiting, answer = threading.Event(), threading.Event()
    closed_while_in_use, found = [], []

    def get(client, url, **_kwargs):
        if "waiting" not in url:
            return httpx.Response(500, text="")
        waiting.set()
        assert answer.wait(10)
        closed_while_in_use.append(client.is_closed)
        return httpx.Response(200, text=RESULT_PAGE)

    monkeypatch.setattr(httpx.Client, "get", get)

    first = threading.Thread(target=lambda: found.extend(scholar.search("waiting")))
    first.start()
    try:
        assert waiting.wait(10)
        with pytest.raises(ProviderRefused):
            scholar.search("failing")
    finally:
        answer.set()
        first.join(10)

    assert closed_while_in_use == [False]
    assert [book.title for book in found] == ["Found Book"]


def test_a_search_after_a_failed_one_starts_with_an_open_client(scholar, monkeypatch):
    opened_closed = []

    def get(client, _url, **_kwargs):
        opened_closed.append(client.is_closed)
        return httpx.Response(500, text="")

    monkeypatch.setattr(httpx.Client, "get", get)
    for query in ("failing", "next"):
        opened_closed.clear()
        with pytest.raises(ProviderRefused):
            scholar.search(query)

    assert opened_closed and not any(opened_closed)
