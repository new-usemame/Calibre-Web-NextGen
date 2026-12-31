# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for /api/v1 account — auth gating, password-change verification,
and profile validation. DB writes are mocked; the focus is the endpoint logic.
"""
import inspect
import json
import flask
import pytest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock


def _ctx(path, method="POST", body=None):
    app = flask.Flask(__name__)
    app.config["WTF_CSRF_ENABLED"] = False
    kwargs = {"method": method}
    if body is not None:
        kwargs["json"] = body
        kwargs["content_type"] = "application/json"
    return app.test_request_context(path, **kwargs)


def _user(**kw):
    defaults = dict(
        is_authenticated=True, is_anonymous=False, id=1,
        name="alice", email="m@example.com", kindle_mail="",
        locale="en", default_language="all", password="HASH",
        kindle_mail_subject="", kobo_only_shelves_sync=0, opds_only_shelves_sync=0,
        ui_font_body="", ui_font_display="", date_region="", theme=1,  # #736: real User always has a theme code
        role_admin=lambda: False, role_passwd=lambda: True,
        role_upload=lambda: False, role_edit=lambda: False,
        role_download=lambda: True, role_delete_books=lambda: False,
        role_edit_shelfs=lambda: True, role_share_shelfs=lambda: True,
        role_viewer=lambda: True,
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


# ── auth gating ──────────────────────────────────────────────────────────────

@pytest.mark.unit
def test_account_anonymous_401():
    from cps.api import account as mod
    with _ctx("/api/v1/account", method="GET"):
        with patch.object(mod, "current_user",
                          SimpleNamespace(is_authenticated=False, is_anonymous=True)):
            resp = inspect.unwrap(mod.get_account)()
    assert resp[1] == 401


# ── password change ──────────────────────────────────────────────────────────

@pytest.mark.unit
def test_password_change_wrong_current_400():
    from cps.api import account as mod
    with _ctx("/api/v1/account/password", body={"current_password": "nope", "new_password": "Newpass123"}):
        with patch.object(mod, "current_user", _user()), \
             patch.object(mod, "check_password_hash", return_value=False):
            resp = inspect.unwrap(mod.change_password)()
    assert resp[1] == 400
    assert json.loads(resp[0].get_data())["error"]["code"] == "invalid_credentials"


@pytest.mark.unit
def test_password_change_policy_fail_400():
    from cps.api import account as mod
    with _ctx("/api/v1/account/password", body={"current_password": "ok", "new_password": "weak"}):
        with patch.object(mod, "current_user", _user()), \
             patch.object(mod, "check_password_hash", return_value=True), \
             patch.object(mod, "valid_password", side_effect=Exception("Password too weak")):
            resp = inspect.unwrap(mod.change_password)()
    assert resp[1] == 400
    assert "weak" in json.loads(resp[0].get_data())["error"]["message"].lower()


@pytest.mark.unit
def test_password_change_forbidden_when_no_passwd_role():
    from cps.api import account as mod
    user = _user(role_passwd=lambda: False, role_admin=lambda: False)
    with _ctx("/api/v1/account/password", body={"current_password": "ok", "new_password": "Newpass123"}):
        with patch.object(mod, "current_user", user):
            resp = inspect.unwrap(mod.change_password)()
    assert resp[1] == 403


@pytest.mark.unit
def test_password_change_success_204():
    from cps.api import account as mod
    user = _user()
    mock_session = MagicMock()
    with _ctx("/api/v1/account/password", body={"current_password": "ok", "new_password": "Newpass123"}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "check_password_hash", return_value=True), \
             patch.object(mod, "valid_password", return_value="Newpass123"), \
             patch.object(mod, "generate_password_hash", return_value="NEWHASH"), \
             patch.object(mod, "sign_ins"), \
             patch.object(mod, "ub", SimpleNamespace(session=mock_session)):
            resp = inspect.unwrap(mod.change_password)()
    assert resp[1] == 204
    assert user.password == "NEWHASH"
    assert mock_session.commit.called


# ── profile update ───────────────────────────────────────────────────────────

@pytest.mark.unit
def test_profile_update_invalid_email_400():
    from cps.api import account as mod
    user = _user()
    with _ctx("/api/v1/account/profile", body={"email": "bogus"}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "valid_email", side_effect=Exception("Invalid Email address format")), \
             patch.object(mod, "ub", SimpleNamespace(session=MagicMock())):
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400


@pytest.mark.unit
def test_profile_update_locale_and_language():
    from cps.api import account as mod
    from cps.api import options as opts
    user = _user()
    mock_session = MagicMock()
    mock_session.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
    with _ctx("/api/v1/account/profile", body={"locale": "de", "default_language": "eng"}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=mock_session, UserAppPassword=MagicMock())), \
             patch.object(opts, "calibre_db", SimpleNamespace(speaking_language=lambda: [])), \
             patch.object(opts, "get_available_locale", return_value=[]), \
             patch.object(opts, "_", lambda s: s):  # flask_babel not initialized on the bare test app
            resp = inspect.unwrap(mod.update_profile)()
    # returns the serialized account (a Response, 200)
    assert user.locale == "de"
    assert user.default_language == "eng"
    assert mock_session.commit.called


# ── app passwords ─────────────────────────────────────────────────────────────

@pytest.mark.unit
def test_create_app_password_anonymous_401():
    from cps.api import account as mod
    with _ctx("/api/v1/account/app-passwords", body={"label": "x"}):
        with patch.object(mod, "current_user", _user(is_anonymous=True)):
            resp = inspect.unwrap(mod.create_app_password)()
    assert resp[1] == 401


@pytest.mark.unit
def test_create_app_password_empty_label_400():
    from cps.api import account as mod
    with _ctx("/api/v1/account/app-passwords", body={"label": "   "}):
        with patch.object(mod, "current_user", _user()):
            resp = inspect.unwrap(mod.create_app_password)()
    assert resp[1] == 400


@pytest.mark.unit
def test_create_app_password_returns_a_working_token_once(monkeypatch, tmp_path):
    """The token signs in where app passwords are accepted; app.db keeps only its hash."""
    from cps import ub
    from tests.unit.koreader_library_world import LibraryWorld
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    try:
        world.add_user("alice")
        created = world.browser("alice").post("/api/v1/account/app-passwords",
                                              json={"label": "KOReader"})
        assert created.status_code == 201
        body = created.get_json()
        assert body["label"] == "KOReader"
        assert world.client.get("/kosync/users/auth",
                                headers=world.basic("alice", body["token"])).status_code == 200
        row = world.session.query(ub.UserAppPassword).one()
        assert body["token"] not in (row.password_hash, row.label)
    finally:
        world.close()


@pytest.mark.unit
def test_revoke_app_password_not_found_404():
    from cps.api import account as mod
    mock_ub = MagicMock()
    mock_ub.session.query.return_value.filter.return_value.first.return_value = None
    with _ctx("/api/v1/account/app-passwords/5/delete"):
        with patch.object(mod, "current_user", _user(id=1)), patch.object(mod, "ub", mock_ub):
            resp = inspect.unwrap(mod.revoke_app_password)(5)
    assert resp[1] == 404


@pytest.mark.unit
def test_revoke_app_password_sets_revoked():
    from cps.api import account as mod
    row = SimpleNamespace(revoked=False)
    mock_ub = MagicMock()
    mock_ub.session.query.return_value.filter.return_value.first.return_value = row
    with _ctx("/api/v1/account/app-passwords/5/delete"):
        with patch.object(mod, "current_user", _user(id=1)), patch.object(mod, "ub", mock_ub):
            resp = inspect.unwrap(mod.revoke_app_password)(5)
    assert resp[1] == 204
    assert row.revoked is True


@pytest.mark.unit
def test_profile_update_accepts_new_fields():
    """Source-pin: update_profile handles the extended sync/subject/font fields."""
    src = inspect.getsource(__import__("cps.api.account", fromlist=["update_profile"]).update_profile)
    for field in ("kindle_mail_subject", "mail_body_text", "kobo_only_shelves_sync", "opds_only_shelves_sync",
                  "ui_font_body", "ui_font_display"):
        assert field in src


@pytest.mark.unit
@pytest.mark.parametrize("bad", [0, False, [], {}])
def test_email_body_rejects_wrong_type_for_admin(bad):
    from cps.api import account as mod
    user = _user(role_admin=lambda: True)
    fake_config = SimpleNamespace(mail_body_text="before", save=MagicMock())
    with _ctx("/api/v1/account/profile", body={"mail_body_text": bad}):
        with patch.object(mod, "current_user", user), patch.object(mod, "config", fake_config):
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400
    assert fake_config.mail_body_text == "before"


@pytest.mark.unit
def test_email_body_is_admin_only_and_none_clears():
    from cps.api import account as mod
    fake_config = SimpleNamespace(mail_body_text="before", save=MagicMock())
    with _ctx("/api/v1/account/profile", body={"mail_body_text": "changed"}):
        with patch.object(mod, "current_user", _user()), patch.object(mod, "config", fake_config):
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 403
    assert fake_config.mail_body_text == "before"

    admin = _user(role_admin=lambda: True)
    mock_session = MagicMock()
    with _ctx("/api/v1/account/profile", body={"mail_body_text": None}):
        with patch.object(mod, "current_user", admin), patch.object(mod, "config", fake_config), \
             patch.object(mod.ub, "session", mock_session), \
             patch.object(mod, "_serialize_account", return_value={}):
            inspect.unwrap(mod.update_profile)()
    assert fake_config.mail_body_text == ""
    fake_config.save.assert_called_once()


# ── #701 UI font presets ─────────────────────────────────────────────────────

def _profile_ctx(user, body):
    """Shared harness for update_profile happy/validation paths."""
    from cps.api import account as mod
    # The locale/language selects moved to cps.api.options (#886) so the admin
    # and account forms share one builder — stub them where they now live.
    from cps.api import options as opts
    mock_session = MagicMock()
    return mod, _ctx("/api/v1/account/profile", body=body), patch.object(mod, "current_user", user), \
        patch.object(mod, "ub", SimpleNamespace(session=mock_session, UserAppPassword=MagicMock())), \
        patch.object(opts, "calibre_db", SimpleNamespace(speaking_language=lambda: [])), \
        patch.object(opts, "get_available_locale", return_value=[]), \
        patch.object(opts, "_", lambda s: s)


@pytest.mark.unit
def test_profile_update_valid_font_keys_persist():
    user = _user()
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_body": "serif", "ui_font_display": "mono"})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert user.ui_font_body == "serif"
    assert user.ui_font_display == "mono"


@pytest.mark.unit
@pytest.mark.parametrize("sent, stored", [("AU", "AU"), ("", ""), (None, "")])
def test_profile_update_stores_date_region(sent, stored):
    user = _user(date_region="NZ")
    mod, ctx, *patches = _profile_ctx(user, {"date_region": sent})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            inspect.unwrap(mod.update_profile)()
    assert user.date_region == stored


@pytest.mark.unit
def test_profile_update_rejects_unknown_date_region_400():
    user = _user()
    mod, ctx, *patches = _profile_ctx(user, {"date_region": "XX"})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400
    assert user.date_region == ""


@pytest.mark.unit
def test_profile_update_rejects_unknown_body_font_400():
    """An arbitrary value (not a known preset key) must 400, not be stored —
    this is the guard that keeps an arbitrary string out of the CSS var."""
    user = _user()
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_body": "Arial; } body { display:none }"})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400
    assert user.ui_font_body == ""  # unchanged


@pytest.mark.unit
def test_profile_update_accepts_serif_as_display_641():
    """#641: once the display default flipped from bookish serif to System sans,
    'serif' must be a selectable DISPLAY preset so the old face stays reachable —
    the display field must now ACCEPT it (it used to reject it)."""
    user = _user()
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_display": "serif"})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert user.ui_font_display == "serif"


@pytest.mark.unit
def test_profile_update_rejects_unknown_display_font_400():
    """A value that isn't a known DISPLAY preset key must 400, not be stored —
    the guard that keeps an arbitrary string out of the --font-display CSS var."""
    user = _user()
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_display": "Comic Sans; }"})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400
    assert user.ui_font_display == ""


@pytest.mark.unit
def test_profile_update_empty_font_clears_to_default():
    """Empty string is valid (means 'theme default') and must persist."""
    user = _user(ui_font_body="serif")
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_body": ""})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert user.ui_font_body == ""


@pytest.mark.unit
@pytest.mark.parametrize("bad", [0, False, [], {}, 1])
def test_profile_update_rejects_non_string_font_400(bad):
    """A falsy/typed non-string (0, false, [], {}) must 400 — not be coerced
    to '' and silently reset the font to default (Greptile P2 on #713)."""
    user = _user(ui_font_body="serif")
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_body": bad})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert resp[1] == 400
    assert user.ui_font_body == "serif"  # unchanged, not reset to default


@pytest.mark.unit
def test_profile_update_null_font_means_default():
    """Explicit null is the intended 'reset to theme default' → persists as ''."""
    user = _user(ui_font_body="serif")
    mod, ctx, *patches = _profile_ctx(user, {"ui_font_body": None})
    with ctx:
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            resp = inspect.unwrap(mod.update_profile)()
    assert user.ui_font_body == ""


@pytest.mark.unit
def test_font_allowlists_match_frontend_ssot_keys():
    """The backend key allowlist must stay in lock-step with the SPA preset
    keys (frontend/src/lib/fonts.ts). If someone edits one, this catches the
    drift that would otherwise 400-reject a valid dropdown choice."""
    import re
    from pathlib import Path
    from cps.api.account import ALLOWED_UI_FONT_BODY, ALLOWED_UI_FONT_DISPLAY

    fonts_ts = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "fonts.ts").read_text()

    def _keys(const_name):
        block = fonts_ts.split(const_name, 1)[1].split("];", 1)[0]
        return set(re.findall(r"key:\s*'([^']*)'", block))

    assert _keys("UI_BODY_FONTS") == set(ALLOWED_UI_FONT_BODY)
    assert _keys("UI_DISPLAY_FONTS") == set(ALLOWED_UI_FONT_DISPLAY)


