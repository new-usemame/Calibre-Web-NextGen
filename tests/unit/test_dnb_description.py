# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Descriptions of the German National Library sit behind links of a new form (#3491)."""
import pytest
import requests

from cps.metadata_provider.dnb import DNB

pytestmark = pytest.mark.unit

PAGE = ('<html><head><link href="/favicon.ico" rel="icon"/></head><body><div style="font-size:14px">'
        'Zähmt sie &amp; mehr.<br/>Was ist   besser – ohne Mann?<br/><br/>Quelle/Source: '
        '<a href="https://buchhandel.de/" target="_blank">buchhandel.de</a></div></body></html>')


def test_description_is_the_text_without_its_source_line(monkeypatch):
    response = requests.Response()
    response.status_code, response._content, response.encoding = 200, PAGE.encode("utf-8"), "utf-8"
    monkeypatch.setattr("cps.metadata_provider.dnb.requests.get", lambda *a, **k: response)
    book = {"blurb_urls": ["https://services.dnb.de/plus/idn/1/blurb/"], "comments": None}
    DNB()._fetch_comments(book)
    assert book["comments"] == "<p>Zähmt sie &amp; mehr.</p><p>Was ist besser – ohne Mann?</p>"


@pytest.mark.parametrize(("url", "wanted"), [
    ("https://services.dnb.de/plus/idn/1213002567/blurb/", True),
    ("http://deposit.dnb.de/cgi-bin/dokserv?id=1", True),
    ("https://d-nb.info/1213002567/04", False),
    ("https://services.dnb.de/plus/idn/1213002567/toc/", False),
])
def test_only_links_to_descriptions_are_opened(url, wanted):
    assert bool(DNB._BLURB_URL.match(url)) is wanted


def test_title_with_a_dash_and_an_author_is_asked_for_word_by_word():
    queries = DNB()._create_query_variations(title="Vengeful - Die Rache ist mein V. E. Schwab")
    assert [q.split(" NOT ")[0] for q in queries] == [
        f'{how}"Vengeful Die Rache ist mein V E Schwab"' for how in ("tit=", "tit all ", "WOE all ")]


def test_the_book_itself_comes_before_books_about_it():
    guide = {"title": "Der Vorleser, Bernhard Schlink : Inhalt", "authors": ["Meier, Anna"]}
    novel = {"title": "\x98Der\x9c Vorleser : Roman", "authors": ["Schlink, Bernhard"]}
    for query in ("Der Vorleser Bernhard Schlink", "Der Vorleser"):
        assert DNB()._closeness(query, novel) > DNB()._closeness(query, guide)


@pytest.mark.parametrize(("catalog", "title"), [
    ("Der Vorleser : Roman", "Der Vorleser"),
    ("Tannöd : ein Kriminalroman", "Tannöd"),
    ("QualityLand 2.0 : Kikis Geheimnis : Roman", "QualityLand 2.0 : Kikis Geheimnis"),
    ("Der Roman", "Der Roman"),
    ("Sapiens : eine kurze Geschichte der Menschheit", "Sapiens : eine kurze Geschichte der Menschheit"),
])
def test_the_kind_of_book_is_no_part_of_its_title(catalog, title):
    assert DNB()._clean_title(catalog) == title
