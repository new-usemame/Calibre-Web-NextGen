# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Named per-user boolean preferences stored in User.view_settings.

A null value in /me means "not adopted yet"; true/false is authoritative
server state for all catalog-wide account preferences.
"""
import inspect
import json
import pathlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import flask
import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_FRONTEND = _ROOT / "frontend" / "src"
_UNSET_PREFERENCES = {
    "show_library_rating": None,
    "show_personal_rating_and_review": None,
    "share_book_ratings": None,
    "discover_hidden": None,
    "show_hidden_books": None,
    "card_actions_hidden": None,
    "reading_tags_hidden": None,
    "series_on_cards_hidden": None,
    "own_rating_in_lists_hidden": None,
    "covers_same_size": None,
    "show_original_filename": None,
    "shelf_badges_hidden": None,
    "shelf_drag_handles_hidden": None,
    "support_ask_closed": None,
}


def _serializable_user(view_settings):
    from cps import constants, ub

    user = ub.User()
    user.id = 7
    user.name = "reader"
    user.locale = "en"
    user.theme = 1
    user.ui_font_body = ""
    user.ui_font_display = ""
    user.role = constants.ROLE_USER
    user.sidebar_view = constants.ADMIN_USER_SIDEBAR
    user.view_settings = view_settings
    user.kobo_only_shelves_sync = 0
    return user


def test_me_serializes_named_preference_and_unset_state():
    from cps.api.serializers import serialize_user

    assert serialize_user(_serializable_user({}))["preferences"] == \
        _UNSET_PREFERENCES
    assert serialize_user(_serializable_user({
        "preferences": {
            "show_personal_rating_and_review": False,
            "discover_hidden": True,
            "show_hidden_books": False,
            "card_actions_hidden": True,
            "reading_tags_hidden": False,
        },
    }))["preferences"] == {
        "show_library_rating": None,
        "show_personal_rating_and_review": False,
        "share_book_ratings": None,
        "discover_hidden": True,
        "show_hidden_books": False,
        "card_actions_hidden": True,
        "reading_tags_hidden": False,
        "series_on_cards_hidden": None,
        "own_rating_in_lists_hidden": None,
        "covers_same_size": None,
        "show_original_filename": None,
        "shelf_badges_hidden": None,
        "shelf_drag_handles_hidden": None,
        "support_ask_closed": None,
    }


@pytest.mark.parametrize("personal, library", [(None, None), (False, True), (True, False), (False, False)])
def test_classic_book_page_keeps_personal_sections_separate_from_library_rating(personal, library):
    from tests.fixtures.detail_template import reader, render_detail

    preferences = {"show_personal_rating_and_review": personal, "show_library_rating": library}
    user = reader(get_view_property=lambda section, name: preferences.get(name) if section == "preferences" else None)
    html = render_detail(user=user, entry_overrides={"ratings": [SimpleNamespace(rating=8)]})
    assert ('id="personal-rating"' in html) == (personal is not False)
    assert ('id="private-book-review"' in html) == (personal is not False)
    assert ('id="detail-library-rating"' in html) == (library is not False)


@pytest.mark.parametrize("chosen, shown", [(None, False), (False, False), (True, True)])
def test_hiding_ratings_for_everyone_leaves_readers_their_own_choice(chosen, shown, monkeypatch):
    """#3219: off for a household, on for the one reader who rates books."""
    import cps
    from cps.api.serializers import serialize_user
    from tests.fixtures.detail_template import reader, render_detail

    monkeypatch.setattr(cps.config, "config_hide_own_ratings", True, raising=False)
    stored = {} if chosen is None else {"preferences": {"show_personal_rating_and_review": chosen}}
    assert serialize_user(_serializable_user(stored))["preferences"]["show_personal_rating_and_review"] is shown
    user = reader(get_view_property=lambda section, name: stored.get(section, {}).get(name))
    page = SimpleNamespace(current_theme=0, shelves_access=[], user_hide_enabled=False, hide_own_ratings=True)
    assert ('id="personal-rating"' in render_detail(user=user, g=page)) is shown


