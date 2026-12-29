# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression coverage for #886: the admin settings form left the "all"
option of the default-book-language select untranslated.

Reported by @iroQuai on a Dutch session — every label on the admin settings
form was translated except that one option, which still read "Show All". The
account settings form, which offers the identical select, had it right. Two
copies of the same list, built independently, drifted.

The tests below pin the behaviour (the sentinel is translated, the dynamic
language names are not re-translated, the list survives an unreadable library)
and pin the structure that keeps the two forms from drifting apart again.
"""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[2]
API = ROOT / "cps" / "api"

# flask_babel is not initialised on the bare test app, so the module's gettext
# is patched — the same convention test_api_v1_account.py uses.
_DUTCH = {"Show All": "Alle talen"}


def _dutch(text):
    return _DUTCH.get(text, text)


def _library(*langs):
    """A stand-in for calibre_db whose speaking_language() returns languages
    whose .name is already localised (db.py sets it via get_language_name)."""
    rows = [SimpleNamespace(lang_code=code, name=name) for code, name in langs]
    return SimpleNamespace(speaking_language=lambda: rows)


class _Locale:
    """Stand-in for a babel Locale: str() is the tag, display_name is native."""

    def __init__(self, tag, display_name):
        self.tag = tag
        self.display_name = display_name

    def __str__(self):
        return self.tag


def _source(name):
    return (API / name).read_text(encoding="utf-8")


# ── behaviour ────────────────────────────────────────────────────────────────

@pytest.mark.unit
def test_all_languages_sentinel_is_translated():
    """The #886 symptom: on a Dutch session the sentinel must not read English."""
    from cps.api import options as mod
    with patch.object(mod, "_", _dutch), \
         patch.object(mod, "calibre_db", _library(("nld", "Nederlands"))):
        opts = mod.book_language_options()
    assert opts[0] == {"id": "all", "name": "Alle talen"}


@pytest.mark.unit
def test_dynamic_language_names_are_not_re_translated():
    """speaking_language() hands back names already localised for the request.

    Guards the tempting wrong fix — running gettext over the whole list, which
    would treat every language name as a msgid and mangle the ones that happen
    to collide with a catalog entry.
    """
    from cps.api import options as mod
    sentinel = {"Nederlands": "WRONG", "Show All": "Alle talen"}
    with patch.object(mod, "_", lambda s: sentinel.get(s, s)), \
         patch.object(mod, "calibre_db", _library(("nld", "Nederlands"))):
        opts = mod.book_language_options()
    assert opts[1] == {"id": "nld", "name": "Nederlands"}


@pytest.mark.unit
def test_every_library_language_is_offered_after_the_sentinel():
    from cps.api import options as mod
    with patch.object(mod, "_", _dutch), \
         patch.object(mod, "calibre_db",
                      _library(("nld", "Nederlands"), ("eng", "Engels"))):
        opts = mod.book_language_options()
    assert [o["id"] for o in opts] == ["all", "nld", "eng"]


@pytest.mark.unit
def test_language_options_fail_soft_when_the_library_is_unreadable():
    """A locked or missing Calibre DB must not 500 an otherwise-working form.

    The admin payload already degraded this way; the account payload did not.
    Sharing one builder gives both the resilient behaviour.
    """
    from cps.api import options as mod
    broken = SimpleNamespace(
        speaking_language=lambda: (_ for _ in ()).throw(RuntimeError("db locked")))
    with patch.object(mod, "_", _dutch), patch.object(mod, "calibre_db", broken):
        opts = mod.book_language_options()
    assert opts == [{"id": "all", "name": "Alle talen"}]


@pytest.mark.unit
def test_locale_options_expose_each_locale_under_its_own_name():
    from cps.api import options as mod
    nl = _Locale("nl", "Nederlands")
    with patch.object(mod, "get_available_locale", lambda: [nl]):
        assert mod.locale_options() == [{"id": "nl", "name": "Nederlands"}]


@pytest.mark.unit
def test_account_payload_serves_the_translated_options():
    """The other form that renders this select.

    The structural tests below prove _serialize_account() *calls* the shared
    builders; this proves the result actually reaches the payload. A refactor
    could satisfy the former while assigning something else to "languages".
    """
    from cps.api import account as mod
    from cps.api import options as opt_mod

    user = SimpleNamespace(
        id=1, name="alice", email="a@x.com", kindle_mail="", kindle_mail_subject="",
        kobo_only_shelves_sync=False, opds_only_shelves_sync=False,
        locale="nl", default_language="all", theme=0, password="HASH",
        ui_font_body="", ui_font_display="",
        role_admin=lambda: False, role_upload=lambda: False,
        role_edit=lambda: False, role_download=lambda: True,
        role_delete_books=lambda: False, role_edit_shelfs=lambda: False,
        role_viewer=lambda: True, role_passwd=lambda: True)

    with patch.object(opt_mod, "_", _dutch), \
         patch.object(opt_mod, "calibre_db", _library(("nld", "Nederlands"))), \
         patch.object(opt_mod, "get_available_locale", lambda: [_Locale("nl", "Nederlands")]), \
         patch.object(mod, "current_user", user), \
         patch.object(mod, "_app_passwords", lambda: []):
        payload = mod._serialize_account()

    assert payload["languages"][0] == {"id": "all", "name": "Alle talen"}
    assert payload["locales"] == [{"id": "nl", "name": "Nederlands"}]


# ── structure: the two forms cannot drift apart again ────────────────────────

@pytest.mark.unit
@pytest.mark.parametrize("module", ["admin.py", "account.py"])
def test_neither_form_builds_its_own_language_list(module):
    """The sentinel string lives in exactly one module.

    This is the drift guard. #886 happened because the same list existed twice
    and only one copy was marked for translation; a second copy reappearing is
    the regression, whether or not that copy remembers gettext.
    """
    assert "Show All" not in _source(module)


@pytest.mark.unit
def test_the_sentinel_is_marked_for_translation_in_the_shared_builder():
    """Mutation guard: a bare "Show All" literal in options.py is the bug."""
    tree = ast.parse(_source("options.py"))
    wrapped = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id in ("_", "N_") and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    assert "Show All" in wrapped