@pytest.mark.unit
def test_theme_default_fonts_are_system_sans_641():
    """#641: users who never touch the font picker get the readable System sans
    for BOTH display and body. The empty-preference path clears the CSS override
    and falls back to these tokens.css defaults, so pin them to a system stack —
    a revert to the old serif/Optima defaults must fail here."""
    import re
    from pathlib import Path

    tokens = (Path(__file__).resolve().parents[2]
              / "frontend" / "src" / "styles" / "tokens.css").read_text()

    def _default(var):
        m = re.search(rf"--{var}:\s*([^;]+);", tokens)
        assert m, f"--{var} not found in tokens.css"
        return m.group(1).strip().lower()

    for var in ("font-display", "font-body"):
        val = _default(var)
        assert val.startswith("system-ui"), f"--{var} default is not System sans: {val}"
        assert "serif" not in val.replace("sans-serif", ""), \
            f"--{var} default still carries a serif face: {val}"


# ── #866: enabling "Sync only selected shelves to Kobo" must archive ─────────
#
# @auspex marked one shelf for Kobo sync and their device kept pulling all
# 11,000 books. Half of that is discoverability (the shelf mark is inert until
# the account setting is on — the new UI now says so on the shelf page). The
# other half is this: the classic /me form runs
# ``kobo_sync_status.update_on_sync_shelfs`` on the 0 -> 1 transition, which
# archives everything already synced that is NOT on a Kobo-sync shelf so the
# device drops it on the next sync. The SPA's profile endpoint set the flag and
# skipped that step, so a user who followed the advice in the new UI still got
# their whole library on the device forever.

