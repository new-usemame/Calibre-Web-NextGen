# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

# Version from AutoCaliWeb - Created by - UsamaFoad & gelbphoenix

import os
import re
import datetime
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from html import escape
from typing import List, Optional
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError

import requests
from lxml import etree, html as lxml_html

from cps import logger, constants, search_trace
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata

from cps import isoLanguages
from flask_babel import get_locale

log = logger.create()


# Cover-validation strategy. portal.dnb.de's cover endpoint resets the TLS
# connection (instead of returning HTTP 404) for ISBNs without covers,
# surfacing as SSLError(SSLEOFError). Pre-fix, every search ran a
# synchronous 10-second GET per ISBN, racking up ~100s of wasted latency
# and ERROR-level log spam.
#
# Modes:
#   "skip" (default) — return the URL unconditionally; let the browser
#                      handle missing covers via the modal's <img onerror>
#                      fallback. Fast, zero log noise.
#   "head"           — quick HEAD probe (4s timeout, retries=0); accept
#                      2xx/3xx, treat connection-class errors as INFO.
#   "get"            — legacy GET-then-sniff-content-type behaviour, kept
#                      for ops who want to filter HTML wrappers and were
#                      relying on it.
_COVER_VALIDATION_MODE = (os.environ.get("CWA_DNB_COVER_VALIDATION") or "skip").strip().lower()
if _COVER_VALIDATION_MODE not in ("skip", "head", "get"):
    log.warning("CWA_DNB_COVER_VALIDATION=%r not recognised; falling back to 'skip'", _COVER_VALIDATION_MODE)
    _COVER_VALIDATION_MODE = "skip"

_COVER_PROBE_TIMEOUT_SECONDS = float(os.environ.get("CWA_DNB_COVER_PROBE_TIMEOUT", "4"))
_COVER_VALID_IMAGE_TYPES = ("image/jpeg", "image/jpg", "image/png", "image/webp", "image/bmp")


@lru_cache(maxsize=2048)
def _probe_dnb_cover(cover_url: str, mode: str) -> Optional[str]:
    """Probe a DNB cover URL and return it if usable, else None.

    Cached per (URL, mode) for the lifetime of the process so a re-search of
    the same ISBN is free. Connection-class failures (SSL EOF, conn reset)
    are an *expected* signal that DNB has no cover for the ISBN; we log
    them at DEBUG only.
    """
    try:
        if mode == "head":
            response = requests.head(cover_url, timeout=_COVER_PROBE_TIMEOUT_SECONDS, allow_redirects=True)
            if 200 <= response.status_code < 300:
                return cover_url
            log.debug("DNB cover HEAD %s -> HTTP %s", cover_url, response.status_code)
            return None
        # mode == "get"
        response = requests.get(cover_url, timeout=_COVER_PROBE_TIMEOUT_SECONDS)
        response.raise_for_status()
        content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        if content_type in _COVER_VALID_IMAGE_TYPES:
            return cover_url
        if "text/html" in content_type and response.content[:4] in (b"\xff\xd8\xff", b"\x89PNG"):
            return cover_url
        log.debug("DNB cover %s rejected: content-type=%r", cover_url, content_type)
        return None
    except requests.exceptions.HTTPError as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        log.debug("DNB cover not found (HTTP %s): %s", status, cover_url)
        return None
    except (requests.exceptions.SSLError,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout) as exc:
        # portal.dnb.de resets TLS for missing-cover ISBNs — expected.
        log.debug("DNB cover probe transport-level error for %s: %s", cover_url, exc)
        return None
    except Exception as exc:  # pragma: no cover  - defensive
        log.warning("DNB cover probe unexpected error for %s: %s", cover_url, exc)
        return None


