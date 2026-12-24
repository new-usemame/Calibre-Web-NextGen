# SPDX-License-Identifier: GPL-3.0-or-later
"""Advanced search must exclude books by language, not by series."""

import warnings
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, true
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import sessionmaker

from cps import db, search, ub


pytestmark = pytest.mark.unit


@pytest.fixture
def lang_db(babel_request_app, monkeypatch):
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS calibre")
    db.Base.metadata.create_all(engine)
    ub.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    en = db.Languages("eng")
    fr = db.Languages("fra")
    s1 = db.Series("Series One", "Series One")
    s2 = db.Series("Series Two", "Series Two")
    session.add_all([en, fr, s1, s2])
    session.flush()
    assert s2.id == fr.id

    session.execute(db.Books.__table__.insert(), [
        {"id": 1, "title": "english-no-series", "sort": "english-no-series", "path": "", "author_sort": ""},
        {"id": 2, "title": "french-no-series", "sort": "french-no-series", "path": "", "author_sort": ""},
        {"id": 3, "title": "english-in-series-2", "sort": "english-in-series-2", "path": "", "author_sort": ""},
        {"id": 4, "title": "bilingual-en-fr", "sort": "bilingual-en-fr", "path": "", "author_sort": ""},
        {"id": 5, "title": "no-language-in-series-1", "sort": "no-language-in-series-1", "path": "", "author_sort": ""},
    ])
    session.execute(db.books_languages_link.insert(), [
        {"book": 1, "lang_code": en.id},
        {"book": 2, "lang_code": fr.id},
        {"book": 3, "lang_code": en.id},
        {"book": 4, "lang_code": en.id},
        {"book": 4, "lang_code": fr.id},
    ])
    session.execute(db.books_series_link.insert(), [
        {"book": 3, "series": s2.id},
        {"book": 5, "series": s1.id},
    ])
    session.commit()

    user = SimpleNamespace(
        id=1,
        name="reader",
        is_authenticated=True,
        is_anonymous=False,
        filter_language=lambda: "all",
        check_visibility=lambda *_: True,
    )
    monkeypatch.setattr(search, "current_user", user)
    monkeypatch.setattr(search.calibre_db, "session", session)
    monkeypatch.setattr(search.calibre_db, "ensure_session", lambda: None)
    monkeypatch.setattr(search.calibre_db, "get_cc_columns", lambda *_, **__: [])
    monkeypatch.setattr(search.calibre_db, "common_filters", lambda *_, **__: true())
    monkeypatch.setattr(
        search.calibre_db,
        "generate_linked_query",
        lambda _rc, model: session.query(model, db.false().label("is_archived")),
    )
    monkeypatch.setattr(
        search.calibre_db,
        "speaking_language",
        lambda langs=None: [SimpleNamespace(id=l.id, name=l.lang_code) for l in (langs or [])],
    )
    monkeypatch.setattr(search.config, "config_read_column", 0, raising=False)
    monkeypatch.setattr(search, "_", lambda text, **kw: text % kw if kw else text)

    monkeypatch.setattr(babel_request_app, "secret_key", "test")
    try:
        yield SimpleNamespace(session=session, en=en, fr=fr, user=user, app=babel_request_app)
    finally:
        session.close()
        engine.dispose()


def _empty_term(**overrides):
    term = {
        "title": "",
        "authors": "",
        "publisher": "",
        "comments": "",
        "publishstart": "",
        "publishend": "",
        "ratinghigh": "",
        "ratinglow": "",
        "read_status": "Any",
        "include_tag": [],
        "exclude_tag": [],
        "include_serie": [],
        "exclude_serie": [],
        "include_shelf": [],
        "exclude_shelf": [],
        "include_language": [],
        "exclude_language": [],
        "include_extension": [],
        "exclude_extension": [],
    }
    term.update(overrides)
    return term


def test_exclude_language_filters_language_not_series_without_sa_warning(lang_db):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", SAWarning)
        q = search.adv_search_language(lang_db.session.query(db.Books), [], [str(lang_db.fr.id)])
        titles = sorted(book.title for book in q.all())

    assert titles == ["english-in-series-2", "english-no-series", "no-language-in-series-1"]
    assert [w for w in caught if issubclass(w.category, SAWarning)] == []


def test_include_and_exclude_language_together(lang_db):
    q = search.adv_search_language(
        lang_db.session.query(db.Books), [str(lang_db.en.id)], [str(lang_db.fr.id)]
    )
    assert sorted(book.title for book in q.all()) == ["english-in-series-2", "english-no-series"]


def test_include_language_only_keeps_matching_and_bilingual_books(lang_db):
    q = search.adv_search_language(lang_db.session.query(db.Books), [str(lang_db.en.id)], [])
    assert sorted(book.title for book in q.all()) == [
        "bilingual-en-fr",
        "english-in-series-2",
        "english-no-series",
    ]


def test_build_adv_search_query_excludes_language_and_keeps_series(lang_db):
    with lang_db.app.test_request_context():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", SAWarning)
            q, _term = search.build_adv_search_query(
                _empty_term(exclude_language=[str(lang_db.fr.id)])
            )
            rows = q.all()
            count = q.count()

    assert sorted(row.Books.title for row in rows) == [
        "english-in-series-2",
        "english-no-series",
        "no-language-in-series-1",
    ]
    assert count == 3
    assert [w for w in caught if issubclass(w.category, SAWarning)] == []


def test_render_adv_search_results_excludes_language(lang_db, monkeypatch):
    monkeypatch.setattr(search, "render_title_template", lambda _tpl, **ctx: ctx)
    monkeypatch.setattr(search.calibre_db, "order_authors", lambda rows, **_kw: rows)
    monkeypatch.setattr(ub, "current_user", lang_db.user)
    monkeypatch.setattr(ub, "searched_ids", {})

    with lang_db.app.test_request_context():
        rendered = search.render_adv_search_results(
            _empty_term(exclude_language=[str(lang_db.fr.id)]),
            offset=0,
            limit=10,
            order=([db.Books.title.asc()], "abc"),
        )

    assert [row.Books.title for row in rendered["entries"]] == [
        "english-in-series-2",
        "english-no-series",
        "no-language-in-series-1",
    ]
    assert rendered["result_count"] == 3


def test_user_language_restriction_overrides_include_and_exclude(lang_db):
    lang_db.user.filter_language = lambda: "eng"
    q = search.adv_search_language(
        lang_db.session.query(db.Books), [str(lang_db.fr.id)], [str(lang_db.en.id)]
    )
    assert sorted(book.title for book in q.all()) == [
        "bilingual-en-fr",
        "english-in-series-2",
        "english-no-series",
    ]