def test_shelf_badge_preference_is_the_classic_grid_toggle():
    """#1254: the new UI's shelf-tag switch and the classic grid's "Hide shelf
    badges on covers" are one setting, so a user who hid them in one UI does
    not get them back by switching to the other."""
    from cps.api.serializers import serialize_user

    classic_hid_them = _serializable_user({"cover": {"hide_shelf_badges": True}})
    assert serialize_user(classic_hid_them)["preferences"]["shelf_badges_hidden"] is True

    user = _FakeUser()
    response, _session = _call({"preferences": {"shelf_badges_hidden": True}}, user)
    assert _status(response) == 200
    assert user.view_settings == {"cover": {"hide_shelf_badges": True}}


def test_shelf_drag_handle_preference_saves_and_reads_back():
    """#2475: hiding the grip on book cards follows the account, so the
    View settings switch survives a reload and another browser."""
    from cps.api.serializers import serialize_user

    user = _FakeUser()
    response, _session = _call({"preferences": {"shelf_drag_handles_hidden": True}}, user)
    assert _status(response) == 200
    assert serialize_user(_serializable_user(user.view_settings))["preferences"][
        "shelf_drag_handles_hidden"] is True


def test_me_ignores_malformed_stored_preference():
    from cps.api.serializers import serialize_user

    payload = serialize_user(_serializable_user({
        "preferences": {"discover_hidden": "yes"},
    }))
    assert payload["preferences"] == _UNSET_PREFERENCES


@pytest.mark.parametrize("user", [
    object(),
    SimpleNamespace(get_view_property=MagicMock(
        side_effect=RuntimeError("legacy JSON is unreadable"))),
])
def test_serializer_degrades_when_preference_store_is_missing_or_raises(user):
    from cps.user_preferences import serialize_named_preferences

    assert serialize_named_preferences(user) == _UNSET_PREFERENCES


class _FakeUser:
    def __init__(self, *, anonymous=False, view_settings=None):
        self.is_authenticated = not anonymous
        self.is_anonymous = anonymous
        self.view_settings = view_settings if view_settings is not None else {}

    def get_view_property(self, page, prop):
        section = self.view_settings.get(page)
        return section.get(prop) if isinstance(section, dict) else None

    def set_view_property(self, page, prop, value, commit=True):
        assert commit is False, "the endpoint must own the transaction"
        self.view_settings.setdefault(page, {})[prop] = value


def _ctx(body):
    app = flask.Flask(__name__)
    app.config["WTF_CSRF_ENABLED"] = False
    return app.test_request_context(
        "/api/v1/account/preferences", method="POST", json=body,
        content_type="application/json",
    )


def _call(body, user, session=None):
    from cps.api import account

    session = session or MagicMock()
    with _ctx(body), \
         patch.object(account, "current_user", user), \
         patch.object(account.ub, "session", session):
        response = inspect.unwrap(account.update_named_preferences)()
    return response, session


def _status(response):
    return response[1] if isinstance(response, tuple) else response.status_code


def _json(response):
    response = response[0] if isinstance(response, tuple) else response
    return json.loads(response.get_data(as_text=True))


@pytest.mark.parametrize("name", _UNSET_PREFERENCES)
def test_endpoint_persists_each_known_boolean_and_returns_state(name):
    user = _FakeUser()
    response, session = _call({"preferences": {name: True}}, user)

    from cps.user_preferences import NAMED_BOOLEAN_PREFERENCE_PATHS

    section, prop = NAMED_BOOLEAN_PREFERENCE_PATHS[name]
    assert _status(response) == 200
    assert user.view_settings == {section: {prop: True}}
    expected = {**_UNSET_PREFERENCES, name: True}
    assert _json(response) == {"preferences": expected}
    session.commit.assert_called_once_with()
    session.rollback.assert_not_called()


def test_endpoint_updates_multiple_preferences_in_one_transaction():
    user = _FakeUser()
    updates = {
        "discover_hidden": True,
        "show_hidden_books": True,
        "card_actions_hidden": False,
        "reading_tags_hidden": True,
    }
    response, session = _call({"preferences": updates}, user)

    assert _status(response) == 200
    assert user.view_settings == {"preferences": updates}
    assert _json(response) == {"preferences": {**_UNSET_PREFERENCES, **updates}}
    session.commit.assert_called_once_with()