class DNB(Metadata):
    __name__ = "Deutsche Nationalbibliothek"
    __id__ = "dnb"
    SUPPORTS_ISBN_QUERY = True
    FILLS_SERIES = True  # returns series and position (see metadata_helper)

    # Configuration defaults from original plugin
    cfg_guess_series = True
    cfg_append_edition_to_title = False
    cfg_fetch_subjects = 2  # Both GND and non-GND subjects
    cfg_skip_series_starting_with_publishers_name = True
    cfg_unwanted_series_names = [
        r'^Roman$', r'^Science-fiction$', r'^\[Ariadne\]$', r'^Ariadne$', r'^atb$', r'^BvT$',
        r'^Bastei L', r'^bb$', r'^Beck Paperback', r'^Beck\-.*berater', r'^Beck\'sche Reihe',
        r'^Bibliothek Suhrkamp$', r'^BLT$', r'^DLV-Taschenbuch$', r'^Edition Suhrkamp$',
        r'^Edition Lingen Stiftung$', r'^Edition C', r'^Edition Metzgenstein$', r'^ETB$', r'^dtv',
        r'^Ein Goldmann', r'^Oettinger-Taschenbuch$', r'^Haymon-Taschenbuch$', r'^Mira Taschenbuch$',
        r'^Suhrkamp-Taschenbuch$', r'^Bastei-L', r'^Hey$', r'^btb$', r'^bt-Kinder', r'^Ravensburger',
        r'^Sammlung Luchterhand$', r'^blanvalet$', r'^KiWi$', r'^Piper$', r'^C.H. Beck', r'^Rororo',
        r'^Goldmann$', r'^Moewig$', r'^Fischer Klassik$', r'^hey! shorties$', r'^Ullstein',
        r'^Unionsverlag', r'^Ariadne-Krimi', r'^C.-Bertelsmann', r'^Phantastische Bibliothek$',
        r'^Beck Paperback$', r'^Beck\'sche Reihe$', r'^Knaur', r'^Volk-und-Welt', r'^Allgemeine',
        r'^Premium', r'^Horror-Bibliothek$'
    ]

    MAXIMUMRECORDS = 50  # in no useful order: "Der Vorleser" has 284, mostly study guides
    MAXIMUMRESULTS = 10
    QUERYURL = 'https://services.dnb.de/sru/dnb?version=1.1&maximumRecords=%s&operation=searchRetrieve&recordSchema=MARC21-xml&query=%s'
    COVERURL = 'https://portal.dnb.de/opac/mvb/cover?isbn=%s'
    # deposit.dnb.de is the older form; no record of 200 had it in January 2027 (#3491).
    _BLURB_URL = re.compile(r'https?://(services\.dnb\.de/plus/idn/[0-9X]+/blurb/?$|deposit\.dnb\.de/)')

    def search(self, query: str, generic_cover: str = "", locale: str = "en") -> Optional[List[MetaRecord]]:
        if not self.active:
            return []

        idn = isbn = title = None
        if query.startswith('dnb-idn:'):
            idn = query.removeprefix('dnb-idn:').strip()
        elif query.startswith('isbn:'):
            isbn = query.removeprefix('isbn:').strip()
        else:
            title = query

        books = {}
        last_error = None
        with ThreadPoolExecutor(max_workers=5) as pool:
            # All ways of asking at once: a study guide can have the very words in its
            # title, so the first answer says little about whether the book is found.
            for records in [pool.submit(search_trace.carry(self._execute_query), query_str) for query_str in
                            self._create_query_variations(idn=idn, isbn=isbn, title=title)]:
                try:
                    records = records.result()
                except Exception as exc:
                    # A different query variation can still return usable records.
                    last_error = exc
                    continue
                for record in records:
                    try:
                        book_data = self._parse_marc21_record(record)
                        if book_data:
                            books.setdefault(book_data['idn'] or id(book_data), book_data)
                    except Exception as exc:
                        last_error = exc

            found = list(books.values())
            if title:
                found.sort(key=lambda book: self._closeness(title, book), reverse=True)
            found = found[:self.MAXIMUMRESULTS]
            # Each description is a page of its own.
            list(pool.map(self._fetch_comments, found))
        matches = []
        for book_data in found:
            try:
                match = self._create_meta_record(book_data, generic_cover)
                if match:
                    matches.append(match)
            except Exception as exc:
                last_error = exc

        if last_error is not None and not matches:
            raise last_error
        return matches

    def _closeness(self, query, book):
        """Sorts a record: by the author the query names, by how much of the words
        is the same, and with a description before without."""
        def words(text):
            return set(re.findall(r"\w+", (self._remove_sorting_characters(text) or "").casefold()))
        asked, names = words(query), words(" ".join(book['authors']))
        if not names & asked:
            names = set()
        # "Der Vorleser : Roman" is as good as "Der Vorleser".
        same = max(len(asked & found) / (len(asked | found) or 1) for found in (
            words(title) | names for title in (book['title'], (book['title'] or "").split(" : ")[0])))
        return bool(names) and words(book['authors'][0]) <= asked, same, bool(book.get('blurb_urls'))

    def _create_query_variations(self, idn=None, isbn=None, authors=None, title=None):
        """Create SRU query variations with increasing fuzziness"""
        if authors is None:
            authors = []

        queries = []

        if idn:
            queries.append(f'num={idn}')
        elif isbn:
            queries.append(f'num={isbn}')
        else:
            if title:
                title_tokens = list(self.get_title_tokens(title, strip_joiners=False))
                if title_tokens:
                    words = " ".join(title_tokens)
                    queries.append(f'tit="{words}"')
                    # That is the exact wording, and a dash in the title is part of it, which
                    # the words here have lost. And an author among them is in no title (#3491).
                    queries.append(f'tit all "{words}"')
                    queries.append(f'WOE all "{words}"')

        # Add filters to exclude non-book materials
        filtered_queries = []
        for q in queries:
            filtered_q = f'{q} NOT (mat=film OR mat=music OR mat=microfiches OR cod=tt)'
            filtered_queries.append(filtered_q)

        return filtered_queries

    def _execute_query(self, query, timeout=15):
        """Query DNB SRU API"""
        headers = {  
            'User-Agent': constants.USER_AGENT,  
            'Accept': 'application/xml, text/xml',  
            'Accept-Language': 'en-US,en;q=0.9,de;q=0.8',  
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive'
        }  

        log.info(f'DNB Query: {query}')

        query_url = self.QUERYURL % (self.MAXIMUMRECORDS, quote(query))
        log.info(f'DNB Query URL: {query_url}')

        response = requests.get(query_url, headers=headers, timeout=timeout)
        response.raise_for_status()

        xml_data = etree.XML(response.content)
        num_records = xml_data.xpath("./zs:numberOfRecords",
                                   namespaces={"zs": "http://www.loc.gov/zing/srw/"})[0].text.strip()
        log.info(f'DNB found {num_records} records')

        if int(num_records) == 0:
            return []

        return xml_data.xpath("./zs:records/zs:record/zs:recordData/marc21:record",
                            namespaces={'marc21': 'http://www.loc.gov/MARC21/slim',
                                      "zs": "http://www.loc.gov/zing/srw/"})

    def _parse_marc21_record(self, record):
        """Parse MARC21 XML record into book data"""
        ns = {'marc21': 'http://www.loc.gov/MARC21/slim'}

        book = {
            'series': None,
            'series_index': None,
            'pubdate': None,
            'languages': [],
            'title': None,
            'authors': [],
            'comments': None,
            'idn': None,
            'urn': None,
            'isbn': None,
            'ddc': [],
            'subjects_gnd': [],
            'subjects_non_gnd': [],
            'publisher_name': None,
            'publisher_location': None,
        }

        # Skip audio/video content
        try:
            mediatype = record.xpath("./marc21:datafield[@tag='336']/marc21:subfield[@code='a']", namespaces=ns)[0].text.strip().lower()
            if mediatype in ('gesprochenes wort'):
                return None
        except (IndexError, AttributeError):
            pass

        try:
            mediatype = record.xpath("./marc21:datafield[@tag='337']/marc21:subfield[@code='a']", namespaces=ns)[0].text.strip().lower()
            if mediatype in ('audio', 'video'):
                return None
        except (IndexError, AttributeError):
            pass

        # Extract IDN
        try:
            book['idn'] = record.xpath("./marc21:datafield[@tag='016']/marc21:subfield[@code='a']", namespaces=ns)[0].text.strip()
        except (IndexError, AttributeError):
            pass

        # Extract title from field 245
        self._extract_title_and_series(record, book, ns)

        # Extract authors from fields 100/700
        self._extract_authors(record, book, ns)

        # Extract publisher info from field 264
        self._extract_publisher_info(record, book, ns)

        # Extract ISBN from field 020
        self._extract_isbn(record, book, ns)

        # Extract subjects
        self._extract_subjects(record, book, ns)

        # Extract languages from field 041
        self._extract_languages(record, book, ns)

        # Links to descriptions, from field 856
        book['blurb_urls'] = [url for element in record.xpath(
            "./marc21:datafield[@tag='856']/marc21:subfield[@code='u']", namespaces=ns)
            if self._BLURB_URL.match(url := (element.text or '').strip())]

        # Apply series guessing if enabled
        if self.cfg_guess_series and (not book['series'] or not book['series_index']):
            self._guess_series_from_title(book)

        return book

    def _extract_title_and_series(self, record, book, ns):
        """Extract title and series from MARC21 field 245"""
        for field in record.xpath("./marc21:datafield[@tag='245']", namespaces=ns):
            title_parts = []

            # Get main title (subfield a)
            code_a = []
            for i in field.xpath("./marc21:subfield[@code='a']", namespaces=ns):
                code_a.append(i.text.strip())

            # Get part numbers (subfield n)
            code_n = []
            for i in field.xpath("./marc21:subfield[@code='n']", namespaces=ns):
                match = re.search(r"(\d+([,\.]\d+)?)", i.text.strip())
                if match:
                    code_n.append(match.group(1))

            # Get part names (subfield p)
            code_p = []
            for i in field.xpath("./marc21:subfield[@code='p']", namespaces=ns):
                code_p.append(i.text.strip())

            title_parts = code_a

            # Handle series extraction
            if code_a and code_n:
                if code_p:
                    title_parts = [code_p[-1]]

                # Build series name
                series_parts = [code_a[0]]
                for i in range(0, min(len(code_p), len(code_n)) - 1):
                    series_parts.append(code_p[i])

                for i in range(0, min(len(series_parts), len(code_n) - 1)):
                    series_parts[i] += ' ' + code_n[i]

                book['series'] = ' - '.join(series_parts)
                book['series'] = self._clean_series(book['series'], book['publisher_name'])

                if code_n:
                    book['series_index'] = code_n[-1]

            # Add subtitle (subfield b)
            try:
                subtitle = field.xpath("./marc21:subfield[@code='b']", namespaces=ns)[0].text.strip()
                title_parts.append(subtitle)
            except (IndexError, AttributeError):
                pass

            book['title'] = " : ".join(title_parts)
            book['title'] = self._clean_title(book['title'])

    def _extract_authors(self, record, book, ns):
        """Extract authors from MARC21 fields 100/700"""
        # Primary authors (field 100)
        for i in record.xpath("./marc21:datafield[@tag='100']/marc21:subfield[@code='4' and text()='aut']/../marc21:subfield[@code='a']", namespaces=ns):
            name = re.sub(r" \[.*\]$", "", i.text.strip())
            book['authors'].append(name)

        # Secondary authors (field 700)
        for i in record.xpath("./marc21:datafield[@tag='700']/marc21:subfield[@code='4' and text()='aut']/../marc21:subfield[@code='a']", namespaces=ns):
            name = re.sub(r" \[.*\]$", "", i.text.strip())
            book['authors'].append(name)

        # If no authors found, use all involved persons
        if not book['authors']:
            for i in record.xpath("./marc21:datafield[@tag='700']/marc21:subfield[@code='a']", namespaces=ns):
                name = re.sub(r" \[.*\]$", "", i.text.strip())
                book['authors'].append(name)

    def _extract_publisher_info(self, record, book, ns):
        """Extract publisher information from MARC21 field 264"""
        for field in record.xpath("./marc21:datafield[@tag='264']", namespaces=ns):
            # Publisher location (subfield a)
            if not book['publisher_location']:
                location_parts = []
                for i in field.xpath("./marc21:subfield[@code='a']", namespaces=ns):
                    location_parts.append(i.text.strip())
                if location_parts:
                    book['publisher_location'] = ' '.join(location_parts).strip('[]')

            # Publisher name (subfield b)
            if not book['publisher_name']:
                try:
                    book['publisher_name'] = field.xpath("./marc21:subfield[@code='b']", namespaces=ns)[0].text.strip()
                except (IndexError, AttributeError):
                    pass

            # Publication date (subfield c)
            if not book['pubdate']:
                try:
                    pubdate = field.xpath("./marc21:subfield[@code='c']", namespaces=ns)[0].text.strip()
                    match = re.search(r"(\d{4})", pubdate)
                    if match:
                        year = match.group(1)
                        book['pubdate'] = datetime.datetime(int(year), 1, 1, 12, 30, 0)
                except (IndexError, AttributeError):
                    pass

    def _extract_isbn(self, record, book, ns):
        """Extract ISBN from MARC21 field 020"""
        for i in record.xpath("./marc21:datafield[@tag='020']/marc21:subfield[@code='a']", namespaces=ns):
            try:
                isbn_regex = r"(?:ISBN(?:-1[03])?:? )?(?=[-0-9 ]{17}|[-0-9X ]{13}|[0-9X]{10})(?:97[89][- ]?)?[0-9]{1,5}[- ]?(?:[0-9]+[- ]?){2}[0-9X]"
                match = re.search(isbn_regex, i.text.strip())
                if match:
                    isbn = match.group()
                    book['isbn'] = isbn.replace('-', '')
                    break
            except AttributeError:
                pass

    def _extract_subjects(self, record, book, ns):
        """Extract subjects from MARC21 fields"""
        # GND subjects from field 689
        for i in record.xpath("./marc21:datafield[@tag='689']/marc21:subfield[@code='a']", namespaces=ns):
            book['subjects_gnd'].append(i.text.strip())

        # GND subjects from fields 600-655
        for f in range(600, 656):
            for i in record.xpath(f"./marc21:datafield[@tag='{f}']/marc21:subfield[@code='2' and text()='gnd']/../marc21:subfield[@code='a']", namespaces=ns):
                if not i.text.startswith("("):
                    book['subjects_gnd'].append(i.text.strip())

        # Non-GND subjects from fields 600-655
        for f in range(600, 656):
            for i in record.xpath(f"./marc21:datafield[@tag='{f}']/marc21:subfield[@code='a']", namespaces=ns):
                if not i.text.startswith("(") and len(i.text) >= 2:
                    book['subjects_non_gnd'].extend(re.split(',|;', self._remove_sorting_characters(i.text)))

    # def _extract_languages(self, record, book, ns):
        # """Extract languages from MARC21 field 041"""
        # for i in record.xpath("./marc21:datafield[@tag='041']/marc21:subfield[@code='a']", namespaces=ns):
            # lang_code = self._iso639_2b_as_iso639_3(i.text.strip())
            # book['languages'].append(lang_code)

    def _extract_languages(self, record, book, ns):
        """Extract languages from MARC21 field 041"""
        raw_languages = []
        for i in record.xpath("./marc21:datafield[@tag='041']/marc21:subfield[@code='a']", namespaces=ns):
            lang_code = i.text.strip()
            # Convert 'ger' to 'deu' for consistency
            if lang_code == 'ger':
                lang_code = 'deu'

            # Convert ISO code to English language name
            language_name = isoLanguages.get_language_name(get_locale(), lang_code)
            if language_name != "Unknown":
                raw_languages.append(language_name)
                #log.info(f"Converted {lang_code} to {language_name}")
            else:
                log.warning(f"Unknown language code from DNB: {lang_code}")

        book['languages'] = raw_languages

    def _fetch_comments(self, book):
        """The publisher's text from the first of the record's links that has one."""
        for url in book['blurb_urls']:
            try:
                response = requests.get(url, headers={'User-Agent': constants.USER_AGENT}, timeout=15)
                response.raise_for_status()
                book['comments'] = self._blurb_text(response.text)
            except Exception as ex:
                log.debug("DNB description %s: %s", url, ex)
                continue
            if book['comments']:
                break

    @staticmethod
    def _blurb_text(page):
        """The paragraphs of a blurb page as simple HTML, without its source line."""
        root = lxml_html.fromstring(page)
        for line_break in root.iter('br', 'p', 'div', 'h3'):
            line_break.text = '\n' + (line_break.text or '')
            line_break.tail = '\n' + (line_break.tail or '')
        lines = [re.sub(r'\s+', ' ', line).strip() for line in (root.text_content() or '').split('\n')]
        lines = [line for line in lines if line
                 and not re.match(r'(Quelle/Source:|Angaben aus der Verlagsmeldung)', line, re.IGNORECASE)]
        if any('Zugriff derzeit nicht möglich' in line for line in lines):
            return None
        return ''.join(f'<p>{escape(line, quote=False)}</p>' for line in lines) or None

    def _extract_edition(self, record, book, ns):
        """Extract edition from MARC21 field 250"""
        try:
            book['edition'] = record.xpath("./marc21:datafield[@tag='250']/marc21:subfield[@code='a']", namespaces=ns)[0].text.strip()
        except (IndexError, AttributeError):
            pass

    def _get_cover_url(self, book_data, generic_cover):
        if not book_data.get('isbn'):
            return generic_cover

        cover_url = self.COVERURL % book_data['isbn']

        try:
            # Test the actual response from DNB
            response = requests.head(cover_url, timeout=10)
            #log.info(f"DNB cover response status: {response.status_code}")
            #log.info(f"DNB cover content-type: {response.headers.get('content-type')}")

            if response.status_code == 200:
                return cover_url
        except Exception as e:
            log.error(f"DNB cover test failed: {e}")

        return generic_cover

    def _extract_image_url_from_html(self, html_content, original_url):
        """Extract actual image URL from DNB's HTML wrapper"""
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html_content, 'html.parser')
            img_tag = soup.find('img')
            if img_tag and img_tag.get('src'):
                img_src = img_tag['src']
                # If it's a relative URL, make it absolute
                if img_src.startswith('/'):
                    from urllib.parse import urljoin
                    return urljoin(original_url, img_src)
                elif img_src.startswith('http'):
                    return img_src
                else:
                    # If it's the same URL, we have a problem
                    if img_src == original_url:
                        return None
                    return img_src
        except Exception as e:
            log.error(f"Failed to extract image URL from HTML: {e}")
        return None

    def _get_validated_cover_url(self, book_data, generic_cover):
        """Resolve the DNB cover URL for *book_data*.

        See the `_COVER_VALIDATION_MODE` block at module top for strategy.
        Default ('skip') returns the URL unconditionally and lets the modal's
        <img onerror> fallback handle missing covers — fast and silent. The
        opt-in 'head' / 'get' modes preserve the legacy validation behaviour
        for ops who want strict server-side filtering.
        """
        isbn = book_data.get('isbn')
        if not isbn:
            return generic_cover

        cover_url = self.COVERURL % isbn

        if _COVER_VALIDATION_MODE == "skip":
            return cover_url

        # Cached probe so re-search for the same ISBN within a process is free.
        validated = _probe_dnb_cover(cover_url, _COVER_VALIDATION_MODE)
        return validated or generic_cover

    def _create_meta_record(self, book_data, generic_cover):
        """Create MetaRecord from parsed book data"""
        if not book_data.get('title') or not book_data.get('authors'):
            return None

        # Apply edition to title if configured
        title = book_data['title']
        if self.cfg_append_edition_to_title and book_data.get('edition'):
            title = f"{title} : {book_data['edition']}"

        # Clean author names
        authors = [self._remove_sorting_characters(author) for author in book_data['authors']]
        authors = [re.sub(r"^(.+), (.+)$", r"\2 \1", author) for author in authors]

        # Get validated cover URL
        cover_url = self._get_validated_cover_url(book_data, generic_cover)
        # log.info(cover_url)

        # Build publisher string
        publisher_parts = []
        if book_data.get('publisher_location'):
            publisher_parts.append(book_data['publisher_location'])
        if book_data.get('publisher_name'):
            publisher_parts.append(self._remove_sorting_characters(book_data['publisher_name']))
        publisher = " ; ".join(publisher_parts) if publisher_parts else ""

        # Select subjects based on configuration
        tags = []
        if self.cfg_fetch_subjects == 0:  # Only GND
            tags = self._uniq(book_data['subjects_gnd'])
        elif self.cfg_fetch_subjects == 1:  # GND if available, else non-GND
            tags = self._uniq(book_data['subjects_gnd']) if book_data['subjects_gnd'] else self._uniq(book_data['subjects_non_gnd'])
        elif self.cfg_fetch_subjects == 2:  # Both GND and non-GND
            tags = self._uniq(book_data['subjects_gnd'] + book_data['subjects_non_gnd'])
        elif self.cfg_fetch_subjects == 3:  # Non-GND if available, else GND
            tags = self._uniq(book_data['subjects_non_gnd']) if book_data['subjects_non_gnd'] else self._uniq(book_data['subjects_gnd'])
        elif self.cfg_fetch_subjects == 4:  # Only non-GND
            tags = self._uniq(book_data['subjects_non_gnd'])
        # cfg_fetch_subjects == 5: No subjects

        # Build identifiers
        identifiers = {}
        if book_data.get('idn'):
            identifiers['dnb-idn'] = book_data['idn']
        if book_data.get('isbn'):
            identifiers['isbn'] = book_data['isbn']
        if book_data.get('urn'):
            identifiers['urn'] = book_data['urn']
        if book_data.get('ddc'):
            identifiers['ddc'] = ",".join(book_data['ddc'])

        # Get cover URL
        # cover_url = generic_cover
        # if book_data.get('isbn'):
        #    cover_url = self.COVERURL % book_data['isbn']

        return MetaRecord(
            id=book_data.get('idn', ''),
            title=self._remove_sorting_characters(title),
            authors=authors,
            url=f"https://portal.dnb.de/opac.htm?method=simpleSearch&query={book_data.get('idn', '')}",
            source=MetaSourceInfo(
                id=self.__id__,
                description=self.__name__,
                link="https://portal.dnb.de/",
            ),
            cover=cover_url,
            description=book_data.get('comments', ''),
            series=self._remove_sorting_characters(book_data.get('series', '')) if book_data.get('series') else None,
            series_index=float(book_data.get('series_index', 0)) if book_data.get('series_index') else None,
            identifiers=identifiers,
            publisher=publisher,
            publishedDate=book_data['pubdate'].strftime('%Y-%m-%d') if book_data.get('pubdate') else None,
            languages=book_data.get('languages', []),
            tags=tags,
        )

    # Helper functions adapted from original plugin
    def _remove_sorting_characters(self, text):
        """Remove sorting word markers"""
        if text:
            return ''.join([c for c in text if ord(c) != 152 and ord(c) != 156])
        return None

    def _clean_title(self, title):
        """Clean up title"""
        if title:
            # Remove name of translator from title
            match = re.search(r'^(.+) [/:] [Aa]us dem .+? von(\s\w+)+$', self._remove_sorting_characters(title))
            if match:
                title = match.group(1)
            # "Der Vorleser : Roman" says what kind of book it is. No other source and hardly
            # a library has that in the title, so on import it counted as another book (#3491).
            title = re.sub(r'(?i)\s+:\s+(?:ein\s+)?(?:\w*roman|\w*thriller|\w*krimi|erzählung(?:en)?|novellen?'
                           r'|kurzgeschichten|gedichte)$', '', title)
        return title

    def _clean_series(self, series, publisher_name):
        """Clean up series"""
        if not series:
            return None

        # Series must contain at least one character
        if not re.search(r'\S', series):
            return None

        # Remove sorting word markers
        series = self._remove_sorting_characters(series)

        # Skip series starting with publisher name if configured
        if self.cfg_skip_series_starting_with_publishers_name and publisher_name:
            if publisher_name.lower() == series.lower():
                return None

            match = re.search(r'^(\w\w\w\w+)', self._remove_sorting_characters(publisher_name))
            if match:
                pubcompany = match.group(1)
                if re.search(r'^\W*' + pubcompany, series, flags=re.IGNORECASE):
                    return None

        # Check against unwanted series patterns
        for pattern in self.cfg_unwanted_series_names:
            try:
                if re.search(pattern, series, flags=re.IGNORECASE):
                    return None
            except re.error:
                pass

        return series

    def _guess_series_from_title(self, book):
        """Try to extract Series and Series Index from a book's title"""
        if not book.get('title'):
            return

        title = book['title']
        parts = re.split("[:]", self._remove_sorting_characters(title))

        if len(parts) == 2:
            # Make sure only one part contains digits
            if bool(re.search(r"\d", parts[0])) != bool(re.search(r"\d", parts[1])):
                if bool(re.search(r"\d", parts[0])):
                    indexpart = parts[0]
                    textpart = parts[1]
                else:
                    indexpart = parts[1]
                    textpart = parts[0]

                # Clean textpart
                match = re.match(r"^[\s\-–—:]*(.+?)[\s\-–—:]*$", textpart)
                if match:
                    textpart = match.group(1)

                # Extract series and index
                match = re.match(
                    r"^\s*(\S\D*?[a-zA-Z]\D*?)\W[\(\/\.,\s\-–—:]*(?:#|Reihe|Nr\.|Heft|Volume|Vol\.?|Episode|Bd\.|Sammelband|[B|b]and|Part|Kapitel|[Tt]eil|Folge)[,\-–—:\s#\(]*(\d+[\.,]?\d*)[\)\s\-–—:]*$",
                    indexpart)
                if match:
                    series = match.group(1)
                    series_index = match.group(2)

                    series = self._clean_series(series, book.get('publisher_name'))
                    if series and series_index:
                        book['series'] = series
                        book['series_index'] = series_index
                        book['title'] = textpart

    def _iso639_2b_as_iso639_3(self, lang):
        """Convert ISO 639-2/B to ISO 639-3"""
        mapping = {
            'ger': 'deu', 'fre': 'fra', 'dut': 'nld', 'chi': 'zho',
            'cze': 'ces', 'gre': 'ell', 'ice': 'isl', 'rum': 'ron',
        }
        """Convert ISO 639-2/B to ISO 639-1"""
        # mapping = {
            # 'ger': 'de', 'fre': 'fr', 'dut': 'nl', 'chi': 'zh',
            # 'cz': 'cs', 'gre': 'el', 'ice': 'is', 'rum': 'ro',
        # }

        return mapping.get(lang.lower(), lang)

    def _uniq(self, list_with_duplicates):
        """Remove duplicates from a list while preserving order"""
        unique_list = []
        for item in list_with_duplicates:
            if item not in unique_list:
                unique_list.append(item)
        return unique_list
