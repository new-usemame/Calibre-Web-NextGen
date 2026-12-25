# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What a word in a book means, from Wiktionary (#325).

The server asks, not the reader's browser, so Wiktionary sees one server and
never who is reading. English Wiktionary explains words of every language in
English; the other editions have no such service (they answer 501, 2026-12-25).
"""
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import quote, unquote

import requests

from .. import constants

SITE = "https://en.wiktionary.org"
# Wikimedia allows 200 requests a minute to a client that says where it comes
# from, and 10 to one that doesn't (mediawiki.org/wiki/Wikimedia_APIs/Rate_limits).
AGENT = f"{constants.USER_AGENT} (https://github.com/new-usemame/Calibre-Web-NextGen)"
MAX_WORD = 60
MAX_MEANINGS = 8
_EDGES = " \t\r\n.,;:!?…·•*_\"'()[]{}<>«»‹›“”„‟‘’‚‛—–-/\\"


class DictionaryUnavailable(Exception):
    pass


class _Meaning(HTMLParser):
    """The words of a definition, and the word it is a form of ("past of go")."""

    def __init__(self):
        super().__init__()
        self.text, self.base, self._hidden, self._form = [], None, 0, False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script"):
            self._hidden += 1
        if "form-of-definition-link" in (attrs.get("class") or ""):
            self._form = True
        href = attrs.get("href") or ""
        if tag == "a" and self._form and self.base is None and href.startswith("/wiki/"):
            self.base = unquote(href[len("/wiki/"):].split("#")[0]).replace("_", " ")

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self._hidden:
            self._hidden -= 1

    def handle_data(self, data):
        if not self._hidden:
            self.text.append(data)


def _read(html):
    parser = _Meaning()
    parser.feed(html or "")
    parser.close()
    return " ".join("".join(parser.text).split()), parser.base


@lru_cache(maxsize=2000)
def _page(word):
    """Wiktionary's entries for exactly this spelling; None when it has none."""
    try:
        answer = requests.get(
            f"{SITE}/api/rest_v1/page/definition/{quote(word, safe='')}",
            headers={"User-Agent": AGENT}, timeout=(4, 8))
        if answer.status_code == 404:
            return None
        answer.raise_for_status()
        return answer.json()
    except (requests.RequestException, ValueError) as error:
        raise DictionaryUnavailable(str(error)) from error


def _entries(word, language):
    """Entries in the book's language, or in every language when it has none."""
    page = _page(word) or {}
    chosen = [page[language]] if language in page else list(page.values())
    entries = []
    for section in (section for sections in chosen for section in sections):
        meanings, bases = [], []
        for definition in section.get("definitions") or []:
            text, base = _read(definition.get("definition"))
            if text and len(meanings) < MAX_MEANINGS:
                meanings.append(text)
                bases.append(base)
        if meanings and all(bases):
            # "made: past of make; past of myek; past of mak" - the first will do.
            meanings = [m for m, base in zip(meanings, bases) if base == bases[0]]
        if meanings:
            entries.append({
                "word": word, "part_of_speech": section.get("partOfSpeech") or "",
                "language": section.get("language") or "", "meanings": meanings,
                "base": bases[0] if all(bases) else None,
            })
    return entries, language in page


def clean(text):
    """The selected word without the punctuation around it."""
    return " ".join((text or "").replace("\u00ad", "").split()).strip(_EDGES)


def spellings(word, language=""):
    """The ways to try a word: as printed, as in mid-sentence, without its 's."""
    found = []
    for spelling in (word, word.replace("’", "'")):
        for form in (spelling, spelling[:-2] if spelling.lower().endswith("'s") else spelling):
            # A capital may only mean the start of a sentence, so try without
            # first, except in German and Luxembourgish, where nouns have one.
            cases = (form.lower(), form) if form[:1].isupper() else (form,)
            for case in cases[::-1] if language in ("de", "lb") else cases:
                if case and case not in found:
                    found.append(case)
    return found


def look_up(text, language=""):
    """``{word, entries}`` for the selected text. No entries: not in Wiktionary."""
    word = clean(text)[:MAX_WORD]
    language = (language or "").lower().replace("_", "-").split("-")[0]
    fallback = None
    for spelling in spellings(word, language):
        entries, in_language = _entries(spelling, language)
        if not entries:
            continue
        if language and not in_language:
            fallback = fallback or (spelling, entries)
            continue
        return _answer(spelling, entries, language)
    return _answer(*fallback, language) if fallback else {"word": word, "entries": []}


def _answer(word, entries, language):
    # "went: simple past of go" is only half an answer, so add what "go" means.
    bases = list(dict.fromkeys(e["base"] for e in entries if e["base"] and e["base"] != word))
    for base in bases[:1]:
        parts = {e["part_of_speech"] for e in entries if e["base"] == base}
        more, _ = _entries(base, language)
        entries = entries + [e for e in more if e["part_of_speech"] in parts]
    return {"word": word, "url": f"{SITE}/wiki/{quote(word)}",
            "entries": [{k: v for k, v in e.items() if k != "base"} for e in entries[:12]]}
