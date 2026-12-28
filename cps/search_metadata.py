# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import functools
import importlib
import inspect
import json
import os
import re
import sys

import requests
from flask import Blueprint, request, url_for, make_response, jsonify, copy_current_request_context
from .cw_login import current_user
from flask_babel import get_locale
from sqlalchemy.exc import InvalidRequestError, OperationalError
from sqlalchemy.orm.attributes import flag_modified

from cps.services import book_lookup, page_counts, parallel
from cps.services import value_map
from cps.services.isbn import normalize as normalize_isbn
from cps.services.Metadata import Metadata, ProviderRefused
from cps.services.cover_picker import format_provider_summary
from cps.services.cover_booster import boost_covers
from .clean_html import clean_string
from . import calibre_db, config, constants, db, logger, search_trace, ub, web_server
from .config_sql import normalize_contact_email
from .helper import tags_filters
from .usermanagement import user_login_required
from .metadata_constants import metadata_provider_enabled, ORDER_OPT_IN_METADATA_PROVIDERS


meta = Blueprint("metadata", __name__)

log = logger.create()

try:
    from dataclasses import asdict
except ImportError:
    log.info('*** "dataclasses" is needed for calibre-web automated to run. Please install it using pip: "pip install dataclasses" ***')
    print('*** "dataclasses" is needed for calibre-web automated to run. Please install it using pip: "pip install dataclasses" ***')
    web_server.stop(True)
    sys.exit(6)

new_list = list()
meta_dir = os.path.join(constants.BASE_DIR, "cps", "metadata_provider")
modules = os.listdir(os.path.join(constants.BASE_DIR, "cps", "metadata_provider"))
for f in modules:
    if os.path.isfile(os.path.join(meta_dir, f)) and not f.endswith("__init__.py"):
        a = os.path.basename(f)[:-3]
        try:
            importlib.import_module("cps.metadata_provider." + a)
            new_list.append(a)
        except (IndentationError, SyntaxError) as e:
            log.error("Syntax error for metadata source: {} - {}".format(a, e))
        except ImportError as e:
            log.debug("Import error for metadata source: {} - {}".format(a, e))


def list_classes(provider_list):
    classes = list()
    for element in provider_list:
        for name, obj in inspect.getmembers(
            sys.modules["cps.metadata_provider." + element]
        ):
            if (
                inspect.isclass(obj)
                and name != "Metadata"
                and issubclass(obj, Metadata)
            ):
                classes.append(obj())
    return classes


cl = list_classes(new_list)
# Alphabetises the list of Metadata providers
cl.sort(key=lambda x: x.__class__.__name__)


# Optional verbose logging across every metadata provider — flip via env
# CWA_METADATA_DEBUG=1 to bump the family of cps.metadata_provider.* loggers
# to DEBUG without touching the global log level.
if os.environ.get("CWA_METADATA_DEBUG", "").lower() in ("1", "true", "yes"):
    import logging
    for provider_module in new_list:
        logging.getLogger("cps.metadata_provider." + provider_module).setLevel(logging.DEBUG)
    logging.getLogger("cps.search_metadata").setLevel(logging.DEBUG)
    log.info("CWA_METADATA_DEBUG=1: metadata-provider logs bumped to DEBUG")


# Helper to load global provider enablement map from CWA settings
def _get_global_provider_enabled_map() -> dict:
    try:
        # Import here to avoid circular import issues and keep startup fast
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB
        cwa_db = CWA_DB()
        settings = cwa_db.get_cwa_settings()
        
        if not settings:
            log.warning("Could not get CWA settings for provider enabled map")
            return {}
        
        from cps.cwa_functions import parse_metadata_providers_enabled
        return parse_metadata_providers_enabled(
            settings.get('metadata_providers_enabled', '{}')
        )
    except Exception as e:
        # On any failure, treat as all enabled (empty dict = all default to enabled)
        log.warning(f"Error loading provider enabled map: {e}")
        return {}
    # Remove redundant return