@pytest.mark.parametrize("body", [
    {},
    {"preferences": {}},
    {"preferences": []},
    {"preferences": {"unknown": True}},
    {"preferences": {"discover_hidden": 1}},
    {"preferences": {"discover_hidden": "true"}},
])
def test_endpoint_rejects_invalid_updates_without_mutating(body):
    user = _FakeUser()
    response, session = _call(body, user)

    assert _status(response) == 400
    assert user.view_settings == {}
    session.commit.assert_not_called()


def test_endpoint_rolls_back_commit_failure():
    user = _FakeUser()
    session = MagicMock()
    session.commit.side_effect = RuntimeError("database locked")

    response, session = _call(
        {"preferences": {"discover_hidden": False}}, user, session)

    assert _status(response) == 500
    session.rollback.assert_called_once_with()


def test_endpoint_rolls_back_staging_failure_without_committing():
    user = _FakeUser()
    user.set_view_property = MagicMock(side_effect=RuntimeError("bad store"))

    response, session = _call(
        {"preferences": {"discover_hidden": False}}, user)

    assert _status(response) == 400
    session.rollback.assert_called_once_with()
    session.commit.assert_not_called()


def test_named_preference_setter_requires_a_real_store():
    from cps.user_preferences import set_named_preferences

    with pytest.raises(AttributeError, match="store is unavailable"):
        set_named_preferences(object(), {"discover_hidden": True})


def test_endpoint_rejects_guest_without_writing():
    user = _FakeUser(anonymous=True)
    response, session = _call(
        {"preferences": {"discover_hidden": True}}, user)

    assert _status(response) == 401
    session.commit.assert_not_called()


def test_user_store_can_stage_into_null_json_without_early_commit():
    from cps import ub

    user = ub.User()
    user.view_settings = None
    staged_session = MagicMock()
    with patch.object(ub, "session", staged_session):
        user.set_view_property(
            "preferences", "discover_hidden", True, commit=False)

    assert user.view_settings == {"preferences": {"discover_hidden": True}}
    staged_session.commit.assert_not_called()


def test_anonymous_store_accepts_the_uniform_non_committing_signature():
    from cps import ub

    app = flask.Flask(__name__)
    app.secret_key = "test"
    guest = object.__new__(ub.Anonymous)
    with app.test_request_context("/"):
        guest.set_view_property(
            "preferences", "discover_hidden", True, commit=False)
        assert flask.session["view"] == {
            "preferences": {"discover_hidden": True},
        }


def test_frontend_uses_generic_named_preference_hook_for_catalog_preferences():
    hook = _FRONTEND / "lib" / "useNamedPreference.ts"
    card_hook = _FRONTEND / "lib" / "useCardActionsHidden.ts"
    assert hook.is_file()
    hook_src = hook.read_text(encoding="utf-8")
    state_src = (_FRONTEND / "lib" / "namedPreferenceState.ts").read_text(
        encoding="utf-8")
    card_hook_src = card_hook.read_text(encoding="utf-8")
    catalog_src = (_FRONTEND / "pages" / "Catalog.tsx").read_text(encoding="utf-8")
    queries_src = (_FRONTEND / "lib" / "queries.ts").read_text(encoding="utf-8")

    assert "useNamedPreference" in catalog_src
    for token in (
        "discover_hidden", "cwng_discover_hidden_v1",
        "show_hidden_books", "cwng_show_hidden_books_v1",
    ):
        assert token in catalog_src
    assert "useNamedPreference" in card_hook_src
    assert "card_actions_hidden" in card_hook_src
    assert "CARD_ACTIONS_HIDDEN_KEY" in card_hook_src
    assert "/account/preferences" in queries_src
    assert "role?.anonymous" in state_src
    assert "localStorage" in hook_src


def test_preference_owner_mismatch_rejects_before_consent_or_commit():
    user = _FakeUser()
    user.id = 2
    for owner, expected_status in [(1, 409), (True, 400)]:
        response, session = _call({"expected_user_id": owner,
            "preferences": {"share_book_ratings": True}}, user)
        assert _status(response) == expected_status
        assert user.view_settings == {}
        session.commit.assert_not_called()
    response, session = _call({"expected_user_id": 2,
        "preferences": {"share_book_ratings": True}}, user)
    assert _status(response) == 200
    assert user.view_settings["preferences"]["share_book_ratings"] is True
    session.commit.assert_called_once_with()