@pytest.mark.unit
def test_enabling_kobo_only_shelves_sync_archives_previously_synced_866():
    """0 -> 1 must trigger the archive sweep, and only after the flag commits."""
    from cps.api import account as mod
    from cps import kobo_sync_status as kss
    user = _user(kobo_only_shelves_sync=0)
    mock_session = MagicMock()
    calls = []
    with _ctx("/api/v1/account/profile", body={"kobo_only_shelves_sync": True}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=mock_session)), \
             patch.object(mod, "_serialize_account", return_value={}), \
             patch.object(kss, "update_on_sync_shelfs",
                          side_effect=lambda uid: calls.append(uid)):
            mock_session.commit.side_effect = lambda: calls.append("commit")
            mod.update_profile.__wrapped__() if hasattr(mod.update_profile, "__wrapped__") \
                else inspect.unwrap(mod.update_profile)()
    assert user.kobo_only_shelves_sync == 1
    assert calls == ["commit", 1], calls


@pytest.mark.unit
def test_kobo_only_shelves_sync_no_archive_when_already_on_866():
    """1 -> 1 is a no-op: re-saving the profile must not re-archive."""
    from cps.api import account as mod
    from cps import kobo_sync_status as kss
    user = _user(kobo_only_shelves_sync=1)
    with _ctx("/api/v1/account/profile", body={"kobo_only_shelves_sync": True}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=MagicMock())), \
             patch.object(mod, "_serialize_account", return_value={}), \
             patch.object(kss, "update_on_sync_shelfs") as archive:
            inspect.unwrap(mod.update_profile)()
    assert not archive.called