# Helper to load the configured provider hierarchy from CWA settings (fork #405).
# The interactive search modal must present providers in the order the user
# configured — the same order the ingest auto-fetch in cps/metadata_helper.py
# obeys — falling back to alphabetical only for providers not named in the
# hierarchy. Returns the ordered list of provider ids.
def _get_provider_hierarchy() -> list:
    from .metadata_constants import (
        DEFAULT_METADATA_PROVIDER_HIERARCHY,
        DEFAULT_METADATA_PROVIDER_HIERARCHY_JSON,
    )
    try:
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB
        settings = CWA_DB().get_cwa_settings() or {}
        hierarchy = json.loads(
            settings.get('metadata_provider_hierarchy', DEFAULT_METADATA_PROVIDER_HIERARCHY_JSON)
        )
        if not isinstance(hierarchy, list):
            raise ValueError("metadata_provider_hierarchy must be a list")
        return [p for p in hierarchy if isinstance(p, str)]
    except Exception as e:
        log.warning(f"Error loading provider hierarchy, using default: {e}")
        return list(DEFAULT_METADATA_PROVIDER_HIERARCHY)


def _hierarchy_sort_key(hierarchy: list):
    """Sort key: configured-hierarchy index first (providers not listed sort
    after all listed ones), then alphabetical by provider id for stability."""
    order = {pid: idx for idx, pid in enumerate(hierarchy)}
    big = len(order)

    def key(provider_id: str, name: str = ""):
        return (order.get(provider_id, big), (name or provider_id).lower())

    return key

# Providers that take a single API token / key plus the config column that
# stores it and a public signup URL. Used by the metadata-search modal's
# 🔑 Keys panel so users don't have to leave the modal to plug in a key.
PROVIDER_KEY_REGISTRY = {
    "hardcover": {
        "name":   "Hardcover",
        "config": "config_hardcover_token",
        # Optional: a ConfigSQL method that resolves the key from every
        # supported source, not just the column. HARDCOVER_TOKEN and
        # HARDCOVER_TOKEN_FILE are deliberately never persisted to the
        # column, so the column alone under-reports them — fork #896.
        "resolver": "resolved_hardcover_token",
        "signup": "https://hardcover.app/account/api",
        "help":   "Free Hardcover account; click 'API Tokens' on your profile page.",
    },
    "google": {
        "name":   "Google Books",
        "config": "config_google_books_api_key",
        "signup": "https://console.cloud.google.com/apis/library/books.googleapis.com",
        "help":   "Enable 'Books API' in any Google Cloud project, then create an API key under Credentials.",
    },
    "comicvine": {
        "name":   "ComicVine",
        "config": "config_comicvine_api_key",
        # Resolver, not the raw column: COMICVINE_API_KEY and
        # COMICVINE_API_KEY_FILE are never persisted to the column, so the
        # column alone under-reports them — same shape as Hardcover (#896).
        "resolver": "resolved_comicvine_api_key",
        "signup": "https://comicvine.gamespot.com/api/",
        "help":   "Optional. ComicVine works without a key on a shared one that "
                  "every install sends, so it can hit the rate limit. A free key "
                  "gives you your own quota.",
    },
    "openlibrary": {
        "name": "Open Library",
        "config": "config_openlibrary_contact_email",
        "resolver": "resolved_openlibrary_contact_email",
        "kind": "email",
        "secret": False,
        "label": "Contact email (optional)",
        "placeholder": "you@example.org",
        "signup": "https://openlibrary.org/developers/api",
        "signup_label": "Open Library API policy",
        "help": "Open Library has no API key. Giving a contact email raises the "
                "request limit for this server. The address is sent to Open Library "
                "and the Internet Archive in each request.",
    },
}


def _is_admin_user() -> bool:
    try:
        return bool(current_user.role_admin())
    except Exception:
        return False


def _can_edit_books() -> bool:
    """True only for a user who may change a book's records/files."""
    try:
        return bool(current_user.role_edit())
    except Exception:
        return False


def _parse_book_id(value):
    """A positive integer book id, or None for anything else."""
    try:
        book_id = int(value)
    except (TypeError, ValueError):
        return None
    return book_id if book_id > 0 else None


