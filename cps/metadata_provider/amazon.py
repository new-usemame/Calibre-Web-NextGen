# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import concurrent.futures
import re
import requests
from bs4 import BeautifulSoup as BS  # requirement
from typing import List, Optional

try:
    import cchardet #optional for better speed
except ImportError:
    pass

from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata, ProviderRefused
import cps.logger as logger
from cps import search_trace

#from time import time
from operator import itemgetter
log = logger.create()


class Amazon(Metadata):
    __name__ = "Amazon"
    __id__ = "amazon"
    SUPPORTS_ISBN_QUERY = True
    FILLS_SERIES = True  # returns series and position (see metadata_helper)
    # CW #3648: a Firefox User-Agent alone isn't enough — Amazon's
    # bot detection 503s when the request lacks the full browser-shape
    # headers (Accept-Language, DNT, Sec-Fetch-*, Upgrade-Insecure-
    # Requests). Verified in cwn-local: minimal {UA, Accept,
    # Accept-Encoding} → status=503, body=2.6KB. Full browser headers
    # → status=200, body=1.1MB with the actual product list.
    headers = {
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:143.0) Gecko/20100101 Firefox/143.0',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate, br, zstd',
        'DNT': '1',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none',
        'Sec-Fetch-User': '?1',
        'Upgrade-Insecure-Requests': '1',
    }
    session = requests.Session()
    session.headers=headers

    @staticmethod
    def _series_from_bullet(text):
        """(series, position) from "Book X of Y: Series Title" or "Book X: Series
        Title", or (None, None). X may be a fractional position such as 24.5."""
        found = re.search(r'Book\s+(\d+(?:\.\d+)?)(?:\s+of\s+\d+)?:\s*(.+)',
                          str(text or "").strip(), re.IGNORECASE)
        if not found:
            return None, None
        position = float(found.group(1))
        return found.group(2).strip(), int(position) if position.is_integer() else position

    @staticmethod
    def _categories(page):
        """Tags from the category path above the title and the categories the book
        is ranked in. Either can be missing from a listing."""
        return Metadata.category_tags(
            link.get_text(" ", strip=True) for link in page.select(
                "#wayfinding-breadcrumbs_feature_div li a, .zg_hrsr li a"))

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        def inner(link, index) -> [dict, int]:
            if link.startswith("/sspa/"):
                return []  # sspa links are not book pages

            # Ensure link starts with / for proper URL construction
            if not link.startswith('/'):
                link = f"/{link}"

            try:
                r = self.session.get(f"https://www.amazon.com{link}", timeout=10)
                r.raise_for_status()
            except Exception as ex:
                log.warning(ex)
                return []
            
            # Try lxml first (faster), fallback to html.parser if needed
            try:
                long_soup = BS(r.text, "lxml")
            except Exception:
                long_soup = BS(r.text, "html.parser")
            
            soup2 = long_soup.find("div", attrs={"id": "dp-container"})
            if soup2 is None:
                return []
            if soup2.find("input", attrs={"name": "submit.preorder"}) is not None:
                log.debug(f"Skipping pre-order page: https://www.amazon.com{link}")
                return []  # pre-order page, ignore
            try:
                match = MetaRecord(
                    title = "",
                    authors = [],
                    source=MetaSourceInfo(
                        id=self.__id__,
                        description="Amazon Books",
                        link="https://amazon.com/"
                    ),
                    url = f"https://www.amazon.com{link}",
                    #the more searches the slower, these are too hard to find in reasonable time or might not even exist
                    publisher= "",  # very unreliable
                    publishedDate= "",  # very unreliable
                    id = None,  # ?
                    tags = Amazon._categories(soup2)
                )

                try:
                    desc_div = soup2.find("div", attrs={"data-feature-name": "bookDescription"})
                    if desc_div and desc_div.div and desc_div.div.div:
                        match.description = "<div>" + \
                            "\n".join([
                                str(node) for node in desc_div.div.div.children
                            ]) + \
                            "</div>"
                    else:
                        return []  # if there is no description it is not a book and therefore should be ignored
                except (AttributeError, TypeError):
                    return []  # if there is no description it is not a book and therefore should be ignored
                try:
                    match.title = soup2.find("span", attrs={"id": "productTitle"}).text.strip()
                except (AttributeError, TypeError):
                    match.title = ""
                try:
                    match.authors = [next(
                        filter(lambda i: i != " " and i != "\n" and not i.startswith("{"),
                                x.findAll(string=True))).strip()
                                    for x in soup2.findAll("span", attrs={"class": "author"})]
                except (AttributeError, TypeError, StopIteration):
                    match.authors = []
                try:
                    match.rating = int(
                        soup2.find(attrs={"id": "acrPopover"})["title"].split(" ")[0].split(".")[
                            0])  # first number in string
                except (AttributeError, ValueError, TypeError):
                    match.rating = 0
                try:
                    asin = soup2.find("input", attrs={"type": "hidden", "name": lambda x: x and x.lower()=="asin"})["value"]
                    match.identifiers = {"amazon": asin, "mobi-asin": asin}
                except (AttributeError, TypeError):
                    match.identifiers = {}
                try:
                    series_link = soup2.find(attrs={"data-feature-name": "seriesBulletWidget"})
                    series_text = series_link.find("a") if series_link else None
                    match.series, match.series_index = Amazon._series_from_bullet(
                        series_text.text if series_text else "")
                except (AttributeError, ValueError, TypeError):
                    match.series = None
                    match.series_index = None
                try:
                    cover_src = ""
                    # Look for the high-res cover image first
                    high_res_re = re.compile(r'"hiRes":"([^"]+)","thumb"')
                    for script in soup2.find_all("script"):
                        m = high_res_re.search(script.text or "")
                        if m:
                            cover_src = m.group(1)
                            break
                    if not cover_src:
                        # Try data-old-hires (Amazon's pre-rendered hi-res variant)
                        landing = soup2.find("img", attrs={"id": "landingImage"})
                        if landing:
                            cover_src = landing.get("data-old-hires", "") or landing.get("src", "") or ""
                    if not cover_src:
                        # Last resort: a-dynamic-image src is always small (e.g. _SY475_)
                        cover_src = soup2.find("img", attrs={"class": "a-dynamic-image"})["src"]
                    # Strip Amazon's dynamic-sizing token (e.g. ._SY475_.) so we
                    # serve the original full-resolution variant.
                    if cover_src:
                        cover_src = re.sub(r'(\._[A-Z0-9,_]+_\.)', '.', cover_src)
                    match.cover = cover_src
                except (AttributeError, TypeError):
                    match.cover = ""
                return match, index
            except Exception as e:
                log.error_or_exception(e)
                return []

        val = list()
        if self.active:
            # Tokenize via the shared Metadata.get_title_tokens so apostrophe-class
            # chars are stripped (issue #217) before Amazon URL-encodes them.
            # Amazon's catalog index stores the apostrophe-free form, so the
            # raw query `Alice's` → `Alice%27s` historically returned no hits.
            search_query = (self.isbn_lookup(query)
                            or " ".join(self.get_title_tokens(query, strip_joiners=False)) or query)
            q = {
                'unfiltered': '1',
                'sort': 'relevanceexprank',
                'search-alias': 'stripbooks',
                'i': 'digital-text',
                'field-keywords': search_query,
            }

            try:
                # `self.session.headers` is set at class definition to
                # the full browser-shape header dict above (CW #3648 —
                # Amazon serves 503 to minimal headers). No per-request
                # override needed.
                results = self.session.get(
                    "https://www.amazon.com/s",
                    params=q,
                    timeout=10,
                )
                results.raise_for_status()
            except requests.exceptions.HTTPError as e:
                # The search caller logs this refusal and reports it in the UI.
                code = getattr(getattr(e, "response", None), "status_code", None)
                status = {429: "rate_limited", 403: "blocked", 503: "blocked"}.get(code, "error")
                raise ProviderRefused(status, (
                    "%s refused the search (HTTP %s). It throttles automated lookups "
                    "from time to time; try again later." % ("Amazon", code)
                ))
            soup = BS(results.text, 'html.parser')
            links_list = []
            for result in soup.find_all(attrs={"data-component-type": "s-search-results"}):
                for a in result.find_all("a", href=lambda x: x and "digital-text" in x):
                    # Amazon often appends tracking parameters to URLs, strip them for
                    # deduplication. The URL alone is sufficient.
                    base_url = a["href"].split("?")[0]
                    if base_url not in links_list:
                        links_list.append(base_url)
            if len(links_list) == 0:
                log.info(f"No Amazon search results found for query: {query}")
                return []
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                fut = {executor.submit(search_trace.carry(inner), link, index) for index, link in enumerate(links_list[:3])}
                try:
                    val = list(map(lambda x : x.result(), concurrent.futures.as_completed(fut, timeout=15)))
                except concurrent.futures.TimeoutError:
                    log.warning("Amazon search timeout after 15 seconds")
                    val = []
        result = list(filter(lambda x: x, val))
        return [x[0] for x in sorted(result, key=itemgetter(1))] #sort by amazons listing order for best relevance