@pytest.mark.unit
def test_kobo_only_shelves_sync_no_archive_when_turning_off_866():
    """1 -> 0 must not archive — turning the restriction off widens the sync."""
    from cps.api import account as mod
    from cps import kobo_sync_status as kss
    user = _user(kobo_only_shelves_sync=1)
    with _ctx("/api/v1/account/profile", body={"kobo_only_shelves_sync": False}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=MagicMock())), \
             patch.object(mod, "_serialize_account", return_value={}), \
             patch.object(kss, "update_on_sync_shelfs") as archive:
            inspect.unwrap(mod.update_profile)()
    assert user.kobo_only_shelves_sync == 0
    assert not archive.called


@pytest.mark.unit
def test_kobo_only_shelves_sync_untouched_key_absent_866():
    """A profile save that does not mention the flag must not archive."""
    from cps.api import account as mod
    from cps import kobo_sync_status as kss
    user = _user(kobo_only_shelves_sync=0)
    with _ctx("/api/v1/account/profile", body={"locale": "de"}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=MagicMock())), \
             patch.object(mod, "_serialize_account", return_value={}), \
             patch.object(kss, "update_on_sync_shelfs") as archive:
            inspect.unwrap(mod.update_profile)()
    assert not archive.called


@pytest.mark.unit
def test_kobo_archive_failure_does_not_fail_the_save_866():
    """The flag is already committed when the sweep runs; a sweep error must not
    500 the request and leave the user thinking the setting did not save."""
    from cps.api import account as mod
    from cps import kobo_sync_status as kss
    user = _user(kobo_only_shelves_sync=0)
    with _ctx("/api/v1/account/profile", body={"kobo_only_shelves_sync": True}):
        with patch.object(mod, "current_user", user), \
             patch.object(mod, "ub", SimpleNamespace(session=MagicMock())), \
             patch.object(mod, "_serialize_account", return_value={"ok": True}), \
             patch.object(kss, "update_on_sync_shelfs", side_effect=RuntimeError("db locked")), \
             patch.object(kss, "ub", SimpleNamespace(session=MagicMock())):
            resp = inspect.unwrap(mod.update_profile)()
    assert resp.status_code == 200
    assert user.kobo_only_shelves_sync == 1


