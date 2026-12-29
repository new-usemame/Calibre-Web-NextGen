# -*- coding: utf-8 -*-
# Calibre-Web-NextGen
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Metadata from the Bibliothèque nationale de France (catalogue.bnf.fr).

The national library catalogs every book published in France. Its SRU service
is open to everyone without a key, and its data is under the Licence Ouverte,
which asks for the source to be named. One answer holds the whole UNIMARC
record, so a search is one or two requests and no page is scraped.
"""

import re
import unicodedata
from html import escape
from typing import Dict, List, Optional

import requests
from lxml import etree

from cps import logger
from cps.isoLanguages import get_language_name
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata, ProviderRefused, parse_page_count

log = logger.create()

BASE_URL = "https://catalogue.bnf.fr"
MARC = "{info:lc/xmlns/marcxchange-v2}"
DIAGNOSTIC = "{http://www.loc.gov/zing/srw/diagnostic/}message"

# UNIMARC uses the bibliographic language codes, Calibre the terminology ones.
LANGUAGES = {
    "alb": "sqi", "arm": "hye", "baq": "eus", "bur": "mya", "chi": "zho", "cze": "ces", "dut": "nld",
    "fre": "fra", "geo": "kat", "ger": "deu", "gre": "ell", "ice": "isl", "mac": "mkd", "may": "msa",
    "per": "fas", "rum": "ron", "slo": "slk", "tib": "bod", "wel": "cym",
}
AUTHOR_ROLE = "070"
# The catalog matches these everywhere, and they say nothing about a book.
SMALL_WORDS = frozenset(
    "le la les un une des du de et en au aux the an of and or to in".split())
# What kind of book it is, written where a subtitle goes.
KIND_WORDS = frozenset("roman romans récit récits nouvelle nouvelles poèmes poésie théâtre essai essais "
                       "novel".split())
WORD = re.compile(r"\w+")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _words(text: str) -> List[str]:
    # An apostrophe ends a word here: the catalog knows "étranger", not "létranger".
    return [word for word in WORD.findall(_plain(text)) if len(word) > 1 or word.isdigit()]


def _clean(text: Optional[str]) -> str:
    # Control characters mark the article a title isn't sorted by.
    text = "".join(c for c in text or "" if unicodedata.category(c) != "Cc" or c.isspace())
    return " ".join(text.split())


def _isbn(text: str) -> Optional[str]:
    digits = re.sub(r"[^0-9Xx]", "", text or "").upper()
    return digits if len(digits) in (10, 13) else None


class _Record:
    """The fields of one UNIMARC record, by tag and subfield code."""

    def __init__(self, node):
        self.ark = (node.get("id") or "").rpartition("/")[2]
        self.fields = [
            (f.get("tag"), f.get("ind2"), [(s.get("code"), _clean(s.text)) for s in f if s.text])
            for f in node.iter(MARC + "datafield")]

    def all(self, *tags):
        return [dict(reversed(subfields)) for tag, _ind2, subfields in self.fields if tag in tags]

    def first(self, tag, code):
        return next((f[code] for f in self.all(tag) if f.get(code)), "")

    def title(self) -> str:
        parts = next(iter(self.all("200")), {})
        title = parts.get("a", "")
        volume = ". ".join(p for p in (parts.get("h"), parts.get("i")) if p)
        if volume:
            title = f"{title}, {volume}"
        subtitle = parts.get("e", "")
        if subtitle and subtitle.lower() not in KIND_WORDS:
            title = f"{title}: {subtitle}"
        return title

    def authors(self) -> List[str]:
        # 702 is for translators and the like, who sometimes carry the author's role.
        people = self.all("700", "701") or self.all("702")
        writers = [p for p in people if p.get("4") == AUTHOR_ROLE] or people[:1]
        return list(dict.fromkeys(
            " ".join(part for part in (p.get("b"), p.get("a")) if part) for p in writers))

    def publisher(self) -> Optional[str]:
        # In 214, the second indicator 0 is the publisher; others are the printer.
        for tag, ind2, subfields in self.fields:
            if tag == "210" or (tag == "214" and ind2 == "0"):
                name = dict(reversed(subfields)).get("c")
                if name:
                    return name
        return None

    def year(self) -> Optional[str]:
        # 8 characters of entry date, one of date type, then the year.
        match = re.match(r".{9}(\d{4})", self.first("100", "a"))
        return match.group(1) if match else None

    def series(self):
        # 461 is the work this volume belongs to. 225 and 410 name the
        # publisher's collection ("Folio"), which isn't a series.
        whole = next((f for f in self.all("461") if f.get("t")), None)
        if whole:
            name, volume = whole["t"], whole.get("v", "")
        else:
            title = next(iter(self.all("200")), {})
            name, volume = title.get("a", ""), title.get("h", "")
            if not volume:
                return None, 0
        number = re.search(r"\d+(?:[.,]\d+)?", volume)
        index = float(number.group().replace(",", ".")) if number else 0
        return name.rstrip(" ."), int(index) if index == int(index) else index

    def pages(self) -> Optional[int]:
        match = re.search(r"(\d+)\s*(?:p\b|pages)", self.first("215", "a"))
        return parse_page_count(match.group(1)) if match else None

    def isbns(self) -> List[str]:
        return [isbn for f in self.all("010") if (isbn := _isbn(f.get("a", "")))]

    def has_cover(self) -> bool:
        return any("remière de couverture" in f.get("b", "") for f in self.all("856"))


def parse_records(xml: bytes) -> List[_Record]:
    root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True))
    problem = root.findtext(f".//{DIAGNOSTIC}")
    if problem:
        raise ValueError(f"the catalog refused the search: {problem}")
    return [record for node in root.iter(MARC + "record")
            if (record := _Record(node)).ark and record.title()]


class BnF(Metadata):
    __name__ = "Bibliothèque nationale de France"
    __id__ = "bnf"
    SUPPORTS_ISBN_QUERY = True

    MAX_RESULTS = 10
    ASKED = 25
    TIMEOUT = 15

    def search(self, query: str, generic_cover: str = "", locale: str = "en") -> Optional[List[MetaRecord]]:
        if not self.active or not (query or "").strip():
            return []
        isbn = self.isbn_lookup(query)
        if isbn is None and re.fullmatch(r"[\d\s-]{9,16}[\dXx]", query.strip()):
            isbn = _isbn(query)
        if isbn is not None:
            isbn = _isbn(isbn)
            found = self._ask(f'bib.isbn adj "{isbn}"') if isbn else []
        else:
            found = self._by_words(_words(query))
        return [self._as_result(record, isbn, generic_cover, locale) for record in found[:self.MAX_RESULTS]]

    def _by_words(self, words: List[str]) -> List[_Record]:
        words = [w for w in words if w not in SMALL_WORDS] or words
        if not words:
            return []
        text = " ".join(words)
        everywhere = f'bib.anywhere all "{text}" and bib.title any "{text}" and bib.doctype any "a"'
        # One word naming the author keeps books *about* the author out.
        found = self._ask(f'{everywhere} and bib.author any "{text}"') if len(words) > 1 else []
        if not any(self._covers(record, words) for record in found):
            known = {record.ark for record in found}
            found += [record for record in self._ask(everywhere) if record.ark not in known]
        return sorted(found, key=lambda record: self._rank(record, words))

    @staticmethod
    def _covers(record: _Record, words: List[str]) -> bool:
        return set(words) <= set(_words(" ".join([record.title(), *record.authors()])))

    @staticmethod
    def _rank(record: _Record, words: List[str]):
        title = [w for w in _words(record.title()) if w not in SMALL_WORDS]
        here = {*title, *_words(" ".join(record.authors()))}
        return (sum(w not in here for w in words), sum(w not in words for w in title),
                not record.isbns(), not record.has_cover(), -int(record.year() or 0))

    def _ask(self, cql: str) -> List[_Record]:
        response = requests.get(f"{BASE_URL}/api/SRU", timeout=self.TIMEOUT, params={
            "version": "1.2", "operation": "searchRetrieve", "query": cql,
            "recordSchema": "unimarcXchange", "maximumRecords": self.ASKED})
        if response.status_code in (403, 429, 503):
            raise ProviderRefused(
                "rate_limited" if response.status_code == 429 else "blocked",
                f"The BnF catalog refused the request (HTTP {response.status_code}); try again later.")
        response.raise_for_status()
        return parse_records(response.content)

    def _as_result(self, record: _Record, asked_isbn, generic_cover: str, locale: str) -> MetaRecord:
        series, series_index = record.series()
        isbns = record.isbns()
        identifiers: Dict[str, str] = {"bnf": record.ark}
        if isbns:
            identifiers["isbn"] = asked_isbn if asked_isbn in isbns else isbns[0]
        language = record.first("101", "a")
        year = record.year()
        summary = record.first("330", "a")
        page = f"{BASE_URL}/ark:/12148/{record.ark}"
        return MetaRecord(
            id=record.ark,
            title=record.title(),
            authors=record.authors(),
            url=page,
            source=MetaSourceInfo(id=self.__id__, description=self.__name__, link=BASE_URL + "/"),
            cover=(f"{BASE_URL}/couverture?appName=NE&idArk=ark:/12148/{record.ark}&couverture=1"
                   if record.has_cover() else generic_cover),
            description=f"<p>{escape(summary)}</p>" if summary else "",
            series=series,
            series_index=series_index,
            identifiers=identifiers,
            publisher=record.publisher(),
            publishedDate=f"{year}-01-01" if year else None,
            languages=[get_language_name(locale, LANGUAGES.get(language, language))] if language else [],
            tags=self.category_tags(f.get("a", "") for f in record.all("606", "608")),
            page_count=record.pages(),
        )
