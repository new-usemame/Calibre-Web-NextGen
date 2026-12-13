# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""A metadata source's text can't run as code in the editor that shows it."""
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
