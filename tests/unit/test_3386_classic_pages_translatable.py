# SPDX-License-Identifier: GPL-3.0-or-later
"""Text on these classic pages must go through gettext (#3386).

The KOReader sync page, the EPUB Fixer and Convert Library introductions and a
few labels on the duplicates page were written straight into the templates, so
they stayed English in every language. Each page is rendered here with every
translation blanked out: whatever is still readable never reached gettext.
"""

from __future__ import annotations

import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

pytestmark = pytest.mark.unit

TEMPLATES = Path(__file__).resolve().parents[2] / "cps" / "templates"

BOOK = {
    "id": 7,
    "title": "1984",
    "author_names": "42",
    "cover_url": "/cover/7",
    "timestamp": datetime(2026, 1, 2, 3, 4),
    "series": [{"name": "1"}],
    "series_index": 1,
    "data": [{"format": "123"}],
}
CONTEXT = {
    "title": "",
    "target_format": "1",
    "duplicate_groups": [
        {"group_hash": "0", "title": "1984", "author": "42", "count": 2, "books": [BOOK]}
    ],
}

# Names that are the same in every language.
UNTRANSLATED = {
    "kosync_plugin.html": {"new-usemame/cwngsync.koplugin"},
    "cwa_epub_fixer.html": set(),
    "cwa_convert_library.html": set(),
    "duplicates.html": set(),
}


class _VisibleText(HTMLParser):
    SKIPPED = ("script", "style")
    ATTRIBUTES = ("alt", "title", "placeholder")

    def __init__(self):
        super().__init__()
        self.skipping = 0
        self.found = []

    def handle_starttag(self, tag, attrs):
        self.skipping += tag in self.SKIPPED
        self.found += [value for name, value in attrs if name in self.ATTRIBUTES and value]

    def handle_endtag(self, tag):
        self.skipping -= tag in self.SKIPPED

    def handle_data(self, data):
        if not self.skipping:
            self.found.append(data)


def _render(name, gettext, ngettext, **context):
    env = Environment(
        autoescape=True,
        extensions=["jinja2.ext.i18n", "jinja2.ext.do"],
        loader=ChoiceLoader([
            DictLoader({"layout.html": "{% block header %}{% endblock %}{% block body %}{% endblock %}"}),
            FileSystemLoader(TEMPLATES),
        ]),
    )
    # The wiring Flask-Babel applies to the app's environment.
    env.install_gettext_callables(gettext, ngettext, newstyle=True)
    env.globals.update(
        url_for=lambda *args, **kwargs: "/x",
        csrf_token=lambda: "t",
        current_user=type("User", (), {"role_admin": lambda self: True})(),
        request=type("Request", (), {"url_root": "/"})(),
    )
    return env.get_template(name).render(**CONTEXT, **context)


@pytest.mark.parametrize("kosync_enabled", [True, False])
@pytest.mark.parametrize("name", sorted(UNTRANSLATED))
def test_no_text_bypasses_gettext(name, kosync_enabled):
    page = _VisibleText()
    page.feed(_render(name, lambda s: "", lambda s, p, n: "", kosync_enabled=kosync_enabled))

    readable = {text.strip() for text in page.found if re.search(r"[A-Za-z]{2}", text)}

    assert readable == UNTRANSLATED[name]


@pytest.mark.parametrize("count, expected", [(1, "1 duplicate found"), (2, "2 duplicates found")])
def test_duplicate_count_uses_the_plural_of_the_language(count, expected):
    source = TEMPLATES.joinpath("duplicates.html").read_text(encoding="utf-8")
    line = next(l for l in source.splitlines() if 'class="duplicate-count"' in l)
    env = Environment(autoescape=True, extensions=["jinja2.ext.i18n"])
    env.install_gettext_callables(lambda s: s, lambda s, p, n: s if n == 1 else p, newstyle=True)

    assert expected in env.from_string(line).render(group={"count": count})


def test_the_navigation_icon_is_still_drawn_inside_its_sentence():
    html = _render("kosync_plugin.html", lambda s: s, lambda s, p, n: p, kosync_enabled=True)

    assert re.search(r"Navigation menu icon \(<svg .*?</svg>\)</strong> at the top", html, re.DOTALL)
