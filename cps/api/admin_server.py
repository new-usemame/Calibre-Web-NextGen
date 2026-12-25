# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The classic "Basic Configuration" page for the new UI (#584, admin only).

``_sections()`` describes the settings; the page draws whatever it lists, with
the labels and help texts the classic page already has translations for. Saving
goes through ``cps.admin._configuration_update_helper``, the function behind the
classic form, so both pages check and apply a change the same way.

Settings that have a page of their own are not repeated here: sign-in, HTTPS and
reverse proxies (Security), and tags for uploaded books (Library settings).
"""
import json

from flask import jsonify, request
from flask_babel import gettext as _

from . import api_v1
from .. import config
from ..admin import _configuration_update_helper, cover_generator_choices, feature_support
from ..usermanagement import login_required_if_no_ano
from .admin import _err, _require_admin


def _field(kind, key, label, help_text="", **more):
    field = {"key": key, "type": kind, "label": label, "help": help_text, **more}
    if kind == "secret":
        field["is_set"] = bool(getattr(config, key, None))
        field.setdefault("removable", True)
        return field
    value = field["value"] if "value" in field else getattr(config, key, None)
    if kind == "bool":
        value = bool(value)
    elif kind == "choice":
        value = str(value)
        field["options"] = [{"value": str(option), "label": text} for option, text in field["options"]]
    elif kind == "text":
        value = value or ""
    field["value"] = value
    return field


def _bool(key, label, help_text="", **more):
    return _field("bool", key, label, help_text, **more)


def _text(key, label, help_text="", **more):
    return _field("text", key, label, help_text, **more)


def _number(key, label, low, high, help_text="", **more):
    return _field("int", key, label, help_text, min=low, max=high, **more)


def _choice(key, label, options, help_text="", **more):
    return _field("choice", key, label, help_text, options=options, **more)


def _secret(key, label, help_text="", **more):
    return _field("secret", key, label, help_text, **more)


def _set_by(name):
    return _("Set by %(name)s when the server starts", name=name)


def _kobo_section():
    on = [["config_kobo_sync", True]]
    padded = on + [["config_kobo_cover_padding_enabled", True]]
    return {"key": "kobo", "title": "Kobo", "fields": [
        _bool("config_kobo_sync", _("Enable Kobo sync"), restart=True),
        _bool("config_kobo_two_way_annotation_sync", _("Allow Kobo highlight restore"),
              _("Lets a Kobo that loses a book’s highlights, for example after the book is downloaded again, get them back from this server. Each Kobo only gets the highlights made on it. Off by default, and each user also has to turn it on for their own account."),
              when=on),
        _bool("config_kobo_proxy", _("Proxy unknown requests to Kobo Store"), when=on),
        _bool("config_kobo_prefer_kepub", _("Produce and prefer KEPUB for Kobo delivery"),
              _("Missing KEPUB files are created for books already delivered to a Kobo. EPUB remains the source format.")
              if config.config_kepubifypath else
              _("Kepubify was not found. Set its path under External binaries before this preference can convert books."),
              when=on),
        _bool("config_kobo_suppress_replayed_entitlements", _("Suppress unchanged Kobo entitlement replays"),
              _("On by default. Books already acknowledged by the same reader are protected for every sync-token shape. Use Full Sync or resend to deliberately deliver them again."),
              when=on),
        _number("config_external_port", _("Server External Port (for port forwarded API calls)"), 1, 65535, when=on),
        _bool("config_hardcover_annotations_sync", _("Sync Kobo annotations to Hardcover (Requires API key per user)"), when=on),
        _bool("config_kobo_cover_padding_enabled", _("Pad book covers to Kobo screen aspect ratio"),
              _("Eliminates the white letterbox bars that Kobo devices show on covers whose aspect ratio does not match the screen. Padding is applied server-side; original cover files on disk are unchanged."),
              when=on),
        _choice("config_kobo_cover_padding_aspect", _("Target aspect ratio"), [
            ("kobo_libra_color", _("Kobo Libra Color / Libra 2 (1264x1680)")),
            ("kobo_clara", _("Kobo Clara HD / 2E / BW / Colour (1072x1448)")),
            ("3:4", _("3:4 (generic)")),
            ("2:3", _("2:3 (publisher cover, no padding for typical covers)")),
        ], when=padded),
        _choice("config_kobo_cover_padding_fill_mode", _("Fill style"), [
            ("edge_mirror", _("Edge mirror — extend the artwork (recommended)")),
            ("edge_blur", _("Edge blur — soft bokeh border")),
            ("gradient", _("Gradient — palette-matched top/bottom blend")),
            ("dominant", _("Solid: most-common color in the cover")),
            ("average", _("Solid: average color of the cover")),
            ("manual", _("Solid: custom color")),
            ("stretch", _("Stretch to fill — no border, slight distortion")),
            ("scale_crop", _("Crop to fill — no border, trims the edges")),
        ], when=padded),
        _text("config_kobo_cover_padding_color", _("Custom border color (hex)"),
              _("Only used when fill style is 'Solid: custom color'. Format: #RRGGBB."),
              when=padded + [["config_kobo_cover_padding_fill_mode", "manual"]], placeholder="#1a1a1a"),
    ]}


def _content_server_section():
    on = [["config_calibre_server_enabled", True]]
    signed_in = on + [["config_calibre_server_anonymous_writes", False]]
    from_env = getattr(config, "config_calibre_server_env", {})

    def env(name):
        return {"locked": _set_by(name.upper())} if from_env.get(name) else {}

    return {"key": "content-server", "title": _("Calibre Content Server"), "fields": [
        _bool("config_calibre_server_enabled", _("Enable Calibre Content Server")),
        _number("config_calibre_server_port", _("Content Server Port"), 1, 65535, when=on, **env("port")),
        _text("config_calibre_server_listen", _("Content Server Listen Address"),
              _("127.0.0.1 keeps the content server reachable only from this machine. Enter 0.0.0.0 to expose it on the network, which is required to reach it from another container or host."),
              when=on, placeholder="127.0.0.1"),
        _bool("config_calibre_server_anonymous_writes", _("Allow Anonymous Writes (no username or password required)"),
              _("Without a username and password, anyone who can reach the listen address can read the whole library. Behind Docker port mapping or a reverse proxy on this machine, every client appears to come from the same address, so allowing that address lets everyone write."),
              when=on),
        _text("config_calibre_server_trusted_ips", _("Addresses Allowed to Write Without a Password (Comma Separated IPs/CIDRs)"),
              _("Leave empty to allow unauthenticated writes only from this machine. Every address listed here can add, edit and delete books in the library without any credentials, so keep it as narrow as possible."),
              when=on + [["config_calibre_server_anonymous_writes", True]]),
        _text("config_calibre_server_username", _("Content Server Username"), when=signed_in, **env("username")),
        _secret("config_calibre_server_password_e", _("Content Server Password"), when=signed_in, removable=False,
                **env("password")),
    ]}


def _services_section():
    fields = []
    if feature_support.get("goodreads"):
        fields += [
            _bool("config_use_goodreads", _("Use Goodreads")),
            _secret("config_goodreads_api_key", _("Goodreads API Key"), when=[["config_use_goodreads", True]]),
        ]
    sync_source = config.hardcover_sync_source()
    token_source = config.hardcover_token_source()
    fields += [
        _bool("config_hardcover_sync", _("Enable Hardcover Sync"), value=config.hardcover_sync_enabled(),
              **({} if sync_source == "database" else {"locked": _set_by(sync_source)})),
        _secret("config_hardcover_token", _("Hardcover API Key"),
                **({"locked": _set_by(token_source)} if token_source in ("HARDCOVER_TOKEN", "HARDCOVER_TOKEN_FILE") else {})),
        _secret("config_google_books_api_key", _("Google Books API Key")),
    ]
    return {"key": "services", "title": _("Book information services"), "fields": fields}


def _sections():
    uploads_on = [["config_uploading", True]]
    policy = [["config_password_policy", True]]
    limiter = [["config_ratelimiter", True]]
    covers = cover_generator_choices()
    sections = [
        {"key": "access", "title": _("Accounts"), "fields": [
            _bool("config_anonbrowse", _("Enable Anonymous Browsing")),
            _bool("config_public_reg", _("Enable Public Registration")),
            _bool("config_register_email", _("Use Email as Username"), when=[["config_public_reg", True]]),
            _bool("config_user_hide_enabled", _("Allow users to hide books from their personal library"),
                  _("On by default for new installations; an existing saved choice is preserved during upgrades. When enabled, each user gets a hide button on the book detail page that drops the book out of their own index/search/OPDS without affecting other users. Recovery is via the profile page (Hidden Books link).")),
        ]},
        {"key": "files", "title": _("Uploads and downloads"), "fields": [
            _bool("config_uploading", _("Enable Uploads")),
            _text("config_upload_formats", _("Allowed Upload Fileformats"), when=uploads_on),
            _bool("config_check_extensions", _("Check if file extensions matches file content on upload"), when=uploads_on),
            _bool("config_unicode_filename", _("Convert non-English characters in title and author while saving to disk")),
            _bool("config_embed_metadata", _("Embed Metadata to Ebook File on Download/Conversion/e-mail (needs Calibre/Kepubify binaries)")),
        ]},
        {"key": "covers", "title": _("Covers"), "fields": [
            _choice("config_cover_generator_default_preset", _("Default cover design"),
                    [(preset["id"], _(preset["label"])) for preset in covers["presets"]],
                    _("The design the cover designer opens on, and the one used for covers generated automatically.")),
            _bool("config_cover_generator_auto_enabled", _("Design a cover for books that arrive without one"),
                  _("New books imported without a cover get a generated cover in the default design instead of the grey placeholder. Books that already have a cover are never touched.")
                  if covers["availability"]["available"] else
                  _("No cover renderer is available on this installation, so no cover can be generated.")),
            _bool("config_import_no_made_up_covers", _("Leave a new book without a cover if its file has none"),
                  _("Otherwise an EPUB without a cover gets a picture of its first page, and a converted book gets a plain title card. With this on, you can list such books in a smart shelf and add covers yourself. A PDF still uses its first page.")),
        ]},
    ]
    if feature_support.get("kobo"):
        sections.append(_kobo_section())
    sections += [
        _services_section(),
        {"key": "passwords", "title": _("Passwords and sessions"), "fields": [
            _bool("config_password_policy", _("User Password policy")),
            _number("config_password_min_length", _("Minimum password length"), 1, 40, when=policy),
            _bool("config_password_number", _("Enforce number"), when=policy),
            _bool("config_password_lower", _("Enforce lowercase characters"), when=policy),
            _bool("config_password_upper", _("Enforce uppercase characters"), when=policy),
            _bool("config_password_character", _("Enforce characters (needed For Chinese/Japanese/Korean Characters)"), when=policy),
            _bool("config_password_special", _("Enforce special characters"), when=policy),
            _choice("config_session", _("Session protection"), [(0, _("Basic")), (1, _("Strong"))], restart=True),
            _bool("config_ratelimiter", _("Limit failed login attempts"), restart=True),
            _text("config_limiter_uri", _("Configure Backend for Limiter"), when=limiter, restart=True),
            _text("config_limiter_options", _("Options for Limiter Backend"), when=limiter, restart=True),
        ]},
        _content_server_section(),
        {"key": "server", "title": _("Server"), "fields": [
            _text("config_trustedhosts", _("Trusted Hosts (Comma Separated)"), restart=True),
            _choice("config_updatechannel", _("Update Channel"), [(0, _("Stable")), (2, _("Nightly"))]),
        ]},
        {"key": "binaries", "title": _("External binaries"), "fields": [
            _text("config_binariesdir", _("Path to Calibre Binaries")),
            _text("config_calibre", _("Calibre E-Book Converter Settings")),
            _text("config_kepubifypath", _("Path to Kepubify E-Book Converter")),
            _text("config_rarfile_location", _("Location of Unrar binary")),
        ]},
        {"key": "logs", "title": _("Logs"), "fields": [
            _choice("config_log_level", _("Log Level"), [(10, "DEBUG"), (20, "INFO"), (30, "WARNING"), (40, "ERROR")], restart=True),
            _text("config_logfile", _("Location and name of logfile (/dev/stdout for no entry)"), restart=True),
            _bool("config_access_log", _("Enable Access Log"), restart=True),
            _text("config_access_logfile", _("Location and name of access logfile (access.log for no entry)"),
                  when=[["config_access_log", True]], restart=True),
        ]},
    ]
    return sections


def _form_value(field, value):
    """The value as the classic form would send it, or ValueError."""
    kind = field["type"]
    if kind == "secret" and value is None and field["removable"]:
        return ""
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError
        return "on" if value else ""
    if kind == "int":
        if isinstance(value, bool) or not field["min"] <= int(value) <= field["max"]:
            raise ValueError
        return str(int(value))
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError
    if kind == "choice" and value not in {option["value"] for option in field["options"]}:
        raise ValueError
    return value


@api_v1.route("/admin/server")
@login_required_if_no_ano
def admin_server_settings():
    guard = _require_admin()
    if guard:
        return guard
    return jsonify({"sections": _sections()})


@api_v1.route("/admin/server", methods=["POST"])
@login_required_if_no_ano
def admin_save_server_settings():
    """Save the settings in ``values``; the ones left out stay as they are."""
    guard = _require_admin()
    if guard:
        return guard
    values = (request.get_json(silent=True) or {}).get("values")
    if not isinstance(values, dict) or not values:
        return _err("invalid_request", _("Nothing to save"), 400)
    fields = {field["key"]: field for section in _sections() for field in section["fields"]}
    changes = {}
    for key, value in values.items():
        field = fields.get(key)
        if field is None or field.get("locked"):
            return _err("invalid_request", _("This setting can't be changed here: %(name)s", name=key), 400)
        try:
            changes[key] = _form_value(field, value)
        except (TypeError, ValueError):
            return _err("invalid_value", _("Check the value of “%(name)s”", name=field["label"]), 400)
    # The content server's settings are checked together, so they go together.
    if any(key.startswith("config_calibre_server_") for key in changes):
        for key, field in fields.items():
            if key.startswith("config_calibre_server_") and "value" in field and not field.get("locked"):
                changes.setdefault(key, _form_value(field, field["value"]))
    answer = json.loads(_configuration_update_helper(changes).get_data(as_text=True))
    messages = answer["result"]
    if messages[0]["type"] == "danger":
        return _err("not_saved", messages[0]["message"], 400)
    return jsonify({"sections": _sections(), "restarting": bool(answer.get("reboot")),
                    "notes": [message["message"] for message in messages[1:]]})
