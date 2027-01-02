# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A metadata source's text can't run as code in the editor that shows it."""
from types import SimpleNamespace

import pytest

from cps.services.Metadata import MetaRecord, MetaSourceInfo

pytestmark = pytest.mark.unit


def _shown(**fields):
    from cps.search_metadata import _result_for_browser

    return _result_for_browser(MetaRecord(**{
        "id": "1", "title": "Title", "authors": ["A"], "url": "https://openlibrary.org/works/OL1W",
        "source": MetaSourceInfo(id="openlibrary", description="Open Library", link="https://openlibrary.org/"),
        **fields}))


def test_description_keeps_formatting_and_loses_code():
    shown = _shown(description="<p>A <b>bold</b> start</p><img src=x onerror=alert(1)><script>alert(2)</script>")
    assert "<b>bold</b>" in shown["description"]
    assert "<img" not in shown["description"]
    assert "<script" not in shown["description"]


@pytest.mark.parametrize("url, kept", [
    ("https://openlibrary.org/works/OL1W", True),
    ("javascript:alert(1)", False),
    ("", False),
    (None, False),
])
def test_only_web_links_reach_the_page(url, kept):
    assert _shown(url=url)["url"] == (url if kept else "")


def test_tags_and_publisher_are_shown_as_the_clean_up_rules_want_them(monkeypatch):
    # #2438: the editors offer what an automatic fetch would have written.
    from cps import search_metadata
    from cps.services import value_map as vm

    stored = {"tags": {"General": [], "Sci-Fi": ["Science Fiction"]},
              "publishers": {"Penguin Books Ltd": ["Penguin"], "Smashwords": []}}
    monkeypatch.setattr(vm, "incoming_rules", lambda field, *_args, **_kw: vm.IncomingRules(
        vm.ValueMap.from_rules(vm.clean_rules(field, stored[field])[0])))
    record = MetaRecord(
        id="1", title="Title", authors=["A"], url="https://openlibrary.org/works/OL1W",
        source=MetaSourceInfo(id="openlibrary", description="Open Library", link="https://openlibrary.org/"),
        tags=["general", "sci-fi", "Dragons"], publisher="penguin books ltd")
    shown = search_metadata._result_for_browser(record, search_metadata._clean_up_rules())
    assert shown["tags"] == ["Science Fiction", "Dragons"]
    assert shown["publisher"] == "Penguin"
    record.publisher = "Smashwords"
    assert search_metadata._result_for_browser(record, search_metadata._clean_up_rules())["publisher"] == ""


def test_results_say_which_tags_the_library_has(monkeypatch, tmp_path):
    # #1403: in the library's spelling, and without giving away a hidden tag.
    from cps import db, helper, search_metadata
    from tests.unit.koreader_library_world import LibraryWorld

    with_world = LibraryWorld(monkeypatch, tmp_path)
    try:
        with_world.session.add_all([db.Tags(name=name) for name in ("Science Fiction", "Éducation", "Secret")])
        with_world.session.commit()
        monkeypatch.setattr(search_metadata, "calibre_db", with_world.cdb)
        user = SimpleNamespace(role_edit=lambda: True, list_denied_tags=lambda: ["Secret"],
                               list_allowed_tags=lambda: [""])
        monkeypatch.setattr(search_metadata, "current_user", user)
        monkeypatch.setattr(helper, "current_user", user)
        results = [{"tags": ["science fiction", "Dragons, éducation", "Secret"]}, {"tags": None}]
        search_metadata._mark_library_tags(results)
    finally:
        with_world.close()
    assert results[0]["library_tags"] == ["Science Fiction", "Éducation"]
    assert results[1]["library_tags"] == []
