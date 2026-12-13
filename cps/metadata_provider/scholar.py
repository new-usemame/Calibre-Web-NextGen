# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import itertools
import re
from typing import Dict, List, Optional
from urllib.parse import quote, unquote

try:
    from fake_useragent.errors import FakeUserAgentError
except (ImportError):
    FakeUserAgentError = BaseException
try:
    from scholarly import MaxTriesExceededException
    from scholarly._navigator import Navigator
    from scholarly._scholarly import _Scholarly
except FakeUserAgentError:
    raise ImportError("No module named 'scholarly'")

from cps import logger
from cps.services.Metadata import MetaRecord, MetaSourceInfo, Metadata, ProviderRefused

log = logger.create()

RESULT_LIST = re.compile(r"^gs_res_")


def _new_scholarly():
    """Return a scholarly client that only this search uses.

    scholarly's own ``Navigator`` is a singleton, so all searches share one
    HTTP client, and a search that retries closes it. Another search still
    waiting on that client then keeps reading and writing its old socket
    number. If SQLite has opened a database there, TLS data overwrites it.
    """
    client = _Scholarly()
    if not isinstance(getattr(client, "_Scholarly__nav", None), Navigator):
        raise RuntimeError("this scholarly version can't run separate searches")
    client._Scholarly__nav = type.__call__(Navigator)  # skips the singleton
    return client


class google_scholar(Metadata):
    __name__ = "Google Scholar"
    __id__ = "googlescholar"
    META_URL = "https://scholar.google.com/"

    def search(
        self, query: str, generic_cover: str = "", locale: str = "en"
    ) -> Optional[List[MetaRecord]]:
        val = list()
        if self.active:
            title_tokens = list(self.get_title_tokens(query, strip_joiners=False))
            if title_tokens:
                tokens = [quote(t.encode("utf-8")) for t in title_tokens]
                query = " ".join(tokens)
            scholarly = _new_scholarly()
            scholarly.set_timeout(20)
            scholarly.set_retries(2)
            refused = ProviderRefused(
                "blocked", "Google Scholar refused the search, as it often does for "
                "automated lookups. Try again later, or turn this source off.")
            try:
                found = scholarly.search_pubs(query)
                for result in itertools.islice(found, 10):
                    match = self._parse_search_result(
                        result=result, generic_cover="", locale=locale
                    )
                    if match:
                        val.append(match)
            except MaxTriesExceededException as e:
                # What scholarly ends in after a captcha or repeated refusals.
                log.warning(e)
                if not val:
                    raise refused from None
                return val
            # "Verifying your request" arrives as an ordinary page. A search that
            # really found nothing still has the (empty) list of results in it.
            page = getattr(found, "_soup", None)
            if not val and page is not None and not page.find(id=RESULT_LIST):
                raise refused
        return val

    def _parse_search_result(
        self, result: Dict, generic_cover: str, locale: str
    ) -> Optional[MetaRecord]:
        bib = result.get("bib", {}) if isinstance(result, dict) else {}
        title = bib.get("title") or ""
        if not title:
            return None
        match = MetaRecord(
            id=result.get("pub_url", result.get("eprint_url", "")),
            title=title,
            authors=bib.get("author", []) or [],
            url=result.get("pub_url", result.get("eprint_url", "")),
            source=MetaSourceInfo(
                id=self.__id__, description=self.__name__, link=self.META_URL
            ),
        )

        match.cover = result.get("image", {}).get("original_url", generic_cover)
        match.description = unquote(bib.get("abstract", "") or "")
        match.publisher = bib.get("venue", "") or ""
        pub_year = bib.get("pub_year")
        match.publishedDate = f"{pub_year}-01-01" if pub_year else ""
        match.identifiers = {"scholar": match.id}
        return match
