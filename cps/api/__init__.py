# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned JSON API for the NextGen SPA frontend. See notes/FRONTEND-REBUILD-DESIGN.md."""
import os
import traceback
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request, g
from werkzeug.exceptions import HTTPException

from .. import logger, config, csrf
from ..cw_login import current_user
from ..usermanagement import auth as basic_auth, load_user_from_reverse_proxy_header
from ..services import service_tokens

log = logger.create()

api_v1 = Blueprint("api_v1", __name__, url_prefix="/api/v1")

# Endpoints reachable without an authenticated session. Everything else under
# /api/v1 requires auth (or anonymous-browse mode). auth_me/auth_logout handle
# the unauthenticated case gracefully themselves, so they're allowed through too.
_PUBLIC_ENDPOINTS = {
    "api_v1.health",
    "api_v1.auth_csrf",
    "api_v1.auth_login",
    "api_v1.auth_me",
    "api_v1.auth_logout",
    "api_v1.auth_config",
    "api_v1.auth_register",
    "api_v1.auth_forgot",
    # Magic-link (remote) login is for the logged-out device by definition — the
    # endpoints self-gate on config_remote_login and consume a one-time token.
    "api_v1.auth_magic_link_start",
    "api_v1.auth_magic_link_poll",
    "api_v1.i18n_catalog",
}


# Methods that cannot change state. Browsers also omit Origin on a same-origin
# GET, so checking these would reject ordinary reads.
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

def _parse_trusted_origins(raw):
    """Split a comma-separated CWNG_TRUSTED_ORIGINS value, dropping blanks."""
    return tuple(o.strip() for o in (raw or "").split(",") if o.strip())


# Optional escape hatch for a reverse proxy that rewrites Host and sends no
# X-Forwarded-Host, where request.host_url is the internal name and would not
# match the origin the browser actually used. Comma-separated, e.g.
# CWNG_TRUSTED_ORIGINS=https://books.example.com,https://books.lan:8443
# Unset by default — nothing is required to make a normal deployment work.
_EXTRA_TRUSTED_ORIGINS = _parse_trusted_origins(os.environ.get("CWNG_TRUSTED_ORIGINS"))


def _origin_key(value):
    """(scheme, host) for `value`, or None when it states no usable origin.

    Comparing structured parts rather than raw strings is what keeps
    `cwng.local.evil.example` from matching `cwng.local`, and what makes userinfo
    (`http://cwng.local@evil.example` -> host `evil.example`) resolve to the real
    host rather than the one it is dressed up as.

    The port is deliberately NOT compared. A reverse proxy very commonly forwards
    `X-Forwarded-Host: books.example.com` with the port stripped while the browser
    states `Origin: https://books.example.com:8443`; comparing ports would 403 every
    write for that entirely ordinary deployment. This does relax the check: the port is
    genuinely part of a browser's origin, so what is enforced here is deliberately
    "same host" rather than exact same-origin. The trade is worth it — an attacker who
    can serve content on another port of the operator's own hostname is already past a
    bigger boundary than this hook, while a port-stripping proxy is common enough that
    comparing ports would break real installs. (Ignoring the port also sidesteps `port or default` coercing an
    explicit `:0` to the scheme default.)
    """
    try:
        parts = urlsplit(value)
        parts.port                  # raises on a malformed port, e.g. ":notaport"
    except ValueError:
        return None
    if not parts.scheme or not parts.hostname:
        return None
    return (parts.scheme.lower(), parts.hostname.lower())


@api_v1.before_request
def _require_api_auth():
    """Gate the whole API surface, returning JSON 401 (never an HTML 302) when
    unauthenticated. Mirrors usermanagement.login_required_if_no_ano so behaviour
    matches the rest of the app (reverse-proxy header login -> anon-browse ->
    session), but an SPA fetch gets a clean 401 it can act on instead of a redirect
    to the HTML login page (which would surface as a JSON parse error on session
    expiry). The per-route @login_required_if_no_ano decorators remain as
    defence-in-depth and per-route documentation."""
    token = _bearer_service_token()
    if token is not None:
        return _authenticate_service_token(token)
    if request.endpoint in service_tokens.ENDPOINT_SCOPES:
        denied = _session_auth_gate()
        if denied is None:
            _protect_session_write()
        return denied
    if request.endpoint in _PUBLIC_ENDPOINTS:
        if request.endpoint in _BASIC_AUTH_READ_ENDPOINTS and _native_basic_read():
            return _authenticate_basic_read()
        return None
    if request.endpoint in _BASIC_AUTH_WRITE_ENDPOINTS:
        if _sent_basic_credentials():
            return _authenticate_basic_write()
        denied = _session_auth_gate()
        if denied is None:
            _protect_session_write()
        return denied
    if request.endpoint in _BASIC_AUTH_READ_ENDPOINTS and _native_basic_read():
        return _authenticate_basic_read()
    return _session_auth_gate()


