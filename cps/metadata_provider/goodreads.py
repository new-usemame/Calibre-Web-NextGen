# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Best-effort Goodreads metadata scraper (#303).

Maintenance note: Goodreads has no supported public API. Three things can rot:

* The search page answers scripts with a browser check, so books are looked up
  through the address the site's own search box asks for suggestions.
* A book page's JSON-LD lost description, genres, publisher, date and series in
  2026. Those are read from the page's ``__NEXT_DATA__`` script.
* Book pages get the browser check too, at times. It is HTTP 202 with an
  ``x-amzn-waf-action`` header, not an error status.

A field that goes missing is left empty, and a page nothing can be read from
still gives what its suggestion said.

Goodreads answers a genuine no-match with an empty list, so a refusal (429, 403
or the browser check) never means "no such book" and is raised for the search
layer to name. Swallowing it made a throttled search identical to a missing
book, which is what #303's reporter hit when a repeated lookup stopped finding
a book it had just found.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional, Tuple
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

from cps import constants, logger
from cps.services.Metadata import Metadata, MetaRecord, MetaSourceInfo, ProviderRefused, parse_page_count

log = logger.create()


class Goodreads(Metadata):
    __name__ = "Goodreads (best effort)"
    __id__ = "goodreads"
    FILLS_SERIES = True  # returns series and position (see metadata_helper)
    DESCRIPTION = __name__
    META_URL = "https://www.goodreads.com/"
    SEARCH_URL = "https://www.goodreads.com/book/auto_complete?format=json&q={}"
    SUPPORTS_ISBN_QUERY = True
    BROWSER_CHECK = "Goodreads asked for a browser check instead of answering. Try again later or use another source."
    TIMEOUT = (4, 8)
    MAX_RESULTS = 3
    HEADERS = {
        "User-Agent": constants.USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.8",
    }
    # "Title (Series Name, #24.5)" at the end of a book's name.
    _SERIES_SUFFIX = re.compile(
        r"^(?P<title>.+?)\s*\((?P<series>[^()#]+?),?\s*#(?P<index>\d+(?:\.\d+)?)\)\s*$")

    def search(self, query: str, generic_cover: str = "", locale: str = "en") -> List[MetaRecord]:
        if not self.active or not isinstance(query, str) or not query.strip():
            return []
        query = (self.isbn_lookup(query) or query).strip()
        session = requests.Session()
        session.headers.update(self.HEADERS)
        try:
            suggestions = self._fetch(session, self.SEARCH_URL.format(quote_plus(query))).json()
            books = self._parse_search(suggestions, query)
            if not isinstance(suggestions, list) or (suggestions and not books):
                raise ValueError("Goodreads suggestions have changed shape")
        except (requests.RequestException, ProviderRefused, ValueError, TypeError) as exc:
            # Not an empty result — see the module docstring (#303).
            log.warning("Goodreads search failed: %s", exc)
            raise

        records = []
        refusal = None
        # Sequential by design: politely avoid parallel page hammering.
        for link, known in books[:self.MAX_RESULTS]:
            try:
                record = self._parse_book(self._fetch(session, link).text, link, generic_cover, known)
                if record:
                    records.append(record)
            except ProviderRefused as exc:
                log.warning("Goodreads book fetch refused: %s", exc)
                refusal = exc
                break  # the next page would get the same check
            except requests.HTTPError as exc:
                log.warning("Goodreads book fetch refused: %s", exc)
                refusal = exc
            except (requests.RequestException, ValueError, TypeError) as exc:
                log.warning("Goodreads book fetch failed: %s", exc)
        # The search matched but every page was refused. Reporting that as no
        # results is the same lie as above; a partial read still wins.
        if refusal is not None and not records:
            raise refusal
        return records

    @classmethod
    def _fetch(cls, session: requests.Session, url: str) -> requests.Response:
        response = session.get(url, timeout=cls.TIMEOUT)
        if response.status_code == 202 or "x-amzn-waf-action" in response.headers:
            raise ProviderRefused("blocked", cls.BROWSER_CHECK)
        response.raise_for_status()
        return response

    @classmethod
    def _parse_search(cls, suggestions: object, query: str = "") -> List[Tuple[str, dict]]:
        """The suggested books as (page address, what is already known), likeliest first.

        Goodreads lists study guides and readers' own empty entries above the
        book itself. A title with nothing in it that wasn't asked for comes
        first, and among those the most rated. An author match would not help:
        only one of a book's authors is named, and it may be the other one.
        """
        if not isinstance(suggestions, list):
            return []
        asked = cls._words(query)
        found = {}
        for item in suggestions:
            book_url = item.get("bookUrl") if isinstance(item, dict) else None
            if not isinstance(book_url, str) or not book_url.startswith("/book/show/"):
                continue
            title = cls._name(item.get("bookTitleBare")) or cls._name(item.get("title")) or ""
            author = cls._name(item.get("author"))
            if author == "Unknown Author":
                author = None
            ratings = item.get("ratingsCount")
            order = (
                not cls._words(title.split(":")[0]) <= asked,
                -ratings if isinstance(ratings, (int, float)) else 0,
            )
            cover = item.get("imageUrl")
            known = {
                "name": cls._name(item.get("title")) or title,
                "author": author,
                "numberOfPages": item.get("numPages"),
                "aggregateRating": {"ratingValue": item.get("avgRating")},
                # "123._SY75_.jpg" is a thumbnail of "123.jpg".
                "image": re.sub(r"\._[A-Z0-9_]+_(?=\.\w+$)", "", cover)
                if isinstance(cover, str) and "/nophoto/" not in cover else None,
            }
            found.setdefault(urljoin(cls.META_URL, book_url.split("?")[0]), (order, known))
        return [(url, known) for url, (_, known) in sorted(found.items(), key=lambda book: book[1][0])]

    @staticmethod
    def _words(text: str) -> set:
        return set(re.findall(r"\w+", text.casefold()))

    @classmethod
    def _parse_book(cls, html: object, url: str, generic_cover: str = "",
                    known: Optional[dict] = None) -> Optional[MetaRecord]:
        data = {}
        soup = BeautifulSoup(html if isinstance(html, str) else "", "html.parser")
        # Each source overrides the ones before it, but only where it has a value.
        for source in (known or {}, cls._book_json_ld(soup), cls._book_page_data(soup, url)):
            data.update({key: value for key, value in source.items() if value})
        title = data.get("name")
        if not isinstance(title, str) or not title.strip():
            return None
        # Goodreads often names a book "Cross the Line (Alex Cross, #24)" and
        # leaves isPartOf out; the suffix is the only place the series is then.
        named_series = cls._SERIES_SUFFIX.match(title.strip())
        if named_series:
            title = named_series.group("title")
        authors = cls._names(data.get("author"))
        book_id = cls._book_id(url, data)
        record = MetaRecord(
            id=book_id,
            title=title.strip(),
            authors=authors,
            url=url,
            source=MetaSourceInfo(cls.__id__, cls.DESCRIPTION, cls.META_URL),
            cover=data.get("image") if isinstance(data.get("image"), str) else generic_cover,
        )
        record.description = data.get("description", "") if isinstance(data.get("description"), str) else ""
        record.publisher = cls._name(data.get("publisher"))
        record.publishedDate = cls._date(data.get("datePublished"))
        # An audio edition counts its discs here.
        if not re.search(r"audi|\bcd\b|cassette", str(data.get("bookFormat")), re.IGNORECASE):
            record.page_count = parse_page_count(data.get("numberOfPages"))
        record.identifiers = cls._identifiers(data, book_id)
        record.tags = cls._tags(data.get("genre"))
        aggregate = data.get("aggregateRating")
        if isinstance(aggregate, dict):
            record.rating = cls._rating(aggregate.get("ratingValue"))
        series = data.get("isPartOf")
        if isinstance(series, dict):
            record.series = cls._name(series)
            position = series.get("position")
            if isinstance(position, (int, float)):
                record.series_index = position
            elif isinstance(position, str):
                try:
                    record.series_index = float(position)
                except ValueError:
                    pass
        if not record.series and named_series:
            record.series = named_series.group("series").strip()
            position = float(named_series.group("index"))
            record.series_index = int(position) if position.is_integer() else position
        return record

    @classmethod
    def _book_page_data(cls, soup: BeautifulSoup, url: str) -> dict:
        """The page's own data about the book, under the JSON-LD names."""
        node = soup.select_one("script#__NEXT_DATA__")
        try:
            state = json.loads(node.string or "") if node else None
        except (json.JSONDecodeError, TypeError):
            return {}
        for key in ("props", "pageProps", "apolloState"):
            state = cls._dict(state).get(key)
        state = cls._dict(state)
        # The page also carries other books: the work's best-known edition and
        # what readers enjoyed next.
        books = [item for item in state.values()
                 if isinstance(item, dict) and item.get("__typename") == "Book" and item.get("title")]
        book_id = cls._book_id(url, {})
        book = next((item for item in books if str(item.get("legacyId")) == book_id), None)
        if book is None:
            return {}

        details = cls._dict(book.get("details"))
        # The JSON-LD calls every contributor an author: narrators, editors, cast.
        authors = []
        for edge in [book.get("primaryContributorEdge"), *cls._list(book.get("secondaryContributorEdges"))]:
            edge = cls._dict(edge)
            person = cls._dict(state.get(str(cls._dict(edge.get("node")).get("__ref"))))
            if "author" in str(edge.get("role")).lower() and cls._name(person):
                authors.append(cls._name(person))
        data = {
            "name": cls._name(book.get("title")),
            "author": authors,
            "image": cls._name(book.get("imageUrl")),
            "description": cls._name(book.get("description")),
            "publisher": details.get("publisher"),
            "datePublished": cls._day(details.get("publicationTime")),
            "numberOfPages": details.get("numPages"),
            "isbn": details.get("isbn"),
            "isbn13": details.get("isbn13"),
            "genre": [cls._name(cls._dict(entry).get("genre")) for entry in cls._list(book.get("bookGenres"))],
        }
        for entry in cls._list(book.get("bookSeries")):
            entry = cls._dict(entry)
            series = cls._dict(entry.get("series"))
            series = cls._dict(state.get(str(series.get("__ref")), series))
            if cls._name(series.get("title")):
                data["isPartOf"] = {"name": series["title"], "position": entry.get("userPosition")}
                break
        return data

    @staticmethod
    def _dict(value) -> dict:
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _list(value) -> list:
        return value if isinstance(value, list) else []

    @staticmethod
    def _day(milliseconds) -> Optional[str]:
        """The UTC day: Goodreads stores midnight in California."""
        try:
            moment = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=milliseconds)
        except (TypeError, ValueError, OverflowError):
            return None
        return moment.date().isoformat()

    @staticmethod
    def _book_json_ld(soup: BeautifulSoup) -> dict:
        for node in soup.select('script[type="application/ld+json"]'):
            try:
                payload = json.loads(node.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            candidates: Iterable = payload if isinstance(payload, list) else [payload]
            for item in candidates:
                if not isinstance(item, dict):
                    continue
                graph = item.get("@graph")
                nested = graph if isinstance(graph, list) else [item]
                for candidate in nested:
                    kinds = candidate.get("@type", []) if isinstance(candidate, dict) else []
                    if isinstance(kinds, str):
                        kinds = [kinds]
                    if "Book" in kinds:
                        return candidate
        return {}

    @staticmethod
    def _name(value):
        if isinstance(value, str):
            return value.strip() or None
        if isinstance(value, dict) and isinstance(value.get("name"), str):
            return value["name"].strip() or None
        return None

    @classmethod
    def _names(cls, value) -> List[str]:
        values = value if isinstance(value, list) else [value]
        return [name for item in values if (name := cls._name(item))]

    @staticmethod
    def _date(value):
        return value[:10] if isinstance(value, str) and re.match(r"^\d{4}", value) else None

    @staticmethod
    def _rating(value) -> int:
        try:
            return max(0, min(5, round(float(value))))
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _tags(value) -> List[str]:
        values = value if isinstance(value, list) else [value]
        return [v.strip() for v in values if isinstance(v, str) and v.strip()][:8]

    @staticmethod
    def _book_id(url: str, data: dict) -> str:
        match = re.search(r"/book/show/(\d+)", url)
        return match.group(1) if match else str(data.get("isbn") or url)

    @staticmethod
    def _identifiers(data: dict, book_id: str) -> dict:
        result = {"goodreads": book_id}
        for source, target in (("isbn", "isbn"), ("isbn13", "isbn")):
            value = data.get(source)
            if isinstance(value, str) and value.strip():
                result[target] = re.sub(r"[^0-9Xx]", "", value)
        return result