def _provider_configured(spec) -> bool:
    """True when a provider has a usable key, from any source it supports.

    Single source of truth for the Keys panel badge. A provider may name a
    ``resolver`` — a ConfigSQL method that also consults env / secret-file
    sources — in which case asking the raw config column would under-report
    a key that the provider itself resolves and uses (fork #896).
    """
    resolver = getattr(config, spec.get("resolver") or "", None)
    if callable(resolver):
        return bool(resolver())
    return bool(getattr(config, spec["config"], None))


@meta.route("/metadata/keys")
@user_login_required
def metadata_keys():
    """Return the credential inventory for providers that support one.

    Never returns the actual key value — only whether a key is configured.
    Used to populate the modal's 🔑 Keys panel.
    """
    payload = []
    can_edit = _is_admin_user()
    for pid, spec in PROVIDER_KEY_REGISTRY.items():
        secret = spec.get("secret", True)
        entry = {
            "id":            pid,
            "name":          spec["name"],
            "configured":    _provider_configured(spec),
            "signup":        spec.get("signup", ""),
            "help":          spec.get("help", ""),
            "can_edit":      can_edit,
            "kind":          spec.get("kind", "key"),
            "secret":        secret,
            "label":         spec.get("label", "API key"),
            "placeholder":   spec.get("placeholder", ""),
            "signup_label":  spec.get("signup_label", "Get key"),
        }
        if not secret and can_edit:
            resolver = getattr(config, spec.get("resolver") or "", None)
            if callable(resolver):
                entry["value"] = resolver() or ""
            else:
                entry["value"] = getattr(config, spec["config"], None) or ""
        if pid == "openlibrary":
            entry["save_data"] = bool(
                getattr(config, "config_openlibrary_save_data", False))
        payload.append(entry)
    return make_response(jsonify(payload))


@meta.route("/metadata/cover/preview", methods=["POST"])
@user_login_required
def metadata_cover_preview():
    """Validate a cover URL the user pasted on the edit page (or in the
    cover-picker URL panel without a book scope). Same code path the
    save handler uses, so successful preview = successful save."""
    from cps.services.cover_url_validator import validate_cover_url
    body = request.get_json(silent=True) or {}
    result = validate_cover_url(body.get("url") or "")
    return make_response(jsonify(result.to_dict()))


@meta.route("/metadata/keys/<prov_id>", methods=["POST"])
@user_login_required
def metadata_keys_save(prov_id):
    """Set or clear a provider's API key. Admin-only."""
    if not _is_admin_user():
        return make_response(jsonify({"error": "admin required"}), 403)
    spec = PROVIDER_KEY_REGISTRY.get(prov_id)
    if not spec:
        return make_response(jsonify({"error": "unknown provider"}), 404)
    body = request.get_json(silent=True) or {}
    value = (body.get("value") or "").strip()
    if spec.get("kind") == "email":
        # Empty means "clear"; anything non-empty must be a safe header value.
        normalized = normalize_contact_email(value)
        if value and not normalized:
            return make_response(jsonify({"error": "invalid email"}), 400)
        value = normalized
    try:
        setattr(config, spec["config"], value or None)
        config.save()
    except Exception as exc:
        log.error("Failed to save API key for %s: %s", prov_id, exc)
        return make_response(jsonify({"error": "save failed"}), 500)
    # Ask the same resolver the read path uses: clearing the admin field
    # while HARDCOVER_TOKEN is set leaves the provider working, so the badge
    # this response drives must not claim otherwise — fork #896.
    return make_response(jsonify({"id": prov_id,
                                  "configured": _provider_configured(spec)}))