@pytest.mark.unit
def test_me_payload_exposes_kobo_only_shelves_sync_866():
    """The shelf page needs the account flag to decide whether to warn that a
    Kobo-sync mark is inert — /me carries it so the SPA does not have to fetch
    the whole account (app passwords, locale lists) on every shelf view."""
    from cps.api.serializers import serialize_user
    user = _user(kobo_only_shelves_sync=1, check_visibility=lambda _bit: True,
                 role_anonymous=lambda: False)
    payload = serialize_user(user)
    assert payload["kobo_only_shelves_sync"] is True

    off = serialize_user(_user(kobo_only_shelves_sync=0,
                               check_visibility=lambda _bit: True,
                               role_anonymous=lambda: False))
    assert off["kobo_only_shelves_sync"] is False


@pytest.mark.unit
def test_me_payload_kobo_flag_survives_missing_attribute_866():
    """An anonymous/partial user object must not fault /me."""
    from cps.api.serializers import serialize_user
    bare = _user(check_visibility=lambda _bit: True, role_anonymous=lambda: False)
    del bare.kobo_only_shelves_sync
    assert serialize_user(bare)["kobo_only_shelves_sync"] is False


# ── password policy exposure (#2632) ─────────────────────────────────────────

@pytest.mark.unit
def test_password_policy_mirrors_config():
    from cps.api import account as mod
    cfg = SimpleNamespace(
        config_password_policy=True, config_password_min_length=10,
        config_password_number=True, config_password_lower=False,
        config_password_upper=True, config_password_character=False,
        config_password_special=True,
    )
    with patch.object(mod, "config", cfg):
        assert mod._password_policy() == {
            "enabled": True, "min_length": 10, "number": True, "lower": False,
            "upper": True, "letter": False, "special": True,
        }
    cfg.config_password_policy = False
    cfg.config_password_min_length = None
    with patch.object(mod, "config", cfg):
        out = mod._password_policy()
    assert out["enabled"] is False and out["min_length"] == 0


