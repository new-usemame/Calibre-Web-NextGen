# SPDX-License-Identifier: GPL-3.0-or-later
"""What a UNIMARC record of the French national library becomes (#3427)."""

from types import SimpleNamespace

import pytest

from cps.metadata_provider import bnf

pytestmark = pytest.mark.unit


def _record(ark, *fields):
    return f'<m:record id="ark:/12148/{ark}">' + "".join(
        f'<m:datafield tag="{tag}" ind1=" " ind2="{ind2}">'
        + "".join(f'<m:subfield code="{code}">{text}</m:subfield>' for code, text in subfields)
        + "</m:datafield>" for tag, ind2, subfields in fields) + "</m:record>"


def _search(monkeypatch, query, *records):
    answer = ('<r xmlns:m="info:lc/xmlns/marcxchange-v2">' + "".join(records) + "</r>").encode()
    monkeypatch.setattr(bnf.requests, "get", lambda *_a, **_k: SimpleNamespace(
        status_code=200, content=answer, raise_for_status=lambda: None))
    monkeypatch.setattr(bnf, "get_language_name", lambda _locale, code: code)
    return bnf.BnF().search(query, "generic", "fr")


COMIC = _record(
    "cb1", ("010", " ", [("a", "978-2-413-00201-7")]), ("100", " ", [("a", "20171120d2017    m  y0frey50      ba")]),
    ("101", " ", [("a", "fre")]), ("200", " ", [("a", "Le cosmos est mon campement"), ("e", "roman")]),
    ("214", "0", [("a", "[Paris]"), ("c", "Delcourt")]), ("214", "3", [("c", "Imprimeur")]),
    ("215", " ", [("a", "1 vol. (75 p.)")]), ("225", " ", [("a", "Folio"), ("v", "100")]),
    ("330", " ", [("a", "Une &lt;b&gt;horde&lt;/b&gt;")]), ("410", "0", [("t", "Collection Folio"), ("v", "100")]),
    ("461", "0", [("t", "La horde du contrevent."), ("v", "1")]),
    ("700", " ", [("a", "Henninot"), ("b", "Éric"), ("4", "070")]),
    ("702", " ", [("a", "Traducteur"), ("b", "Un"), ("4", "070")]),
    ("856", "2", [("u", "1"), ("b", "Première de couverture")]))


def test_a_record_becomes_a_result(monkeypatch):
    result, = _search(monkeypatch, "isbn:9782413002017", COMIC)

    assert (result.title, result.authors) == ("Le cosmos est mon campement", ["Éric Henninot"])
    # The publisher's collection (Folio 100) is not the series.
    assert (result.series, result.series_index) == ("La horde du contrevent", 1)
    assert (result.publisher, result.publishedDate, result.page_count) == ("Delcourt", "2017-01-01", 75)
    assert result.languages == ["fra"]
    assert result.identifiers == {"bnf": "cb1", "isbn": "9782413002017"}
    assert result.description == "<p>Une &lt;b&gt;horde&lt;/b&gt;</p>"
    assert "ark:/12148/cb1" in result.cover


def test_a_volume_without_a_parent_record_is_in_the_series_it_is_named_after(monkeypatch):
    result, = _search(monkeypatch, "one piece", _record(
        "cb2", ("200", " ", [("a", "One Piece"), ("h", "112")])))

    assert (result.title, result.series, result.series_index) == ("One Piece, 112", "One Piece", 112)
    assert result.cover == "generic"


def test_the_book_itself_comes_before_books_about_it(monkeypatch):
    camus = ("700", " ", [("a", "Camus"), ("b", "Albert"), ("4", "070")])
    results = _search(
        monkeypatch, "L'étranger Camus",
        _record("cb3", ("200", " ", [("a", "Albert Camus et L'étranger, une étude")])),
        _record("cb4", ("200", " ", [("a", "L'absurde")]), camus),
        _record("cb5", ("200", " ", [("a", "L'étranger")]), camus))

    assert results[0].id == "cb5"