@meta.route("/metadata/openlibrary/save-data", methods=["POST"])
@user_login_required
def metadata_openlibrary_save_data():
    """Turn archiving of Open Library data with books on or off. Admin-only."""
    if not _is_admin_user():
        return make_response(jsonify({"error": "admin required"}), 403)
    body = request.get_json(silent=True) or {}
    save_data = body.get("save_data")
    if not isinstance(save_data, bool):
        return make_response(jsonify({"error": "save_data must be a boolean"}), 400)
    try:
        config.config_openlibrary_save_data = save_data
        config.save()
    except Exception as exc:
        log.error("Failed to save Open Library data setting: %s", exc)
        return make_response(jsonify({"error": "save failed"}), 500)
    return make_response(jsonify({"save_data": save_data}))


@meta.route("/metadata/provider")
@user_login_required
def metadata_provider():
    active = current_user.view_settings.get("metadata", {})
    global_enabled = _get_global_provider_enabled_map()
    hierarchy = _get_provider_hierarchy()
    provider = list()
    # The order the settings page saved, as the search results use it (#1695).
    sort_key = _hierarchy_sort_key(hierarchy)
    for c in sorted(cl, key=lambda c: sort_key(c.__id__, c.__name__)):
        ac = metadata_provider_enabled(c.__id__, active)
        provider.append(
            {
                "name": c.__name__,
                "active": ac,
                "initial": ac,
                "id": c.__id__,
                # Global omission means available; best-effort defaults are a
                # per-user/ingest opt-in, not hidden from the SPA toggle list.
                "globally_enabled": bool(global_enabled.get(c.__id__, True)),
                "requires_ingest_opt_in": c.__id__ in ORDER_OPT_IN_METADATA_PROVIDERS,
                # What new books use while nobody has decided. The settings page
                # shows this, so saving it can't opt into a service unnoticed.
                "default_ingest_enabled": metadata_provider_enabled(c.__id__, {}, hierarchy),
            }
        )
    return make_response(jsonify(provider))


@meta.route("/metadata/provider", methods=["POST"])
@meta.route("/metadata/provider/<prov_name>", methods=["POST"])
@user_login_required
def metadata_change_active_provider(prov_name):
    new_state = request.get_json()
    active = current_user.view_settings.get("metadata", {})
    active[new_state["id"]] = new_state["value"]
    current_user.view_settings["metadata"] = active
    try:
        try:
            flag_modified(current_user, "view_settings")
        except AttributeError:
            pass
        ub.session.commit()
    except (InvalidRequestError, OperationalError):
        log.error("Invalid request received: {}".format(request))
        return "Invalid request", 400
    if "initial" in new_state and prov_name:
        data = []
        provider = next((c for c in cl if c.__id__ == prov_name), None)
        # Respect global disablement for preview search as well
        global_enabled = _get_global_provider_enabled_map()
        if provider is not None:
            selected = (provider.__id__ not in ORDER_OPT_IN_METADATA_PROVIDERS
                        or metadata_provider_enabled(provider.__id__, active))
            if selected and bool(global_enabled.get(provider.__id__, True)):
                try:
                    # parallel.run_blocking, not a bare call: this runs on the
                    # request greenlet and the provider blocks on its own
                    # socket reads, so calling it inline froze the whole app
                    # until that one provider answered (fork #1111). Same root
                    # cause as the fan-out above, reached through the
                    # per-provider preview instead of "Search metadata".
                    data = parallel.run_blocking(functools.partial(
                        copy_current_request_context(provider.search),
                        new_state.get("query", "")))
                except Exception as exc:
                    log.warning("Metadata provider %s failed: %s", provider.__class__.__name__, exc)
                    data = []
            else:
                data = []
        if not data:
            return make_response(jsonify([]))
        rules = _tag_rules()
        return make_response(jsonify([_result_for_browser(x, rules) for x in data if x]))
    return ""


def _tag_rules():
    """The clean-up rules for fetched tags (#2438), read once per search. None when off."""
    try:
        return value_map.incoming_rules("tags", calibre_db.session)
    except Exception:
        log.exception("Could not load the tag clean-up rules; showing tags as the sources sent them")
        return None


