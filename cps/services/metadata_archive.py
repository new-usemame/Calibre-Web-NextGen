# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Paths for archived metadata sidecars beside a book.

Archives are keyed by the book's ISBN-13 and the source name so two providers
can keep independent manifests and files::

    <book folder>/data/metadata/<isbn13>/<source>/

Only Open Library writes archives today, but the layout leaves room for other
providers without sharing a folder or manifest.
"""

import os

OPENLIBRARY_SOURCE = "openlibrary"


def archive_dir(book_dir, isbn13, source):
    """Return ``<book folder>/data/metadata/<isbn13>/<source>``."""
    return os.path.join(book_dir, "data", "metadata", isbn13, source)


def legacy_openlibrary_dir(book_dir):
    """Return the pre-ISBN layout directory ``data/openlibrary``."""
    return os.path.join(book_dir, "data", "openlibrary")
