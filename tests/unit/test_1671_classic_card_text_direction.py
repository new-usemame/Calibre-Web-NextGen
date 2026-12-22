# SPDX-License-Identifier: GPL-3.0-or-later
"""Classic book cards let each metadata field pick its own direction (#1671).

Every classic page that draws book cards is rendered with a right-to-left book,
and the HTML a browser receives is checked. A missing ``dir`` leaves the text in
the page's left-to-right direction, which moves its punctuation to the wrong end.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from flask import g, render_template
from jinja2 import ChainableUndefined, ChoiceLoader, DictLoader, FileSystemLoader

import cps
from cps.jinjia import jinjia

pytestmark = pytest.mark.unit

TITLE, AUTHOR, SERIES = "بوف کور!", "صادق هدایت", "ادبیات فارسی"


class Lenient(ChainableUndefined):
    """Stands in for the page chrome around the cards, which is not under test."""

    def __call__(self, *_args, **_kwargs):
        return self


def _book():
    series = SimpleNamespace(id=1, name=SERIES, sort=SERIES)
    return SimpleNamespace(
        id=1, title=TITLE, authors=[SimpleNamespace(id=1, gid=1, name=AUTHOR)], ordered_authors=[],
        series=[series], series_index=2.0, ratings=[], data=[], has_cover=0, path="x", uuid="u",
        average_rating=0, gid={"#text": "1"}, image_url="", last_modified=None, sort=TITLE,
    )


class _Row(SimpleNamespace):
    """A listing row: named attributes, plus the positional columns cards read."""

    def __getitem__(self, key):
        return {0: self.Books}.get(key) if isinstance(key, int) else getattr(self, key)


@pytest.fixture(scope="module")
def card_app(babel_request_app):
    app = babel_request_app
    app.secret_key = "test"
    app.jinja_loader = ChoiceLoader([
        DictLoader({
            "layout.html": "{% block body %}{% endblock %}",
            "image.html": "{% macro book_cover(book, alt=None) %}{% endmacro %}{% macro series(s) %}{% endmacro %}",
        }),
        FileSystemLoader(str(Path(cps.__file__).parent / "templates")),
    ])
    app.register_blueprint(jinjia)
    app.jinja_env.undefined = Lenient
    app.jinja_env.globals.update(url_for=lambda *_, **__: "/", csrf_token=lambda: "t")
    return app


def _render(app, template, **context):
    with app.test_request_context("/"):
        g.config_authors_max = 0
        g._login_user = context["current_user"]
        return BeautifulSoup(render_template(template, **context), "html.parser")


@pytest.mark.parametrize("template, cards, fields", [
    ("index.html", 2, (TITLE, AUTHOR, SERIES)),    # the listing and the random strip
    ("author.html", 2, (TITLE, AUTHOR, SERIES)),   # books here and other books by the author
    ("search.html", 1, (TITLE, AUTHOR, SERIES)),
    ("shelf.html", 1, (TITLE, AUTHOR, SERIES)),
    ("shelfdown.html", 1, (TITLE, AUTHOR, SERIES)),
    ("shelf_order.html", 1, (TITLE, SERIES)),
    ("grid.html", 1, (SERIES,)),
])
def test_card_metadata_resolves_its_own_direction(card_app, template, cards, fields):
    book = _book()
    row = _Row(Books=book, visible=True, count=1)
    page = _render(
        card_app, template, entries=[row], random=[row], other_books=[book], title="Page", page="root",
        author=SimpleNamespace(name="A", image_url="", about="", link=""),
        shelf=SimpleNamespace(id=1, name="S", is_public=0, user_id=1),
        current_user=SimpleNamespace(
            id=1, name="u", is_authenticated=True, is_anonymous=False, show_detail_random=lambda: True,
            get_view_property=lambda *_: "", filter_language=lambda: "all",
            **{f"role_{role}": (lambda: False) for role in (
                "admin", "edit", "edit_shelfs", "delete_books", "download", "viewer", "upload", "share_shelfs")}),
    )
    for field in fields:
        found = [p for p in page.select(".meta p") if field in p.get_text()]
        assert len(found) == cards, f"{template} drew {field} on {len(found)} cards"
        assert [p.get("dir") for p in found] == ["auto"] * cards, f"{template}: {field}"