def _bearer_service_token():
    """The service token (#548) this request sends as a Bearer credential, or None.

    Only a value with our prefix counts. A reverse proxy in front of the app can
    forward its own Bearer header on every browser request; that one is not
    ours, so the request goes the session way as it always did."""
    scheme, _, value = (request.headers.get("Authorization") or "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    value = value.strip()
    return value if service_tokens.is_service_token(value) else None


def _authenticate_service_token(cleartext):
    """Run the request under a service token, or refuse it.

    A token signs in as nobody: it may call only the endpoints its scopes
    cover (service_tokens.ENDPOINT_SCOPES), and anywhere else it gets a 403
    rather than falling back to a session cookie or anonymous browsing the
    same client might also have. It needs no CSRF token for the same reason
    an app password's Basic write needs none: a cross-site page cannot set an
    Authorization header without a CORS preflight this app never answers."""
    row = service_tokens.find(cleartext)
    g.service_token_row = row
    if row is None:
        service_tokens.note(g, "unknown or revoked token")
        response = jsonify({"error": {"code": "unauthorized",
                                      "message": "Invalid or revoked service token"}})
        response.headers["WWW-Authenticate"] = 'Bearer realm="Calibre-Web NextGen API"'
        return response, 401
    if not service_tokens.allows(row, request.endpoint):
        service_tokens.note(g, "outside its scopes")
        return jsonify({"error": {"code": "forbidden",
                                  "message": "This token can't be used for this request"}}), 403
    service_tokens.note_use(row)
    g.api_service_token = row
    return None


def _session_auth_gate():
    """None when the caller may proceed by session, proxy header or anonymous
    browsing; otherwise the JSON 401."""
    if config.config_allow_reverse_proxy_header_login:
        user = load_user_from_reverse_proxy_header(request)
        if user:
            g.flask_httpauth_user = user
            return None
        g.flask_httpauth_user = None
    if config.config_anonbrowse == 1:
        return None
    if current_user.is_authenticated:
        return None
    return jsonify({"error": {"code": "unauthorized",
                              "message": "Authentication required"}}), 401


# #2842: a native client that holds an app password (the credential OPDS and
# KOSync already take over HTTP Basic) may make these writes without a browser
# session. They are exempt from the global CSRFProtect hook below; the token is
# checked again in _protect_session_write for every request that did not send
# Basic credentials, so a cookie session still needs it. A Basic request has no
# token to carry, and needs none: a cross-site page cannot set an Authorization
# header without a CORS preflight this app never answers, and a browser that
# replays cached Basic credentials on a cross-site form post also sends Origin,
# which _reject_cross_site_mutation refuses for another host. That check ignores
# the port, so a page on another port of this same hostname is not refused by it;
# it would also need the browser to hold this user's own credentials for this
# host. Filled in after the route imports.
_BASIC_AUTH_WRITE_ENDPOINTS = frozenset()

# #2844: the header the new UI sends on its own /api/v1 fetches, so a browser
# replaying a proxy's Basic login is told apart from a native client over plain
# HTTP too. Mirrored in frontend/src/lib/api.ts.
WEB_CLIENT_HEADER = "X-CWNG-Client"

# #2844: the library reads a native client makes with the same app password,
# plus /auth/me so its connection test learns who it signed in as. An allow-list,
# not every read: an app password is a credential for a reader app, and must not
# open account settings, app-password or device-token listings, or admin pages.
# Filled in after the route imports.
_BASIC_AUTH_READ_ENDPOINTS = frozenset()


def _sent_basic_credentials():
    """True for a native client's Basic request: Basic credentials and no CSRF token.

    A request that carries a token is a browser session's write, even when the
    browser also replays Basic credentials for a proxy's own auth layer in front
    of this app; that credential is the proxy's, not an app password, so it goes
    the session way and keeps needing the token."""
    authorization = request.authorization
    if authorization is None or (authorization.type or "").lower() != "basic":
        return False
    header_names = current_app.config.get("WTF_CSRF_HEADERS", ["X-CSRFToken", "X-CSRF-Token"])
    if any(request.headers.get(name) for name in header_names):
        return False
    return not request.form.get(current_app.config.get("WTF_CSRF_FIELD_NAME", "csrf_token"))


def _native_basic_read():
    """True for a native client's read that sent HTTP Basic credentials (#2844).

    Only reads, and only on _BASIC_AUTH_READ_ENDPOINTS: writes go through _sent_basic_credentials and the allow-list.
    A browser's fetch is left on the session path, so nothing changes for the
    new UI: behind a reverse proxy with its own Basic login a browser replays the
    proxy's credentials on each request, which are usually no CWNG account.
    Refusing those would sign out every anonymous visitor on that setup, and
    honouring a match would keep a browser signed in after it logs out. The new
    UI marks its own fetches with X-CWNG-Client (a browser sends Sec-Fetch-Site
    only to a secure origin, so plain HTTP behind such a proxy has no Fetch
    Metadata); Sec-Fetch-Site still counts for any other browser fetch. A request
    that already has a signed-in session keeps it for the same reason."""
    if request.method not in _SAFE_METHODS:
        return False
    authorization = request.authorization
    if authorization is None or (authorization.type or "").lower() != "basic":
        return False
    if request.headers.get(WEB_CLIENT_HEADER) or request.headers.get("Sec-Fetch-Site"):
        return False
    return not current_user.is_authenticated


def _authenticate_basic_read():
    """Read as the Basic user, or answer the JSON 401 when the credentials are wrong.

    Credentials that name no account (an empty username, or Guest) are a probe,
    as on OPDS: they get whatever the session path gives an anonymous caller, the
    guest view under anonymous browsing and the 401 otherwise. Credentials that
    name an account and are wrong get the 401 even under anonymous browsing, so
    a client's connection test fails instead of browsing as the guest."""
    username = ((request.authorization or {}).get("username") or "").strip()
    if not username or username.lower() == "guest":
        return _session_auth_gate()
    return _authenticate_basic_write()


def _authenticate_basic_write():
    """Run the request as the Basic user, or refuse it with a JSON 401.

    Credentials that were sent and are wrong are refused outright: never answered
    as the guest under anonymous browsing, and never replaced by a session cookie
    the same client also holds, so a client learns its app password is wrong
    instead of seeing a write land on another account or nowhere. Guest
    credentials cannot write either. verify_password applies the usual sign-in
    pacing, so guessing here costs the same as guessing on OPDS."""
    user = basic_auth.authenticate(request.authorization, "")
    if not user or user is True or (user.name or "").lower() == "guest":
        response = jsonify({"error": {"code": "unauthorized",
                                      "message": "Authentication required"}})
        response.headers["WWW-Authenticate"] = 'Basic realm="Authentication Required"'
        return response, 401
    g.flask_httpauth_user = user
    g.api_basic_auth_user = user
    return None


def _protect_session_write():
    """Apply the CSRF check the global hook skipped for an allow-listed endpoint
    reached without Basic credentials, with the same switches it obeys."""
    if csrf is None or current_app.extensions.get("csrf") is not csrf:
        return      # no CSRFProtect, or another instance that never exempted these
    app_config = current_app.config
    if not app_config.get("WTF_CSRF_ENABLED", True) \
            or not app_config.get("WTF_CSRF_CHECK_DEFAULT", True):
        return
    if request.method not in app_config.get("WTF_CSRF_METHODS",
                                            {"POST", "PUT", "PATCH", "DELETE"}):
        return
    csrf.protect()


@api_v1.before_request
def _reject_cross_site_mutation():
    """Reject a state-changing /api/v1 request that says it came from another site.

    The CSRF token is enforced separately by the global CSRFProtect middleware; this
    is the Origin layer underneath it (#1370). Flask-WTF's own referer check is
    disabled here (WTF_CSRF_SSL_STRICT=False in cps/__init__.py), so before this hook
    a request bearing a valid token plus `Origin: https://evil.example` was accepted
    and performed the write.

    Deliberately "verify only if stated": a browser cannot suppress Origin on a
    cross-site mutation, so this closes the browser CSRF vector in full, while curl
    and native clients that send no such header keep working — they carry no ambient
    credentials, so they were never the vector. `Origin: null` (sandboxed iframe) is
    a stated-but-unusable origin and is refused rather than waved through.

    Registered AFTER _require_api_auth on purpose. Flask runs blueprint before_request
    handlers in registration order until one returns non-None, and the auth gate
    returns None both for an authenticated caller and for _PUBLIC_ENDPOINTS — so this
    still covers a cross-site `POST /api/v1/auth/login` (login-CSRF) while an
    unauthenticated request to a protected route keeps the API's documented JSON 401
    instead of being answered 403. Running first would also have made the hook an
    oracle: varying Origin on an unauthenticated request would return 403 for an
    untrusted origin and 401 for a trusted one, disclosing which origins are trusted.

    Host comparison uses request.host_url, which ProxyFix has already rewritten from
    X-Forwarded-Host/Proto. A same-host HTTPS origin also passes when host_url is
    HTTP: TLS may have terminated upstream of the trusted hop (#2180). The reverse
    direction remains rejected: an HTTP caller against an HTTPS expected origin is
    a downgrade, not this TLS-termination shape. Ports remain deliberately ignored. The
    setup it cannot infer is a proxy that rewrites Host and forwards no
    X-Forwarded-Host (or sends only the standardised `Forwarded:` header, which
    neither ProxyFix nor ReverseProxied consumes) — there request.host_url is the
    internal name, and those operators name their public origin in
    CWNG_TRUSTED_ORIGINS. Erring towards accepting is deliberate: a false rejection
    breaks every write for a legitimate user and cannot be retracted once released,
    while the vector this closes is already covered by the CSRF token and a
    SameSite=Lax session cookie.
    """
    if request.method in _SAFE_METHODS:
        return None
    stated = request.headers.get("Origin") or request.headers.get("Referer")
    if not stated:
        return None
    stated_key = _origin_key(stated)
    if stated_key is None:
        accepted = False        # stated but unusable ("null", malformed) — never our SPA
    else:
        expected_key = _origin_key(request.host_url)
        accepted = (
            stated_key == expected_key
            or (stated_key[0] == "https" and expected_key == ("http", stated_key[1]))
            or any(stated_key == _origin_key(extra) for extra in _EXTRA_TRUSTED_ORIGINS)
        )
    if accepted:
        return None
    # Bounded: the value is attacker-controlled and this runs before the per-route
    # rate limits, so an unbounded %r would let a caller size our log lines.
    log.warning("Rejected cross-site %s %.128s (stated origin %.128r, expected %.128r). "
                "Check TRUSTED_PROXY_COUNT for your proxy hops and TRUSTED_PROXY_NETWORKS "
                "for where it connects from; if the proxy rewrites Host, "
                "set CWNG_TRUSTED_ORIGINS to the public origin.",
                request.method, request.path, stated, request.host_url)
    return jsonify({"error": {"code": "cross_site_request",
                              "message": "Cross-site request rejected"}}), 403


@api_v1.errorhandler(HTTPException)
def handle_http_exception(exc):
    """Return JSON instead of HTML for all HTTPExceptions raised inside the API blueprint."""
    return jsonify({"error": {"code": exc.name.lower().replace(" ", "_"),
                              "message": exc.description}}), exc.code


@api_v1.errorhandler(Exception)
def handle_generic_exception(exc):
    """Return a JSON 500 and log the full traceback; never silently swallow."""
    log.error("Unhandled exception in api_v1: %s", traceback.format_exc())
    return jsonify({"error": {"code": "internal_server_error",
                              "message": "An unexpected error occurred"}}), 500


@api_v1.route("/health")
def health():
    return jsonify({"status": "ok", "api": "v1"})


@api_v1.after_request
def _log_service_token_request(response):
    """Log every /api/v1 request that sent a service token (#548), one line each.

    Runs for refusals too, including a write the global CSRF hook stopped
    before the API gate ever saw the token. Successes are INFO, everything
    else WARN, so an admin can spot a leaked or misbehaving token."""
    cleartext = _bearer_service_token()
    if cleartext is None:
        return response
    if "service_token_row" in g:
        row = g.service_token_row
    else:   # refused before _require_api_auth ran
        row = service_tokens.find(cleartext)
        if row is not None and not service_tokens.allows(row, request.endpoint):
            service_tokens.note(g, "outside its scopes")
    who = ("service token '%s'" % row.label) if row is not None else "service token (unknown or revoked)"
    notes = list(g.get("service_token_notes") or [])
    if response.status_code >= 400 and response.is_json:
        error = (response.get_json(silent=True) or {}).get("error") or {}
        if isinstance(error, dict) and error.get("code"):
            notes.append(str(error["code"]))
    detail = (" (%s)" % "; ".join(notes)) if notes else ""
    emit = log.info if response.status_code < 400 else log.warning
    emit("%s: %s %.128s -> %d%s", service_tokens.one_line(who), request.method,
         service_tokens.one_line(request.path), response.status_code,
         service_tokens.one_line(detail))
    return response


# Route modules attach their views to api_v1 on import; import LAST so api_v1 exists.
@api_v1.after_request
def _private_book_projections(response):
    if request.endpoint in {'api_v1.list_books', 'api_v1.book_detail',
                            'api_v1.list_global_library', 'api_v1.advanced_search',
                            'api_v1.shelf_detail', 'api_v1.magic_shelf_books'}:
        response.headers['Cache-Control'] = 'private, no-store'
        response.vary.add('Cookie')
        response.vary.add('Authorization')
    return response


from . import auth     # noqa: E402,F401
from . import i18n     # noqa: E402,F401
from . import books    # noqa: E402,F401
from . import actions  # noqa: E402,F401
from . import browse   # noqa: E402,F401
from . import shelves  # noqa: E402,F401
from . import search   # noqa: E402,F401
from . import account  # noqa: E402,F401
from . import reader   # noqa: E402,F401
from . import reader_fonts  # noqa: E402,F401
from . import cover_flags  # noqa: E402,F401
from . import moved_files  # noqa: E402,F401
from . import book_reviews  # noqa: E402,F401
from . import book_ratings  # noqa: E402,F401
from . import ingest_folder_labels  # noqa: E402,F401
from . import ingest_results  # noqa: E402,F401
from . import edit     # noqa: E402,F401
from . import upload   # noqa: E402,F401
from . import admin    # noqa: E402,F401
from . import info     # noqa: E402,F401
from . import duplicates  # noqa: E402,F401
from . import magicshelves  # noqa: E402,F401
from . import columns  # noqa: E402,F401
from . import cc_values  # noqa: E402,F401
from . import comic     # noqa: E402,F401
from . import admin_security  # noqa: E402,F401
from . import admin_server  # noqa: E402,F401
from . import admin_automation  # noqa: E402,F401
from . import admin_display  # noqa: E402,F401
from . import admin_user  # noqa: E402,F401
from . import admin_logs  # noqa: E402,F401
from . import admin_library_location  # noqa: E402,F401
from . import admin_tools  # noqa: E402,F401
from . import admin_backup  # noqa: E402,F401
from . import admin_statistics  # noqa: E402,F401
from . import admin_broadcast  # noqa: E402,F401
from . import admin_hardcover  # noqa: E402,F401
from . import library_rules  # noqa: E402,F401
from . import notices   # noqa: E402,F401
from . import kobo_two_way  # noqa: E402,F401
from . import kobo_pairing  # noqa: E402,F401
from . import koreader_devices  # noqa: E402,F401
from . import acquisition  # noqa: E402,F401
from . import new_from_authors  # noqa: E402,F401
from . import discover_source  # noqa: E402,F401

from . import device_sleep_screen  # noqa: E402,F401
from . import value_maps  # noqa: E402,F401
from . import admin_libraries  # noqa: E402,F401
from . import admin_service_tokens  # noqa: E402,F401
from . import annotations  # noqa: E402,F401
from . import highlights  # noqa: E402,F401
from . import page_bookmarks  # noqa: E402,F401
from . import reading_year  # noqa: E402,F401
from . import notifications  # noqa: E402,F401
from . import dictionary  # noqa: E402,F401

# #2842 part 2: convert_format lets a reader app ask for a format the book lacks
# (an EPUB of an AZW3-only book); it keeps its own edit-role check, so an app
# password can do no more than its owner's session. tasks_list lets the app
# follow the task_id it gets back; render_task_status scopes rows to the caller.
_BASIC_AUTH_WRITE_VIEWS = (books.set_book_read_status, books.toggle_book_read,
                           actions.toggle_book_archived, edit.convert_format)
_BASIC_AUTH_WRITE_ENDPOINTS = frozenset(api_v1.name + "." + view.__name__
                                        for view in _BASIC_AUTH_WRITE_VIEWS)
_BASIC_AUTH_READ_VIEWS = (auth.auth_me, books.list_books, books.book_detail,
                          books.list_global_library, browse.list_authors,
                          browse.list_series, browse.list_tags, browse.tag_tree,
                          browse.list_publishers, browse.list_languages,
                          browse.list_ratings, browse.list_formats,
                          shelves.list_shelves, shelves.shelf_detail,
                          shelves.book_shelf_membership, info.tasks_list,
                          annotations.export_annotations)
_BASIC_AUTH_READ_ENDPOINTS = frozenset(api_v1.name + "." + view.__name__
                                       for view in _BASIC_AUTH_READ_VIEWS)
# #548: the endpoints a service token may call. Exempt from the global
# CSRFProtect hook like the Basic writes above; _require_api_auth checks the
# CSRF token again for every request that did not send a service token.
_SERVICE_TOKEN_VIEWS = tuple(getattr(admin, endpoint.split(".", 1)[1])
                             for endpoint in service_tokens.ENDPOINT_SCOPES)
if csrf is not None:
    for _view in _BASIC_AUTH_WRITE_VIEWS + _SERVICE_TOKEN_VIEWS:
        csrf.exempt(_view)
