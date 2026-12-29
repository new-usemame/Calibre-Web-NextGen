# SPDX-License-Identifier: GPL-3.0-or-later
"""#3429: the Kobo store's answer is logged by size, never by content."""

from types import SimpleNamespace

import pytest

from cps import kobo


@pytest.mark.unit
def test_store_answer_is_logged_by_size_only(monkeypatch):
    lines = []
    monkeypatch.setattr(kobo, "request", SimpleNamespace(
        headers={}, method="GET", get_data=lambda: b""))
    monkeypatch.setattr(kobo, "remove_proxy_headers", lambda headers, config: None)
    monkeypatch.setattr(kobo, "_store_cookie_header", lambda cookie: "")
    monkeypatch.setattr(kobo, "get_store_url_for_current_request", lambda: "https://store.invalid/")
    monkeypatch.setattr(kobo.parallel, "run_blocking", lambda call: SimpleNamespace(
        content=b"A Private Purchase", status_code=200))
    monkeypatch.setattr(kobo.log, "debug", lambda message, *args: lines.append(message % args))

    kobo.make_request_to_kobo_store()

    assert lines == ["Content: 18 bytes", "StatusCode: 200"]
