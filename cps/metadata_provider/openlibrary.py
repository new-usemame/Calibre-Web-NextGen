# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Open Library metadata provider.
#
# API docs: https://openlibrary.org/dev/docs/api/search
# - Search:  https://openlibrary.org/search.json?q=...&fields=...&limit=N
# - Covers:  https://covers.openlibrary.org/b/id/{cover_id}-L.jpg
#            https://covers.openlibrary.org/b/olid/{olid}-L.jpg
#
# Open Library is the Internet Archive's public book catalog. Free to query,
# no API key. Its published limits are 1 request/second anonymously and
# 3 requests/second when the client identifies itself with a contact address
# (see the shared HTTP service for the limiter). Returns ISBN, OLID, work key,
# edition keys, language, publisher, year, subjects.

import re
from typing import Dict, List, Optional
from urllib.parse import quote

from cps import logger
from cps.isoLanguages import get_language_name
from cps.services.isbn import isbn13 as normalize_isbn
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata, ProviderRefused, parse_page_count
from cps.services.openlibrary_edition import (
    OLUnavailable,
    call_with_retries,
    edition_cover_id,
    edition_has_isbn,
    fetch_author,
    fetch_edition,
    fetch_marc,
    ordered_marc_locators,
    parse_marc,
    positive_cover_id,
    search_books,
    series_from_marc,
)


log = logger.create()

# "isbn:9781841761794" (also "ISBN 1-84176-179-6") — the form
# metadata_helper's SUPPORTS_ISBN_QUERY retry and the manual search box send.
_ISBN_Q = re.compile(r"^\s*isbn:\s*([0-9Xx\- ]+)\s*$")