# ── own Hardcover key (#3086) ────────────────────────────────────────────────

@pytest.mark.unit
def test_hardcover_key_is_checked_saved_and_never_sent_back(monkeypatch, tmp_path):
    from cps import ub
    from cps.services import hardcover
    from tests.unit.koreader_library_world import LibraryWorld
    verdicts = {"good": True, "old": False, "offline": None}
    monkeypatch.setattr(hardcover, "token_status", lambda token: {"valid": verdicts[token]})
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    try:
        world.add_user("alice")
        world.add_user("bob")
        alice = world.browser("alice")

        def save(key):
            return alice.post("/api/v1/account/hardcover-key", json={"key": key})

        def stored(name="alice"):
            world.session.expire_all()
            return world.session.query(ub.User).filter_by(name=name).one().hardcover_token

        assert alice.get("/api/v1/account").get_json()["hardcover"]["key_saved"] is False
        assert save("Bearer good ").get_json() == {"key_saved": True, "checked": True}
        assert stored() == "good" and not stored("bob")
        page = alice.get("/api/v1/account")
        assert page.get_json()["hardcover"]["key_saved"] is True
        assert "good" not in page.get_data(as_text=True)

        # A refused key leaves the working one in place.
        refused = save("old")
        assert refused.status_code == 400 and refused.get_json()["error"]["code"] == "key_rejected"
        assert stored() == "good"

        assert save("offline").get_json() == {"key_saved": True, "checked": False}
        assert save("").get_json() == {"key_saved": False, "checked": False}
        assert not stored()
    finally:
        world.close()


@pytest.mark.unit
def test_an_account_without_a_password_can_set_its_first_one(monkeypatch, tmp_path):
    """#2572: reverse-proxy auto-created accounts are stored with an empty
    password. The New UI must let them set one (classic profile parity), and the
    new password must then work for Basic Auth clients. An account that HAS a
    password still has to prove it."""
    from cps import constants
    from tests.unit.koreader_library_world import LibraryWorld
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    import cps.helper
    monkeypatch.setattr(cps.helper.config, "config_password_policy", False, raising=False)
    try:
        proxy_user = world.add_user("proxy")
        proxy_user.password = ""
        alice_user = world.add_user("alice")
        for user in (proxy_user, alice_user):
            user.role |= constants.ROLE_PASSWD
        world.session.commit()

        proxy = world.browser("proxy")
        assert proxy.get("/api/v1/account").get_json()["has_password"] is False
        # Policy off must not turn a missing value into a working password.
        for payload in ({}, {"new_password": ""}, {"new_password": None},
                        {"new_password": ["not a string"]}):
            assert proxy.post("/api/v1/account/password", json=payload).status_code == 400
            assert proxy.get("/api/v1/account").get_json()["has_password"] is False
        resp = proxy.post("/api/v1/account/password",
                          json={"current_password": "", "new_password": "Newpass123!"})
        assert resp.status_code == 204, resp.get_data(as_text=True)
        assert proxy.get("/api/v1/account").get_json()["has_password"] is True
        assert world.client.get("/kosync/users/auth",
                                headers=world.basic("proxy", "Newpass123!")).status_code == 200
        # Once set, the next change needs it like any other account.
        again = proxy.post("/api/v1/account/password",
                           json={"current_password": "", "new_password": "Other123!"})
        assert again.status_code == 400

        alice = world.browser("alice")
        assert alice.get("/api/v1/account").get_json()["has_password"] is True
        blind = alice.post("/api/v1/account/password", json={"new_password": "Other123!"})
        assert blind.status_code == 400
        assert world.client.get("/kosync/users/auth",
                                headers=world.basic("alice")).status_code == 200
    finally:
        world.close()
