# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3342: Kobo searches the storefront for the book's language.

The provider used to search kobo.com/us/en for every language except
Japanese, so Kobo added fclanguages=en and French editions were missed.
French now uses the Canadian French store, Japanese keeps the Japanese
store, and unknown/empty locales fall back to the US English default.
"""
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit


class _Response:
    def __init__(self, text="", url="https://www.kobo.com/us/en/search?query=x", status_code=200):
        self.text = text
        self.url = url
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _record(link):
    return SimpleNamespace(
        id=link, series=None, series_index=0, identifiers={}, title="La Bête intégrale",
    )


@pytest.mark.parametrize(("locale", "store"), [
    ("fr", "ca/fr"),
    ("fr-CA", "ca/fr"),
    ("fr_FR", "ca/fr"),
    ("fra", "ca/fr"),
    ("fre", "ca/fr"),
    (SimpleNamespace(language="fr"), "ca/fr"),
    ("ja", "jp/ja"),
    ("ja-JP", "jp/ja"),
    ("jpn", "jp/ja"),
    ("en", "us/en"),
    ("en-US", "us/en"),
    ("", "us/en"),
    (None, "us/en"),
    ("ru", "us/en"),
])
def test_search_url_uses_the_store_for_the_language(locale, store):
    from cps.metadata_provider.kobo import Kobo

    url = Kobo()._build_search_url("La Bête intégrale", locale)
    assert url.startswith(f"https://www.kobo.com/{store}/search?query="), url


@pytest.mark.parametrize(("locale", "header"), [
    ("fr", "fr-CA,fr;q=0.9"),
    ("ja", "ja-JP,ja;q=0.9"),
    ("en", "en-US,en;q=0.9"),
    ("", "en-US,en;q=0.9"),
])
def test_accept_language_follows_the_store(locale, header):
    from cps.metadata_provider.kobo import Kobo

    assert Kobo()._headers_for_locale(locale)["accept-language"] == header


def test_search_requests_the_french_store_for_french_locale(monkeypatch):
    from cps.metadata_provider.kobo import Kobo

    provider = Kobo()
    calls = []
    result = _record("https://www.kobo.com/ca/fr/ebook/la-bete-integrale")

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        calls.append(url)
        if url == provider.META_URL:
            return _Response()
        return _Response(
            '<a href="/ca/fr/ebook/la-bete-integrale">La Bête intégrale</a>',
            url=url,
        )

    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr(provider, "_apply_cookies", lambda headers: headers)
    monkeypatch.setattr(provider, "_fetch_detail", lambda link, cover, locale: result)

    assert provider.search("La Bête intégrale David Goudreault", "", "fr") == [result]
    assert any(
        url.startswith("https://www.kobo.com/ca/fr/search?query=") for url in calls
    ), calls


def test_search_falls_back_to_the_us_store_for_unknown_locale(monkeypatch):
    from cps.metadata_provider.kobo import Kobo

    provider = Kobo()
    calls = []

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        calls.append(url)
        if url == provider.META_URL:
            return _Response()
        return _Response("", url=url)

    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr(provider, "_apply_cookies", lambda headers: headers)

    assert provider.search("La Bête intégrale", "", "ru") == []
    assert any(
        url.startswith("https://www.kobo.com/us/en/search?query=") for url in calls
    ), calls


def test_isbn_query_uses_the_search_url_and_follows_the_redirected_edition(monkeypatch):
    from cps.metadata_provider.kobo import Kobo

    provider = Kobo()
    detail_url = "https://www.kobo.com/ca/fr/ebook/la-bete-integrale-9782760412668"
    result = _record(detail_url)
    calls = []
    fetched = []

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        calls.append(url)
        if url == provider.META_URL:
            return _Response()
        return _Response("", url=detail_url)

    def fake_detail(link, cover, locale):
        fetched.append((link, cover, locale))
        return result

    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr(provider, "_apply_cookies", lambda headers: headers)
    monkeypatch.setattr(provider, "_fetch_detail", fake_detail)

    assert Kobo.SUPPORTS_ISBN_QUERY is True
    assert provider.search("isbn:9782760412668", "", "fr") == [result]
    assert any(
        url.startswith("https://www.kobo.com/ca/fr/search?query=9782760412668") for url in calls
    ), calls
    assert fetched == [(detail_url, "", "fr")]


FRENCH = "https://www.kobo.com/ca/fr/ebook/la-bete-integrale"
ENGLISH = "https://www.kobo.com/us/en/ebook/la-bete-integrale"


def _page(row, publisher):
    return f"""<meta name="description" content="Les trois romans de la Bête en un seul volume.">
      <h1 data-testid="title">La Bête intégrale</h1>
      <dl><dt data-testid="series-product-type-and-number">{row}</dt>
      <dd data-testid="series-product-type-and-number"><a href="/x/series/la-bete">La Bête</a></dd></dl>
      <div class="bookitem-secondary-metadata"><ul>{publisher}</ul></div>"""


@pytest.mark.parametrize("sold_in_the_us", [True, False])
def test_an_edition_from_another_store_is_read_where_the_labels_are_english(monkeypatch, sold_in_the_us):
    """Series and publisher are found by their English labels, which only the US store has."""
    from cps.metadata_provider.kobo import Kobo

    provider, asked = Kobo(), []
    pages = {FRENCH: _page("Livre 3 -", "")}
    if sold_in_the_us:
        pages[ENGLISH] = _page("Book 3 -", "<li>Imprint: <span>Stanké</span></li>")

    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        asked.append((url, headers["accept-language"][:2]))
        return _Response(pages[url], url=url) if url in pages else _Response(url=url, status_code=404)

    monkeypatch.setattr(provider, "_get", fake_get)
    monkeypatch.setattr(provider, "_load_cookie", lambda: "")
    record = provider._fetch_detail(FRENCH, "", "fr")
    assert record.title == "La Bête intégrale"
    assert record.url == FRENCH, "the link opens the reader's own store"
    if sold_in_the_us:
        assert (record.series, record.series_index, record.publisher) == ("La Bête", 3, "Stanké")
        assert asked == [(ENGLISH, "en")]
    else:
        assert asked == [(ENGLISH, "en"), (FRENCH, "fr")]
