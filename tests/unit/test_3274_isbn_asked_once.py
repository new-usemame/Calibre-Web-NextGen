# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""#3274: Open Library is asked once a day for an ISBN, if its own edition carries that ISBN."""
import pytest

from cps.metadata_provider import openlibrary


@pytest.mark.unit
def test_an_isbn_is_asked_once_unless_the_answer_is_for_another_one(monkeypatch):
    asked = []

    def ask(criterion):
        asked.append(criterion)
        return [{"key": "/works/OL1W", "title": "Dune", "author_name": ["Frank Herbert"],
                 "editions": {"docs": [{"key": "/books/OL1M", "isbn": ["0441172717"]}]}}]
    monkeypatch.setattr(openlibrary, "_KEPT", openlibrary.OrderedDict())
    monkeypatch.setattr(openlibrary.OpenLibrary, "_ask", staticmethod(ask))
    provider = openlibrary.OpenLibrary()

    first = provider.search("isbn:9780441172719")
    first[0].authors.append("edited by the reader")
    again = provider.search("isbn:0-441-17271-7")
    assert len(asked) == 1
    assert (again[0].title, again[0].authors) == ("Dune", ["Frank Herbert"])

    provider.search("isbn:9780547928227")
    provider.search("isbn:9780547928227")
    assert len(asked) == 3
