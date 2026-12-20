# SPDX-License-Identifier: GPL-3.0-or-later
"""A metadata search's log lines can be told apart and shown to an admin (#3026)."""

import io
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from cps import logger, search_metadata, search_trace

log = logging.getLogger("cps.metadata_provider.example")


@pytest.fixture
def written():
    """What the app's own log format writes out."""
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(logger.FORMATTER)
    level = log.level
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    yield out
    log.removeHandler(handler)
    log.setLevel(level)


def test_two_searches_at_once_keep_their_own_lines(written):
    together = threading.Barrier(2, timeout=10)

    @search_trace.traced
    def search(name):
        def detail():
            together.wait()  # both searches are logging at the same moment
            log.info("detail page of %s", name)
        with ThreadPoolExecutor() as pool:
            pool.submit(search_trace.carry(detail)).result()
        trace = search_trace.current()
        return trace.id, trace.lines()

    with ThreadPoolExecutor() as pool:
        (dune_id, dune), (emma_id, emma) = pool.map(search, ["Dune", "Emma"])
    log.info("something else")

    assert [line.split(": ", 1)[1] for line in dune] == ["detail page of Dune"]
    assert [line.split(": ", 1)[1] for line in emma] == ["detail page of Emma"]
    text = written.getvalue()
    assert f"[search {dune_id}] detail page of Dune" in text
    assert f"[search {emma_id}] detail page of Emma" in text
    assert "} something else" in text


@pytest.mark.parametrize("secret", [
    "https://www.googleapis.com/books/v1/volumes?q=dune&key=SECRET123",
    "https://comicvine.gamespot.com/api/search?api_key=SECRET123&query=dune",
    "Authorization: Bearer SECRET123",
])
def test_keys_are_blanked_in_the_panel_and_in_the_log(written, secret):
    @search_trace.traced
    def search():
        try:
            raise OSError("refused: " + secret)
        except OSError as error:
            log.exception("failed: %s", error)
        return search_trace.current().lines()

    shown = "\n".join(search())
    for text in (shown, written.getvalue()):
        assert "refused" in text
        assert "SECRET123" not in text


@pytest.mark.parametrize("admin", [True, False])
def test_only_an_admin_is_sent_the_log(monkeypatch, admin):
    class Source:
        __id__, __name__ = "example", "Example"
        active = True

        def search(self, query, generic_cover="", locale="en"):
            log.warning("429 Too Many Requests")
            raise RuntimeError("refused")

    monkeypatch.setattr(search_metadata, "cl", [Source()])
    monkeypatch.setattr(search_metadata, "current_user",
                        SimpleNamespace(view_settings={}, role_admin=lambda: admin))
    monkeypatch.setattr(search_metadata, "get_locale", lambda: "en")
    monkeypatch.setattr(search_metadata, "url_for", lambda *a, **k: "/cover.svg")
    monkeypatch.setattr(search_metadata, "_get_global_provider_enabled_map", dict)
    monkeypatch.setattr(search_metadata, "_get_provider_hierarchy", list)
    monkeypatch.setattr(search_metadata, "copy_current_request_context", lambda fn: fn)
    monkeypatch.setattr(search_metadata, "jsonify", json.dumps)
    monkeypatch.setattr(search_metadata, "make_response", json.loads)
    monkeypatch.setattr(search_metadata, "request", SimpleNamespace(
        form=SimpleNamespace(to_dict=lambda: {"query": "Dune"})))

    answer = search_metadata.metadata_search.__wrapped__()

    assert answer["providers"][0]["status"] == "error"
    if admin:
        assert any("429 Too Many Requests" in line for line in answer["log"]["lines"])
    else:
        assert "log" not in answer
