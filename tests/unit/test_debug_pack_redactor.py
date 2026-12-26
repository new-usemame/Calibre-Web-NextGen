# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for fork issue #312 — Tier 2: debug-pack redactor.

The audit in this thread caught that `/admin/debug` zip includes:

* `mail_password` — plaintext SMTP password
* `mail_gmail_token` — JSON OAuth refresh token
* `config_ldap_serv_password` — plaintext LDAP bind password

…among other secrets the `to_dict()` substring filter missed. A user
who downloads that zip and uploads it to a GitHub issue (the scenario
this whole feature exists for) hands those credentials to the
internet.

Pin the new contract: a `_redact_for_export()` function takes the
settings dict and returns a copy with every known-secret field replaced
by a placeholder, plus regex-based defense-in-depth for anything that
looks like a JWT, bearer token, base64 OAuth response, or AWS-shape key.
"""

from __future__ import annotations

import json

import pytest


def _redactor():
    from cps.debug_info import _redact_for_export
    return _redact_for_export


def _list_as_safe(monkeypatch, *keys):
    """Put made-up keys on the allow-list, to test what is done with a listed value."""
    from cps import debug_info
    monkeypatch.setattr(debug_info, "_SAFE_SETTINGS", debug_info._SAFE_SETTINGS | frozenset(keys))


@pytest.mark.unit
class TestRedactorRemovesNamedSecrets:
    def test_mail_password_redacted(self):
        out = _redactor()({"mail_password": "hunter2", "config_port": 8083})
        assert out["mail_password"] != "hunter2"
        assert "hunter2" not in json.dumps(out), (
            "Plaintext SMTP password must not appear anywhere in redacted "
            "output, even as a substring of another field."
        )

    def test_mail_password_e_encrypted_shadow_also_redacted(self):
        """The encrypted shadow `mail_password_e` is a Fernet token; it's
        not directly a credential, but exposing the ciphertext + the key
        in the same export breaks the encryption. Redact both."""
        out = _redactor()({"mail_password_e": "gAAAAABm..."})
        assert "gAAAAABm" not in json.dumps(out)

    def test_ldap_bind_password_redacted(self):
        out = _redactor()({"config_ldap_serv_password": "binddn-secret"})
        assert "binddn-secret" not in json.dumps(out)

    def test_gmail_oauth_token_redacted(self):
        token_json = json.dumps({
            "refresh_token": "1//abc.def.ghi",
            "access_token": "ya29.xyz",
        })
        out = _redactor()({"mail_gmail_token": token_json})
        body = json.dumps(out)
        assert "1//abc.def.ghi" not in body
        assert "ya29.xyz" not in body

    def test_unknown_secret_named_password_redacted_by_substring(self):
        out = _redactor()({"some_future_password_field": "leak-me"})
        assert "leak-me" not in json.dumps(out)

    def test_unknown_secret_named_token_redacted_by_substring(self):
        out = _redactor()({"some_future_token_field": "bearer-xyz"})
        assert "bearer-xyz" not in json.dumps(out)

    def test_unknown_secret_named_secret_redacted_by_substring(self):
        out = _redactor()({"some_future_client_secret": "deadbeef"})
        assert "deadbeef" not in json.dumps(out)


@pytest.mark.unit
class TestRedactorDefenseInDepth:
    def test_jwt_shaped_value_redacted_regardless_of_field_name(self):
        # Three base64 segments separated by dots = JWT shape.
        jwt = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
               "eyJzdWIiOiJ0ZXN0In0."
               "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
        out = _redactor()({"unrelated_field": f"prefix {jwt} suffix"})
        assert jwt not in json.dumps(out), (
            "JWT-shaped values must be redacted even when not in a "
            "secret-named field (defense-in-depth)."
        )

    def test_long_random_token_redacted_in_sensitive_named_field(self):
        # The aggressive long-token pattern only runs on sensitive-named
        # fields, where defense-in-depth has a clear payoff.
        long_token = "a1b2c3d4e5f6g7h8i9j0" * 4  # 80 chars
        out = _redactor()({"my_token_holder": long_token})
        assert long_token not in json.dumps(out)

    def test_long_random_string_in_innocuous_field_preserved(self, monkeypatch):
        # Keep long diagnostic values such as checksums when the field
        # does not carry credentials or describe the host installation.
        _list_as_safe(monkeypatch, "some_checksum_diagnostic")
        sha256 = "a" * 64
        out = _redactor()({"some_checksum_diagnostic": sha256})
        assert out["some_checksum_diagnostic"] == sha256


@pytest.mark.unit
class TestRedactorTypePreservation:
    """Regression for code-review finding: previous _redact_value called
    str(value) on lists/dicts, corrupting the exported JSON shape."""

    def test_list_value_preserved_as_list(self, monkeypatch):
        _list_as_safe(monkeypatch, "allowed_domains")
        out = _redactor()({"allowed_domains": ["a.com", "b.com"]})
        assert out["allowed_domains"] == ["a.com", "b.com"]
        assert isinstance(out["allowed_domains"], list)

    def test_dict_value_preserved_as_dict(self, monkeypatch):
        _list_as_safe(monkeypatch, "feature_flags")
        out = _redactor()({"feature_flags": {"k": 1, "m": True}})
        assert out["feature_flags"] == {"k": 1, "m": True}
        assert isinstance(out["feature_flags"], dict)

    def test_none_value_preserved_as_none(self, monkeypatch):
        _list_as_safe(monkeypatch, "optional_setting")
        out = _redactor()({"optional_setting": None})
        assert out["optional_setting"] is None


@pytest.mark.unit
class TestRedactorPreservesNonSensitiveData:
    def test_port_setting_unchanged(self):
        out = _redactor()({"config_external_port": 8083})
        assert out["config_external_port"] == 8083

    def test_boolean_settings_unchanged(self):
        out = _redactor()({"config_anonbrowse": False, "config_uploading": True})
        assert out["config_anonbrowse"] is False
        assert out["config_uploading"] is True

    def test_free_text_shows_only_that_it_is_set(self):
        # Free text can hold a name or a domain, so it is not shown even
        # where it looks harmless (here, a title-sorting pattern).
        out = _redactor()({"config_title_regex": r"^(A|The|An)\s+"})
        assert out["config_title_regex"] == "set"

    def test_password_policy_ints_preserved(self):
        """`config_password_min_length` is a policy integer, NOT a
        password. Container testing of #312 caught the false positive
        — the substring filter must only redact actual string credentials."""
        out = _redactor()({"config_password_min_length": 8})
        assert out["config_password_min_length"] == 8

    def test_password_policy_bools_preserved(self):
        out = _redactor()({
            "config_password_lower": True,
            "config_password_upper": True,
            "config_password_special": False,
        })
        assert out["config_password_lower"] is True
        assert out["config_password_upper"] is True
        assert out["config_password_special"] is False

    def test_returns_a_copy_not_in_place_mutation(self):
        original = {"mail_password": "hunter2", "config_external_port": 8083}
        out = _redactor()(original)
        assert original["mail_password"] == "hunter2", (
            "Redactor must not mutate the caller's dict — that would "
            "destroy the running app's settings."
        )
        assert out is not original


@pytest.mark.unit
class TestSettingsShowOnlyWhatIsListed:
    """A shared archive shows a named list of settings by value; every other
    setting shows only whether it is set."""

    @pytest.mark.parametrize("key, value", [
        ("config_theme", 1),
        ("config_external_port", 8083),
        ("config_log_level", 20),
        ("config_default_locale", "fr"),
        ("config_upload_formats", "epub,kepub,pdf"),
        ("config_kobo_sync", True),
        ("config_uploading", 0),
        # The policy settings keep their value, down to a False and a minimum length.
        ("config_password_min_length", 8),
        ("config_password_policy", True),
        ("config_password_special", False),
        ("config_calibre_server_env", {"port": False, "username": False, "password": False}),
    ])
    def test_a_listed_setting_keeps_its_value(self, key, value):
        assert _redactor()({key: value})[key] == value

    @pytest.mark.parametrize("key, value", [
        ("config_calibre_web_title", "The Smiths' Library"),
        ("config_server_announcement", "Back up at smith.example.org"),
        ("config_custom_css", "body { background: url(//smith.example.org/x.png) }"),
        ("config_support_url", "https://smith.example.org/help"),
        ("config_support_label", "Ask Sam"),
        ("config_trustedhosts", "smith.example.org,10.0.0.7"),
        ("config_ldap_dn", "dc=smith,dc=example,dc=org"),
        ("config_ldap_user_object", "(uid=%s)"),
        ("config_ldap_group_object_filter", "(&(objectClass=posixGroup)(cn=%s))"),
        ("config_ldap_group_name", "smiths"),
        ("config_ldap_serv_username", "cn=admin,dc=smith,dc=example,dc=org"),
        ("config_title_regex", r"^(A|The)\s+"),
        ("mail_password", "hunter2"),
        ("config_calibre_dir", "/srv/Private Reader"),
    ])
    def test_free_text_and_private_settings_show_only_that_they_are_set(self, key, value):
        out = _redactor()({key: value})
        assert out[key] == "set"
        assert value not in json.dumps(out)

    @pytest.mark.parametrize("value", ["", None, [], {}])
    def test_an_empty_unlisted_setting_shows_as_unset(self, value):
        assert _redactor()({"config_support_url": value})["config_support_url"] == "unset"

    @pytest.mark.parametrize("value", [False, 0, "0", " ", ["a"], {"k": 1}])
    def test_a_false_or_zero_is_a_value_somebody_chose(self, value):
        assert _redactor()({"config_support_url": value})["config_support_url"] == "set"

    def test_a_setting_added_later_is_hidden_until_it_is_listed(self):
        out = _redactor()({
            "config_future_option": "something private",
            "config_future_switch": True,
            "config_future_limit": 12,
            "config_future_password": "also private",
        })
        assert out == {k: "set" for k in out}

    def test_a_listed_setting_still_has_the_older_guards(self, monkeypatch):
        # Secret-looking names and JWT-shaped values are scrubbed even where a key is listed.
        _list_as_safe(monkeypatch, "some_token_holder", "some_plain_option")
        jwt = ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ0ZXN0In0."
               "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
        out = _redactor()({"some_token_holder": "abc", "some_plain_option": f"x {jwt} y"})
        assert out["some_token_holder"] == "<redacted>"
        assert jwt not in json.dumps(out)

    def test_the_debug_download_is_not_affected(self):
        # The redactor only runs for the shareable archive; this pins that the caller's dict is untouched.
        original = {"config_calibre_web_title": "The Smiths' Library", "config_external_port": 8083}
        _redactor()(original)
        assert original["config_calibre_web_title"] == "The Smiths' Library"


@pytest.mark.unit
class TestTheListStaysSafe:
    """Guards on the list itself, so a free-text setting cannot be added to it by accident."""

    # The only texts allowed on the list: each is picked from a fixed set of choices.
    FIXED_CHOICE_TEXTS = {
        "config_cover_generator_default_preset", "config_default_language", "config_default_locale",
        "config_default_ui_font_body", "config_default_ui_font_display", "config_kobo_cover_padding_aspect",
        "config_kobo_cover_padding_color", "config_kobo_cover_padding_fill_mode", "config_opds_default_locale",
        "config_upload_formats",
    }
    RUNTIME_KEYS = {"config_calibre_server_env", "db_configured"}  # set on the config object, not columns

    def test_every_listed_key_is_a_real_setting(self):
        # A typo here would hide a setting for good, and nothing else would notice.
        from cps import config_sql, debug_info
        columns = {c.name for c in config_sql._Settings.__table__.columns}
        assert debug_info._SAFE_SETTINGS <= columns | self.RUNTIME_KEYS

    def test_only_switches_numbers_and_fixed_choices_are_listed(self):
        import sqlalchemy
        from cps import config_sql, debug_info
        columns = {c.name: c.type for c in config_sql._Settings.__table__.columns}
        for key in debug_info._SAFE_SETTINGS & columns.keys():
            if isinstance(columns[key], (sqlalchemy.Boolean, sqlalchemy.Integer)):
                continue
            assert key in self.FIXED_CHOICE_TEXTS, f"{key} is free text, so it must not be listed"

    def test_no_secret_or_private_install_field_is_listed(self):
        from cps import debug_info
        assert not debug_info._SAFE_SETTINGS & (debug_info._KNOWN_SECRET_FIELDS | debug_info._PRIVATE_INSTALL_FIELDS)

    def test_the_free_text_settings_named_in_review_are_not_listed(self):
        from cps import debug_info
        free_text = {
            "config_calibre_web_title", "config_server_announcement", "config_custom_css", "config_support_url",
            "config_support_label", "config_trustedhosts", "config_ldap_dn", "config_ldap_user_object",
            "config_ldap_member_user_object", "config_ldap_group_object_filter", "config_ldap_group_members_field",
            "config_ldap_group_name", "config_ldap_serv_username", "config_ldap_provider_url",
        }
        assert not free_text & debug_info._SAFE_SETTINGS

    def test_the_password_policy_settings_are_listed(self):
        from cps import debug_info
        policy = {"config_password_min_length", "config_password_policy", "config_password_number",
                  "config_password_lower", "config_password_upper", "config_password_character",
                  "config_password_special"}
        assert policy <= debug_info._SAFE_SETTINGS

    def test_the_note_inside_the_pack_says_how_other_settings_appear(self):
        from cps import debug_info
        note = debug_info._SANITIZED_NOTE
        assert '"set" or "unset"' in note
        assert "added later stays hidden until it is listed" in note
        assert "SMTP identifiers" not in note  # the old, narrower wording
