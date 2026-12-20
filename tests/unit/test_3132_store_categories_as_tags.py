# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3132: the categories on a Kobo or Amazon listing become tags, and the rest
of a Kobo listing is read from its current page format.

The markup is cut from the two live "Harmonica For Dummies" listings the
reporter linked, fetched 2026-12-13.
"""
import json

import pytest
from bs4 import BeautifulSoup

pytestmark = pytest.mark.unit

KOBO_PAGE = """
<html><body>
<ul data-testid="categories"><li><a href="/ebooks/romance-2"><span>Romance</span></a></li></ul>
<h1 data-testid="title">Harmonica For Dummies</h1>
<div data-full-synopsis="">Learn to play the harmonica.</div>
<div data-testid="book-categories"><span>Categories</span>
<ul data-testid="categories-item-details">
<li><a data-testid="category-chip-techniques-1"><span class="chip--label">Techniques</span></a></li>
<li><a data-testid="category-chip-music"><span class="chip--label">Music</span></a></li>
<li><a data-testid="category-chip-comics"><span class="chip--label">Comics, Graphic Novels, &amp; Manga</span></a></li>
</ul></div>
</body></html>
"""

AMAZON_PAGE = """
<div id="dp-container">
<div id="wayfinding-breadcrumbs_feature_div"><ul>
<li><span><a href="/b?node=283155">Books</a></span></li><li aria-hidden="true">&rsaquo;</li>
<li><span><a href="/b?node=1">Arts &amp; Photography</a></span></li>
<li><span><a href="/b?node=4507"> Music </a></span></li>
<li><span><a href="/b?node=1773">Harmonicas</a></span></li>
</ul></div>
<span>Best Sellers Rank:</span> #678,274 in Kindle Store
(<a href="/gp/bestsellers/digital-text">See Top 100 in Kindle Store</a>)
<ul class="a-unordered-list a-nostyle a-vertical zg_hrsr">
<li><span> #8 in <a href="/gp/bestsellers/books/1">Harmonicas</a></span></li>
<li><span> #28 in <a href="/gp/bestsellers/books/4522">Folk &amp; Traditional Music (Books)</a></span></li>
</ul></div>
"""


class _Page:
    status_code = 200
    text = KOBO_PAGE

    def raise_for_status(self):
        pass


def test_kobo_listing_gives_its_own_categories_and_not_the_store_menu(monkeypatch):
    from cps.metadata_provider.kobo import Kobo

    provider = Kobo()
    monkeypatch.setattr(provider, "_get", lambda *a, **k: _Page())
    record = provider._fetch_detail("https://www.kobo.com/ca/en/ebook/harmonica-for-dummies-3", "", "en")
    assert record.tags == ["Techniques", "Music", "Comics", "Graphic Novels", "Manga"]


def _stream_page(*pieces):
    pushes = "".join(
        f"<script>self.__next_f.push({json.dumps([1, piece])})</script>" for piece in pieces)
    return KOBO_PAGE.replace("<div data-full-synopsis=\"\">Learn to play the harmonica.</div>", (
        '<meta name="description" content="Read &quot;Mistborn&quot; available from Rakuten Kobo. Once, a hero..."/>'
    )).replace("</body>", pushes + "</body>")


def test_kobo_book_record_is_read_from_the_pages_app_stream(monkeypatch):
    """Kobo dropped __NEXT_DATA__, which left results with no cover, date, ISBN or
    series and the shop's own blurb as the description."""
    from cps.metadata_provider.kobo import Kobo

    synopsis = "<p>Once, a hero\u2014arose.</p>\n<p>9:He failed.</p>"
    book = {
        "title": "Mistborn", "slug": "mistborn", "isbn": "9781429914567", "description": "$a1",
        "image": {"imageUrl": "//cdn.kobo.com/book-images/cb45/353/569/90/False/mistborn.jpg"},
        "publicationDate": "2010-04-01T00:00:00.0000000Z", "languageCode": "en",
        "series": {"name": "The Mistborn Saga", "number": "1"},
    }
    other = {**book, "slug": "the-hero-of-ages-1", "isbn": "9781429989817", "series": {"name": "Wrong", "number": "3"}}
    stream = (
        '1:I[123,["chunk.js"],"default"]\n'
        f'a1:T{len(synopsis.encode()):x},{synopsis}'
        f'a2:["$","div",null,{json.dumps({"item": book})}]\n'
        f'a3:{json.dumps([other])}\n')
    cut = stream.index("arose")  # Kobo splits the stream at arbitrary points
    page = _Page()
    page.text = _stream_page(stream[:cut], stream[cut:])
    provider = Kobo()
    monkeypatch.setattr(provider, "_get", lambda *a, **k: page)

    record = provider._fetch_detail("https://www.kobo.com/us/en/ebook/mistborn?sId=1", "generic.jpg", "en")

    assert record.description.startswith("Once, a hero\u2014arose.")
    assert record.description.endswith("9:He failed.")
    assert record.cover == "https://cdn.kobo.com/book-images/cb45/1200/1200/90/False/mistborn.jpg"
    assert (record.series, record.series_index) == ("The Mistborn Saga", 1)
    assert record.publishedDate == "2010-04-01"
    assert record.identifiers == {"kobo": "mistborn", "isbn": "9781429914567"}


def test_amazon_listing_gives_its_path_and_ranked_categories_once_each():
    from cps.metadata_provider.amazon import Amazon

    page = BeautifulSoup(AMAZON_PAGE, "lxml")
    assert Amazon._categories(page) == [
        "Arts & Photography", "Music", "Harmonicas", "Folk & Traditional Music"]


def test_amazon_listing_without_categories_gives_no_tags():
    from cps.metadata_provider.amazon import Amazon

    assert Amazon._categories(BeautifulSoup("<div id='dp-container'></div>", "lxml")) == []