def _mark_library_tags(results) -> None:
    """Give each result the tags of its own that the library already has (#1403).

    They are spelled the library's way, so choosing one reuses that tag. A tag
    this user may not see isn't given away: it counts as new, like in the
    editor's suggestions.
    """
    if not any(result.get("tags") for result in results) or not current_user.role_edit():
        return
    try:
        names = [name for (name,) in calibre_db.session.query(db.Tags.name).filter(tags_filters())]
    except Exception:
        log.exception("Could not look up which fetched tags the library has")
        return
    by_key = {name.casefold(): name for name in names}
    for result in results:
        # Saving splits a tag at its commas, so each part is looked up.
        parts = (part.strip() for part in ",".join(result.get("tags") or []).split(","))
        result["library_tags"] = list(dict.fromkeys(
            by_key[part.casefold()] for part in parts if part.casefold() in by_key))


def _result_for_browser(record, tag_rules=None) -> dict:
    """A provider's record as JSON, safe to show in either editor.

    Its tags are already what the admin's clean-up rules make of them, so the
    editor offers what an automatic fetch would have written.

    Sources such as Open Library can be edited by anyone. A description may hold
    HTML, so it goes through the filter a saved description does, and a link
    that isn't a web address is dropped.
    """
    result = asdict(record)
    if result.get("description"):
        result["description"] = clean_string(str(result["description"]))
    if tag_rules is not None and result.get("tags"):
        result["tags"] = tag_rules.apply(result["tags"])[0]
    if not re.match(r"https?://", str(result.get("url") or ""), re.IGNORECASE):
        result["url"] = ""
    return result


def _classify_empty_provider(provider) -> tuple:
    """Decide why an enabled provider returned 0 results.

    Several providers fail silently (return [] without raising) when a
    required key is missing. We surface that to the UI as 'missing_key' so
    the user gets a "go set an API key" hint instead of a generic
    "no results" message.
    """
    pid = getattr(provider, "__id__", "")
    if pid == "hardcover":
        # Resolve like the provider itself (DB value or HARDCOVER_TOKEN env,
        # #743) — an env-supplied token must not trigger the missing-key hint.
        token = config.resolved_hardcover_token()
        if not token:
            return ("missing_key",
                    "Add a free Hardcover key under API keys to use this source.")
    return ("empty", "No results for this query")


def _classify_provider_failure(exc: Exception, provider=None) -> tuple:
    """Map a provider exception to a (status, message) UI hint pair.

    Returns one of:
      ("blocked",       "...")  – upstream is actively refusing us (403/503)
      ("rate_limited",  "...")  – we hit a quota (429)
      ("missing_key",   "...")  – provider needs an API key we don't have
      ("error",         "...")  – everything else

    ``provider`` is optional — cps/services/cover_picker.py defaults this
    callable to a one-arg lambda — and decides exactly one case: a 401/403 means
    "your key is wrong" only for a provider that takes a key. The best-effort
    scrapers have none to fix (Goodreads closed its API in 2020, which is why it
    is scraped at all), so for them the same status is the site refusing us, and
    a "go set an API key" hint sends the user after one that does not exist.
    PROVIDER_KEY_REGISTRY is the single source of truth for which take one.
    """
    if isinstance(exc, ProviderRefused):
        # The provider already knows what happened and what to do about it.
        return (exc.status, str(exc))
    text = str(exc) or exc.__class__.__name__
    pid = getattr(provider, "__id__", None)
    takes_key = pid is None or pid in PROVIDER_KEY_REGISTRY
    code = getattr(getattr(exc, "response", None), "status_code", None)
    if code is None and isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return ("error", "Could not reach this source. Try again shortly.")
    # HTTP error strings contain the request URL, including the search query.
    # Only use words from the error as hints when there is no HTTP status.
    lowered = text.lower() if code is None else ""

    def is_status(*codes: int) -> bool:
        # Prefer the real status code. str(HTTPError) carries the request URL,
        # and Goodreads book ids are plain integers — /book/show/4031234
        # contains "403" — so substring matching alone turned an ordinary 404
        # into a refusal (fork #303). Fall back to the text for non-HTTP
        # exceptions, which is all this had to work with before.
        if code is not None:
            return code in codes
        return any(str(c) in text for c in codes)

    if is_status(429) or "too many requests" in lowered or "quota" in lowered:
        return ("rate_limited",
                "Rate-limited by this source. Wait a minute and search again.")
    if is_status(503) or "service unavailable" in lowered:
        return ("blocked", "This source is temporarily unavailable. Try again shortly.")
    if is_status(401, 403) or "forbidden" in lowered or "unauthorized" in lowered:
        if takes_key:
            return ("missing_key", text if code is None else
                    "This source refused the request (HTTP %d). Check its API key." % code)
        return ("blocked",
                "This source refused the request, usually short-lived "
                "throttling. Wait a minute and search again.")
    if "token missing" in lowered or "api key" in lowered:
        return ("missing_key", text)
    if code is not None:
        return ("error", "This source returned HTTP %d. Try again shortly." % code)
    # A bare Python error means nothing to a reader; the caller logs it.
    return ("error", "This source sent an answer that could not be read. Try again later.")


