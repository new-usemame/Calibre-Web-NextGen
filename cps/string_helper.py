# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import re


def strip_whitespaces(text):
    return re.sub(r"(^[\s\u200B-\u200D\ufeff]+)|([\s\u200B-\u200D\ufeff]+$)","", text)



def title_sort_name(title, regex):
    """Apply the configured library article rule to a metadata name."""
    if title is None:
        return ''
    try:
        if regex:
            match = re.compile(regex, re.IGNORECASE).search(title)
            if match:
                article = match.group(1)
                title = title[len(article):] + ', ' + article
    except Exception:
        # Preserve the library UDF fallback even for regex size/depth errors.
        pass
    return strip_whitespaces(title)


def has_same_words(sort, name):
    """Whether a sort name is only the name's own words in some order.

    "Austen, Jane" is; a pen name's real name, or "Tolkien 01", is not.
    """
    def words(text):
        return sorted(re.findall(r"[^\s,]+", (text or "").casefold()))
    return words(sort) == words(name)


def replace_author_sort(book_author_sort, old, new):
    """A book's author sort with one author's sort name exchanged."""
    return ' & '.join(new if part.strip() == old else part.strip()
                      for part in (book_author_sort or '').split('&'))