class OpenLibrary(Metadata):
    __name__ = "Open Library"
    __id__ = "openlibrary"
    DESCRIPTION = "Open Library"
    META_URL = "https://openlibrary.org/"

    # search() resolves "isbn:<isbn>" through /isbn/<isbn>.json, so the
    # auto-fetch may retry this provider by the book's ISBN when the title
    # search misses (same contract as databazeknih.py).
    SUPPORTS_ISBN_QUERY = True
    # The edition record (and the MARC series fields) carry series + position,
    # so this provider can fill a series the winning provider left empty.
    FILLS_SERIES = True

    BOOK_URL_TEMPLATE = "https://openlibrary.org{key}"  # key starts with /works/...
    COVER_BY_ID_URL = "https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"
    COVER_BY_OLID_URL = "https://covers.openlibrary.org/b/olid/{olid}-L.jpg"

    SEARCH_FIELDS = ",".join([
        "key", "title", "author_name", "first_publish_year",
        "language", "isbn", "publisher", "cover_i", "cover_edition_key",
        "edition_key", "number_of_pages_median", "subject",
        # A document is a work: its ISBNs, publishers and languages are those of
        # every edition and translation together. "editions" adds the one edition
        # that matches the query.
        "editions", "editions.title", "editions.isbn", "editions.publisher",
        "editions.language", "editions.cover_i",
    ])

    SEARCH_LIMIT = 10
    # Foreground MARC enrichment is bounded: a search dialog must not wait on
    # Archive.org. The full set of locators is retrieved by the save task.
    MARC_MAX_LOCATORS = 1

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        if not self.active:
            return []

        # An ISBN query goes straight to the edition endpoint: one request, the
        # exact edition, and no title-tokenization guesswork.
        if m := _ISBN_Q.match(query or ""):
            isbn = normalize_isbn(m.group(1))
            if isbn:
                return self._search_by_isbn(isbn, generic_cover, locale)

        title_tokens = list(self.get_title_tokens(query, strip_joiners=False))
        if not title_tokens:
            return []
        isbn = self.isbn_lookup(query)
        if isbn:
            query_param, criterion = "isbn", quote(isbn)
        else:
            query_param = "q"
            criterion = "+".join(quote(t.encode("utf-8")) for t in title_tokens)

        # The search request goes through the shared Open Library HTTP service:
        # same rate limiter, explicit timeouts, bounded retries with backoff and
        # Retry-After handling. A refusal raises ProviderRefused so the search
        # surfaces show the remedy instead of "No results"; only a genuine
        # empty answer returns [].
        try:
            payload = call_with_retries(
                lambda: search_books(
                    criterion, OpenLibrary.SEARCH_FIELDS, OpenLibrary.SEARCH_LIMIT,
                    query_param=query_param),
                attempts=2, max_delay=8.0,
            )
        except OLUnavailable as exc:
            raise ProviderRefused(
                exc.status, OpenLibrary._refusal_message(exc.status)) from exc
        except ValueError as exc:
            raise ProviderRefused(
                "error",
                "Open Library returned data this server could not read.") from exc

        results: List[MetaRecord] = []
        for doc in payload.get("docs", []) or []:
            record = self._parse_doc(
                self._with_matching_edition(doc, isbn), generic_cover=generic_cover,
                locale=locale, isbn_match=bool(isbn),
            )
            if record is not None:
                results.append(record)
        return results

    @staticmethod
    def _with_matching_edition(doc: Dict, isbn: Optional[str] = None) -> Dict:
        """The work, described by its matching edition where the two differ."""
        editions = (doc.get("editions") or {}).get("docs") or []
        if not editions and not isbn:
            return doc
        edition = editions[0] if editions else {}
        merged = {**doc, "isbn": [isbn] if isbn else edition.get("isbn"),
                  "publisher": edition.get("publisher"), "language": edition.get("language")}
        if edition.get("title"):
            merged["title"] = edition["title"]
        cover_i = positive_cover_id(edition.get("cover_i"))
        if isbn:
            # An ISBN match is the exact edition: its cover, if any, is the
            # only one shown. A work-level cover belongs to a work or sibling
            # edition (one work can contain several volumes).
            merged.pop("cover_i", None)
            merged.pop("cover_edition_key", None)
            if cover_i is not None:
                merged["_edition_cover_i"] = cover_i
        elif cover_i is not None:
            merged["cover_i"] = cover_i
        return merged

    def _search_by_isbn(
        self, isbn: str, generic_cover: str, locale: str
    ) -> List[MetaRecord]:
        """Resolve an ISBN to its Open Library edition record.

        ``isbn`` is already an ISBN-13 (from ``cps.services.isbn.isbn13``),
        which is the form ``/isbn/<isbn>.json`` accepts for both ISBN-10 and
        ISBN-13 editions.
        """
        try:
            edition = call_with_retries(
                lambda: fetch_edition(isbn), attempts=2, max_delay=8.0)
        except OLUnavailable as exc:
            raise ProviderRefused(
                exc.status, OpenLibrary._refusal_message(exc.status)) from exc
        except ValueError as exc:
            raise ProviderRefused(
                "error",
                "Open Library returned data this server could not read.") from exc
        if not edition or not edition_has_isbn(edition, isbn):
            return []
        record = self._record_from_edition(edition, generic_cover, locale)
        return [record] if record else []

    def _record_from_edition(
        self, edition: Dict, generic_cover: str, locale: str
    ) -> Optional[MetaRecord]:
        """Build a MetaRecord from an /isbn/<isbn>.json edition object."""
        title = edition.get("title")
        if not title:
            return None
        work_key = self._work_key(edition)
        record = MetaRecord(
            id=work_key or edition.get("key") or title,
            title=title,
            authors=self._edition_authors(edition),
            url=self._book_url(edition, work_key),
            source=MetaSourceInfo(
                id=self.__id__,
                description=OpenLibrary.DESCRIPTION,
                link=OpenLibrary.META_URL,
            ),
        )
        record.cover = self._edition_cover_url(edition, generic_cover)
        record.publisher = self._first_or_none(edition.get("publishers"))
        record.publishedDate = self._publish_date(edition.get("publish_date"))
        record.page_count = parse_page_count(edition.get("number_of_pages"))
        record.languages = self._edition_languages(edition, locale)
        record.tags = self._truncate_subjects(edition.get("subjects"))
        record.identifiers = self._edition_identifiers(edition, work_key)
        record.series, record.series_index = self._series(edition)
        return record

    @staticmethod
    def _refusal_message(status: str) -> str:
        """Actionable remedy for a refused request; never a URL or an email."""
        if status == "rate_limited":
            return ("Open Library is throttling this server. Add a contact email "
                    "under Keys to raise the limit, or try again in a minute.")
        if status == "blocked":
            return "Open Library refused this request."
        return "Open Library did not answer. Try again shortly."

    @staticmethod
    def _work_key(edition: Dict) -> str:
        works = edition.get("works") or []
        if works and isinstance(works[0], dict):
            return works[0].get("key") or ""
        return ""

    @staticmethod
    def _book_url(edition: Dict, work_key: str) -> str:
        if work_key:
            return OpenLibrary.BOOK_URL_TEMPLATE.format(key=work_key)
        key = edition.get("key")
        if key:
            return OpenLibrary.BOOK_URL_TEMPLATE.format(key=key)
        return OpenLibrary.META_URL

    def _edition_authors(self, edition: Dict) -> List[str]:
        """Resolve the edition's structured author keys to display names.

        The shared author cache avoids a second request when the archive task
        saves the same edition right after the search. If no key can be
        resolved, fall back to the conservative ``by_statement`` parser.
        """
        names: List[str] = []
        for entry in edition.get("authors") or []:
            if not isinstance(entry, dict):
                continue
            key = entry.get("key")
            if not key:
                continue
            try:
                name = call_with_retries(
                    lambda key=key: fetch_author(key),
                    attempts=2, max_delay=8.0,
                )
            except (OLUnavailable, ValueError) as exc:
                log.debug("OpenLibrary: could not resolve author %s: %s", key, exc)
                continue
            if name and name not in names:
                names.append(name)
        return names or self._authors(edition)

    @staticmethod
    def _authors(edition: Dict) -> List[str]:
        """Author names from ``by_statement``, conservatively.

        ``by_statement`` is a bibliographic statement, not a structured author
        list: it can lead with "by", and can name editors, illustrators or
        translators. Only a plain statement is used, and a leading "by" is
        stripped. Anything that looks like a contributor list (semicolons,
        bracketed roles, "ed."/"ill."/"trans.") is left to the search endpoint,
        which returns proper author names.
        """
        by_statement = (edition.get("by_statement") or "").strip()
        if not by_statement:
            return []
        # A structured statement with several contributors is not safe to split.
        if ";" in by_statement or re.search(r"[\[\]]|\b(ed|eds|editor|editors|ill|illustrator|"
                                            r"trans|translator|tr)\b\.?", by_statement, re.I):
            return []
        name = re.sub(r"^\s*by\s+", "", by_statement, flags=re.I).strip(" .;,")
        return [name] if name else []

    @staticmethod
    def _edition_cover_url(edition: Dict, generic_cover: str) -> str:
        cover_id = edition_cover_id(edition)
        if cover_id is not None:
            return OpenLibrary.COVER_BY_ID_URL.format(cover_id=cover_id)
        return generic_cover

    @staticmethod
    def _publish_date(value) -> str:
        if not value:
            return ""
        text = str(value).strip()
        m = re.search(r"\b(1[4-9]\d\d|20\d\d)\b", text)
        return m.group(1) if m else text

    @staticmethod
    def _edition_languages(edition: Dict, locale: str) -> List[str]:
        languages: List[str] = []
        for entry in edition.get("languages") or []:
            code = entry.get("key", "").rsplit("/", 1)[-1] if isinstance(entry, dict) else ""
            if not code:
                continue
            try:
                name = get_language_name(locale, code)
            except Exception:
                name = None
            if name and name not in languages:
                languages.append(name)
        return languages

    @staticmethod
    def _edition_identifiers(edition: Dict, work_key: str) -> Dict[str, str]:
        identifiers: Dict[str, str] = {}
        isbn10 = OpenLibrary._first_or_none(edition.get("isbn_10"))
        isbn13 = OpenLibrary._first_or_none(edition.get("isbn_13"))
        # Prefer the ISBN-13; fall back to ISBN-10.
        isbn = isbn13 or isbn10
        if isbn:
            identifiers["isbn"] = isbn
        if work_key.startswith("/works/"):
            identifiers["openlibrary"] = work_key.split("/", 2)[-1]
        lccn = edition.get("lccn")
        if isinstance(lccn, list):
            lccn = lccn[0] if lccn else None
        if lccn:
            identifiers["lccn"] = str(lccn)
        ocaid = edition.get("ocaid")
        if ocaid:
            identifiers["internetarchive"] = ocaid
        return identifiers

    @staticmethod
    def _series(edition: Dict) -> tuple:
        """Series name/index from the edition's MARC 830/490 fields.

        The search endpoint has no series, but the edition's ``source_records``
        point at the MARC records the catalog was built from, and those carry
        the authoritative series statement. Foreground lookup is bounded to
        ``MARC_MAX_LOCATORS`` so a slow Archive.org cannot stall the dialog; the
        save task retrieves every locator. Expected per-source failures (a
        MARC-8 record, a download error, malformed data) are logged at debug
        and skipped so a later valid locator can still supply the series.
        """
        for item, fname, off, ln in ordered_marc_locators(edition)[:OpenLibrary.MARC_MAX_LOCATORS]:
            try:
                data = fetch_marc(item, fname, off, ln)
                name, index = series_from_marc(parse_marc(data))
                if name:
                    return name, index if index is not None else 0
            except (OLUnavailable, ValueError) as exc:
                log.debug("OpenLibrary: skipping MARC source %s/%s@%s: %s",
                          item, fname, off, exc)
                continue
        return None, 0

    def _parse_doc(
        self, doc: Dict, generic_cover: str, locale: str, isbn_match: bool = False
    ) -> Optional[MetaRecord]:
        title = doc.get("title")
        work_key = doc.get("key")
        if not title or not work_key:
            return None

        record = MetaRecord(
            id=work_key,
            title=title,
            authors=list(doc.get("author_name") or []),
            url=OpenLibrary.BOOK_URL_TEMPLATE.format(key=work_key),
            source=MetaSourceInfo(
                id=self.__id__,
                description=OpenLibrary.DESCRIPTION,
                link=OpenLibrary.META_URL,
            ),
        )
        if isbn_match:
            # Work-level cover_i/cover_edition_key can be a sibling volume.
            cover_id = positive_cover_id(doc.get("_edition_cover_i"))
            record.cover = (OpenLibrary.COVER_BY_ID_URL.format(cover_id=cover_id)
                            if cover_id is not None else generic_cover)
        else:
            record.cover = self._cover_url(doc, generic_cover=generic_cover)
        record.publisher = self._first_or_none(doc.get("publisher"))
        year = doc.get("first_publish_year")
        record.publishedDate = str(year) if year else ""
        # The work's typical length: a search doesn't say it per edition.
        record.page_count = parse_page_count(doc.get("number_of_pages_median"))
        record.languages = self._parse_languages(doc, locale=locale)
        record.tags = self._truncate_subjects(doc.get("subject"))
        record.identifiers = self._parse_identifiers(doc)
        return record

    @staticmethod
    def _cover_url(doc: Dict, generic_cover: str) -> str:
        cover_id = positive_cover_id(doc.get("cover_i"))
        if cover_id is not None:
            return OpenLibrary.COVER_BY_ID_URL.format(cover_id=cover_id)
        olid = doc.get("cover_edition_key")
        if olid:
            return OpenLibrary.COVER_BY_OLID_URL.format(olid=olid)
        return generic_cover

    @staticmethod
    def _first_or_none(value):
        if isinstance(value, list) and value:
            return value[0]
        return value or None

    @staticmethod
    def _parse_languages(doc: Dict, locale: str) -> List[str]:
        codes = doc.get("language") or []
        languages: List[str] = []
        for code3 in codes[:5]:
            try:
                name = get_language_name(locale, code3)
            except Exception:
                name = None
            if name and name not in languages:
                languages.append(name)
        return languages

    @staticmethod
    def _truncate_subjects(subjects) -> List[str]:
        if not subjects:
            return []
        return list(subjects[:8])

    @staticmethod
    def _parse_identifiers(doc: Dict) -> Dict[str, str]:
        identifiers: Dict[str, str] = {}
        # Pick a representative ISBN-13 first, fall back to ISBN-10.
        isbn = OpenLibrary._first_or_none(doc.get("isbn"))
        if isbn:
            identifiers["isbn"] = isbn
        # OLID (work key trimmed of the /works/ prefix) gives the Open Library
        # work URL in calibre conventions.
        work_key = doc.get("key") or ""
        if work_key.startswith("/works/"):
            identifiers["openlibrary"] = work_key.split("/", 2)[-1]
        return identifiers