@meta.route("/metadata/search", methods=["POST"])
@user_login_required
@search_trace.traced
def metadata_search():
    """Run all enabled providers in parallel and return a structured response.

    Response shape:
        {
          "results":   [ MetaRecord, ... ],   # flattened, dedup left to UI
          "providers": [
            { "id": "google",      "name": "Google",
              "status": "ok"|"empty"|"rate_limited"|"blocked"|"missing_key"|"error"|"disabled",
              "count":  <int>,
              "message": "<short, user-facing reason>",
              "duration_ms": <int> },
            ...
          ],
          "log": { "id": "<search ID>", "lines": ["<log line>", ...] }   # admins only
        }
    """
    form = request.form.to_dict()
    query = form.get("query")
    # What the library already knows about the book being edited. The edit pages
    # send these while the query is still the book's own title; once the user
    # types something else, only their words count (#3024).
    isbn = book_lookup.first_isbn(form.get("isbn")) or normalize_isbn(query)
    author = book_lookup.first_author(form.get("authors"))
    # A search from a book's edit page carries the book id. Queue the Open
    # Library search-data save for that book so the edition JSON + MARC records
    # are written as soon as the search succeeds, not only after the user
    # applies a result and saves the form. The search itself stays available to
    # every logged-in user; only an editor may start a job that writes into a
    # book's folder. Best-effort: the task skips books without a valid ISBN and
    # archives that are already complete.
    book_id = _parse_book_id(form.get("book_id"))
    if book_id is not None and _can_edit_books():
        from cps.services.openlibrary_save import queue_save_search_data
        queue_save_search_data(book_id)
    # Optional comma-separated provider allowlist. The editions drill-down asks
    # for one provider's own identifier syntax (`hardcover-id:<id>`); without
    # this every other enabled provider was handed that literal string, searched
    # for it, and came back empty — visible to users as "Goodreads finds
    # nothing" and, less visibly, as a pointless request to each of those sites
    # (fork #303). Absent or empty means every enabled provider, as before.
    only = {p for p in (form.get("providers") or "").split(",") if p.strip()}
    results: list = []
    provider_status: list = []
    active = current_user.view_settings.get("metadata", {})
    locale = get_locale()
    global_enabled = _get_global_provider_enabled_map()

    # Build the static "what each provider returned" structure first so the UI
    # can show a row even for providers we don't run (disabled per-user or
    # globally). This keeps modal copy stable across reload.
    runnable = {}
    for provider in cl:
        is_active = metadata_provider_enabled(provider.__id__, active)
        is_global = bool(global_enabled.get(provider.__id__, True))
        # A restricted run reports the others as "not asked", not as "disabled":
        # the user's own toggles are unchanged and the status row shouldn't
        # claim otherwise.
        if only and provider.__id__ not in only:
            provider_status.append({
                "id": provider.__id__,
                "name": provider.__name__,
                "status": "disabled",
                "count": 0,
                "message": "Not searched for this lookup",
                "duration_ms": 0,
            })
            continue
        if not is_active or not is_global:
            provider_status.append({
                "id": provider.__id__,
                "name": provider.__name__,
                "status": "disabled",
                "count": 0,
                "message": "Disabled" if is_active else "Off (per-user toggle)",
                "duration_ms": 0,
            })
            continue
        runnable[provider.__id__] = provider

    if not query or not runnable:
        return make_response(jsonify({"results": results, "providers": provider_status}))

    static_cover = url_for("static", filename="generic_cover.svg")
    title = None if normalize_isbn(query) else query
    exact_editions = set()

    # parallel.fan_out, not concurrent.futures: gevent runs unpatched, so a
    # stdlib as_completed() wait here blocks the hub and makes the whole app
    # unreachable until the slowest provider answers. Same root cause as the
    # cover picker's fork #954, reached through the "Search metadata" button.
    jobs = [
        (provider, functools.partial(
            search_trace.carry(copy_current_request_context(book_lookup.search)),
            provider, query, static_cover, locale, author, isbn))
        for provider in runnable.values()
    ]
    tag_rules = _tag_rules()
    for provider, result in parallel.fan_out(jobs, max_workers=5):
        # Stamped in the worker when this provider returned, not read here:
        # a consumer-side clock collapses a whole completion wave onto one
        # identical duration (fork #954).
        elapsed_ms = result.elapsed_ms
        if result.exception is not None:
            status, message = _classify_provider_failure(result.exception, provider)
            log.warning(
                "Metadata provider %s failed (%s) in %dms: %s",
                provider.__class__.__name__, status, elapsed_ms, result.exception,
            )
            provider_status.append({
                "id": provider.__id__,
                "name": provider.__name__,
                "status": status,
                "count": 0,
                "message": message,
                "duration_ms": elapsed_ms,
            })
            continue
        provider_results = result.value or []
        for record in provider_results:
            if record:
                results.append(_result_for_browser(record, tag_rules))
                if isbn and book_lookup.closeness(record, title, author, isbn) == book_lookup.EXACT_EDITION:
                    exact_editions.add(id(results[-1]))
        count = len(provider_results)
        status, message = ("ok", "") if count else _classify_empty_provider(provider)
        provider_status.append({
            "id": provider.__id__,
            "name": provider.__name__,
            "status": status,
            "count": count,
            "message": message,
            "duration_ms": elapsed_ms,
        })
    log.info("metadata search query=%r author=%r isbn=%r: %s", query, author, isbn, format_provider_summary(provider_status, len(results)))
    # Order provider rows by the configured hierarchy (fork #405) so the modal
    # presents providers in the order the user set — the same order the ingest
    # auto-fetch obeys — with alphabetical fallback for providers not listed.
    _hierarchy = _get_provider_hierarchy()
    _hkey = _hierarchy_sort_key(_hierarchy)
    provider_status.sort(key=lambda p: _hkey(p["id"], p["name"]))
    # Same ordering for the flattened results so the preferred provider's
    # matches lead; stable sort preserves each provider's internal order. The
    # exact edition comes before everything, whichever source has it.
    _rank = {pid: idx for idx, pid in enumerate(_hierarchy)}
    _big = len(_rank)
    results.sort(key=lambda r: (id(r) not in exact_editions,
                                _rank.get((r.get("source") or {}).get("id"), _big)))

    # Upgrade thumbnail-sized covers to high-DPI variants (Kobo Libra Color
    # etc.) by ISBN/title lookup against iTunes Search API. No-op when the
    # cover is already known to be high-res or no ISBN/title match exists.
    try:
        boost_covers(results)
    except Exception as exc:  # pragma: no cover - defensive: never break search
        log.warning("cover boost pass failed: %s", exc)

    _mark_library_tags(results)
    if not page_counts.editor_key(calibre_db):
        # Nowhere to save one, so the editors don't offer it (#2605).
        for result in results:
            result.pop("page_count", None)
    answer = {"results": results, "providers": provider_status}
    trace = search_trace.current()
    if trace and _is_admin_user():
        # The log itself is admin-only, so its lines are too.
        answer["log"] = {"id": trace.id, "lines": trace.lines()}
    return make_response(jsonify(answer))
