# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Serves the SPA shell at /app. Opt-OUT via env CWNG_SPA (default: enabled)."""
import json
import os
import re
from html import escape as html_escape
from urllib.parse import parse_qsl, urlencode, urlsplit
from flask import (
    Blueprint,
    request,
    Response,
    abort,
    current_app,
    jsonify,
    redirect,
    send_from_directory,
    url_for,
    has_request_context,
    session as flask_session,
)
from werkzeug.datastructures import MIMEAccept
from werkzeug.http import parse_accept_header

from . import logger, constants, config
from .cw_login.signals import user_loaded_from_cookie, user_logged_in
from .render_template import _style_safe_css

try:
    from flask_wtf.csrf import generate_csrf
except ImportError:
    generate_csrf = None

log = logger.create()

spa = Blueprint("spa", __name__)

_SPA_DIR = os.path.join(os.path.dirname(__file__), "static", "app")

# An explicit empty value ("CWNG_SPA=") is treated as opt-out too — an operator
# blanking the var clearly means "off". UNSET (env absent) keeps the default-on.
_DISABLE_VALUES = ("", "0", "false", "no", "off")


def _spa_enabled():
    """SPA availability — OPT-OUT (enabled by default).

    The new UI is the default browser surface. Set CWNG_SPA to a falsey value
    (empty/0/false/no/off) to keep every route on the classic UI."""
    value = os.environ.get("CWNG_SPA")
    if value is None:  # env absent → default ON
        return True
    return value.strip().lower() not in _DISABLE_VALUES


def _spa_bundle_present():
    """The compiled SPA must actually be on disk; a source checkout that never ran
    the Vite build has no bundle, so the nudge would lead to a 404."""
    return os.path.isfile(os.path.join(_SPA_DIR, "index.html"))


def spa_available():
    """The SPA is available to THIS request: the opt-out env is on AND the built
    bundle is on disk. The single source of truth the classic nav affordance,
    the SPA shell guard, and the classic-index preference redirect all gate on — the context
    processor exposes the same value to templates as ``cwng_spa_enabled``."""
    return _spa_enabled() and _spa_bundle_present()


@spa.app_context_processor
def _inject_spa_flag():
    """Expose to ALL Jinja templates whether the new SPA is available (so the
    legacy layout shows its return-to-SPA affordance only when /app will actually
    load) plus the running version used by the feedback popup.
    app_context_processor = app-wide, not just this blueprint."""
    return {
        "cwng_spa_enabled": spa_available(),
        "cwng_app_version": constants.INSTALLED_VERSION,
        # A callable defers request.script_root lookup until a request-backed
        # template actually renders; app-context-only callers can still inspect
        # this context processor without manufacturing a request.
        "cwng_spa_choice_url": spa_shell_choice_url,
    }


# A reverse-proxy mount prefix is a URL path: leading-slash segments of
# unreserved URL chars. Anything else (quotes, angle brackets, spaces) is
# rejected to "" so a spoofed X-Forwarded-Prefix / X-Script-Name header can't
# break out of the injected <script> string or the asset-URL rewrite below.
# \Z (not $) so a trailing newline can't sneak past the end anchor.
_SAFE_PREFIX_RE = re.compile(r"^(/[A-Za-z0-9._~-]+)+\Z")


def mount_prefix():
    """The reverse-proxy path prefix the app is mounted under (e.g. ``/cwa``),
    or ``""`` at the domain root. Sourced from ``request.script_root`` — set by
    ReverseProxied (X-Script-Name) / ProxyFix (X-Forwarded-Prefix) upstream, the
    same value ``url_for`` already uses to build prefixed links for the classic
    UI. Sanitized so it's safe to reflect into HTML/JS."""
    prefix = (request.script_root or "").rstrip("/")
    if prefix and (not _SAFE_PREFIX_RE.match(prefix) or ".." in prefix):
        log.warning("Ignoring unexpected script_root/prefix %r for SPA shell", prefix)
        return ""
    return prefix


# Browser UI selection (#739/#908). ``cwng_prefer_spa`` is retained only for
# downgrade compatibility with older releases that used the opt-in scheme.
# Classic is a transient escape hatch stored in Flask's signed session; it is
# never a per-user setting and never changes OPDS/Kobo/API/device routes.
CLASSIC_SESSION_KEY = "_cwng_classic_session"
PREFER_SPA_COOKIE = "cwng_prefer_spa"
# Migration-only name. Never read this as a preference: the after-app hook below
# actively expires the old year-long cookie wherever it is encountered.
PREFER_CLASSIC_COOKIE = "cwng_prefer_classic"
_UI_PREFERENCE_MAX_AGE = 60 * 60 * 24 * 365  # one year
_SPA_CHOICE_PARAM = "cwng_switch"
_SPA_CHOICE_VALUE = "spa"


def mount_cookie_path():
    """The ``Path`` for a cookie that belongs to this app: its (sanitised) mount
    prefix (request.script_root), or '/' at the domain root. Two CWNG instances
    on different subpaths of one host must not share a cookie, and the path must
    match between set and delete or the browser keeps both — so both go through
    here. Mirrors how Flask scopes the session cookie (which also follows
    SCRIPT_NAME)."""
    return mount_prefix() or "/"


def prefer_spa_cookie_path():
    """Scope the preference cookie to the app's mount prefix (see
    ``mount_cookie_path``)."""
    return mount_cookie_path()


def stamp_prefer_spa_cookie(resp):
    """Set the 'user prefers the SPA' cookie on a response (used when the SPA
    shell is served). ``httponly=False`` so the SPA runtime can read it; Secure
    and SameSite mirror the session cookie so they share transport guarantees."""
    resp.set_cookie(
        PREFER_SPA_COOKIE,
        value="1",
        max_age=_UI_PREFERENCE_MAX_AGE,
        path=prefer_spa_cookie_path(),
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE", False)),
        samesite=current_app.config.get("SESSION_COOKIE_SAMESITE", "Lax"),
        httponly=False,
    )
    return resp


def clear_prefer_spa_cookie(resp):
    """Delete the 'user prefers the SPA' cookie — used when the user returns to
    the classic UI from the SPA. Same path the set used, else the browser keeps
    both."""
    resp.delete_cookie(PREFER_SPA_COOKIE, path=prefer_spa_cookie_path())
    return resp


def prefer_classic_for_session():
    """Keep preference-routed browser pages on Classic for this browser session.

    Do not change ``session.permanent`` here. Flask-Login owns that state for
    remembered logins, and changing it underneath strong session protection can
    invalidate the authenticated session and delete the remember cookie. A
    browser-session restart is detected through the remember-cookie load signal
    below, which clears this escape hatch without touching login bookkeeping.
    """
    flask_session[CLASSIC_SESSION_KEY] = True


def clear_prefer_classic_session():
    """Return preference-routed browser pages to their always-SPA default."""
    flask_session.pop(CLASSIC_SESSION_KEY, None)


def clear_legacy_prefer_classic_cookie(resp):
    """Expire the obsolete persistent Classic cookie without ever honoring it."""
    cookie_path = prefer_spa_cookie_path()
    resp.delete_cookie(PREFER_CLASSIC_COOKIE, path=cookie_path)
    # A deployment moved from the domain root to a reverse-proxy subpath still
    # receives its old Path=/ cookie. Expire both paths in that migration shape;
    # browsers do not expose a received cookie's Path back in the Cookie header.
    if cookie_path != "/":
        resp.delete_cookie(PREFER_CLASSIC_COOKIE, path="/")
    return resp


@spa.after_app_request
def migrate_legacy_prefer_classic_cookie(resp):
    """Delete the old year-long opt-out on the next response that sees it."""
    if PREFER_CLASSIC_COOKIE in request.cookies:
        clear_legacy_prefer_classic_cookie(resp)
    return resp


@user_logged_in.connect
@user_loaded_from_cookie.connect
def clear_classic_escape_hatch_after_auth(_sender, **_extra):
    """Every login or remember-cookie restoration starts on the new UI.

    A no-JS login may therefore make one additional capability-detection pass:
    login -> `/` -> `/app` -> the shell's fixed feedback marker -> Classic.
    That chain terminates because the marker re-enables Classic for the session;
    clearing here still guarantees that a normal JavaScript browser enters SPA.
    Remember-cookie restoration is the explicit new-browser-session boundary for
    remembered users; it clears only the UI flag and leaves Flask-Login's session
    permanence and remember-token bookkeeping untouched.
    """
    if has_request_context():
        clear_prefer_classic_session()


def classic_index_redirects_to_spa():
    """Should the classic web index ('/') bounce to the SPA shell? True only when
    the SPA is available, this is NOT the SPA's own 'back to classic' marker
    (``cwng_feedback``), the browser has not opted into Classic, and the client
    is an HTML document navigation (not an API/OPDS machine client). Web index only — never
    books_list, authors, OPDS, Kobo, API, or login (#739 design)."""
    if request.args.get("cwng_feedback"):
        return False
    return preferred_spa_html_request()


def preferred_spa_html_request():
    """Whether this browser should use the SPA for an HTML surface.

    Unlike :func:`classic_index_redirects_to_spa`, this has no route-specific
    ``cwng_feedback`` exception, so it can also route the anonymous login page.
    The destination remains the app-owned SPA shell; callers must never redirect
    directly to a user-controlled ``next`` value.
    """
    if not spa_available():
        return False
    if flask_session.get(CLASSIC_SESSION_KEY):
        return False
    return _browser_document_html_request()


def classic_fallback_requested_from_next(next_url):
    """Whether ``next`` is the exact no-JS Classic fallback emitted by us.

    On login-required instances, the feedback index is intercepted by the auth
    decorator before it can mark the Classic session. Flask-Login then nests
    that fixed feedback URL in ``/login?next=...``. Recognize only the local,
    prefix-scoped marker so the login route can finish the no-JS handoff instead
    of routing back to the SPA and forming a cycle. This never redirects to
    ``next``; it only selects the Classic login response.
    """
    if not next_url:
        return False
    try:
        candidate = urlsplit(next_url)
    except ValueError:
        return False
    if candidate.scheme or candidate.netloc or candidate.fragment:
        return False
    expected_path = mount_prefix() + "/"
    if candidate.path != expected_path:
        return False
    return parse_qsl(candidate.query, keep_blank_values=True) == [
        ("cwng_feedback", "newui")]


def _browser_document_html_request():
    """Return True only for an explicit browser-style HTML document request.

    Werkzeug's ``accept_html`` treats a wildcard as HTML. That was safe while a
    redirect also required an opt-in cookie, but default-SPA routing would turn
    ordinary curl/wget/Kobo ``Accept: */*`` requests into HTML redirects. Require
    an actual ``text/html`` media range with q>0. Fetch Metadata is optional for
    older browsers, but when present it must describe a top-level navigation.
    """
    raw_accept = request.headers.get("Accept", "")
    accepted = parse_accept_header(raw_accept, MIMEAccept)
    if not any(
        mimetype.lower() == "text/html" and quality > 0
        for mimetype, quality in accepted
    ):
        return False

    fetch_dest = request.headers.get("Sec-Fetch-Dest")
    if fetch_dest and fetch_dest.lower() != "document":
        return False
    fetch_mode = request.headers.get("Sec-Fetch-Mode")
    if fetch_mode and fetch_mode.lower() != "navigate":
        return False
    return True


def spa_shell_url():
    """Return the local, prefix-aware URL for the SPA shell.

    ``url_for`` includes ``request.script_root`` verbatim.  That value normally
    comes from a trusted reverse proxy, but a malformed forwarded prefix such as
    ``//evil.example`` would turn a redirect into a scheme-relative off-site
    destination.  Reuse the same strict prefix sanitizer that protects the SPA
    shell's asset and API URLs, then append the fixed app-owned route.
    """
    return f"{mount_prefix()}/app/"


def spa_shell_choice_url():
    """Prefix-safe URL for the explicit Classic -> SPA navigation control.

    The path comes from :func:`spa_shell_url`, so it shares the strict #571
    mount-prefix sanitizer. The query is fixed server-owned data, never copied
    from a request value.
    """
    return "%s?%s" % (
        spa_shell_url(),
        urlencode({_SPA_CHOICE_PARAM: _SPA_CHOICE_VALUE}),
    )


def _explicit_spa_choice_requested(path):
    """True only for the exact marker on the base SPA shell route.

    Requiring an empty routed path prevents a marker copied onto a content deep
    link from becoming preference-mutating. Requiring the sole query pair keeps
    unrelated application query strings non-mutating too.
    """
    return not path and list(request.args.lists()) == [
        (_SPA_CHOICE_PARAM, [_SPA_CHOICE_VALUE])]


def _inline_script_json(value):
    """JSON for an inline script without an HTML ``</script>`` breakout."""
    return (
        json.dumps(value)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _csrf_meta_tag():
    """The session's Flask-WTF token as ``<meta name="csrf-token">``.

    Browser navigations of ``/login``, ``/`` and other Classic pages now land on
    this shell, which had no token in it. Third-party clients that sign in the
    way Classic always allowed (GET the page, scrape the token, POST the form)
    then fail with "CSRF token not found": Calibre Web Companion 2.3.1, the
    current F-Droid build, does exactly this. ``meta[name="csrf-token"]`` is the
    conventional place such clients look, and it is the same token
    ``/api/v1/auth/csrf`` already returns to any caller. Emitted only when the
    app actually enforces Flask-WTF CSRF; the token is per session, so there
    is none to give outside a request.
    """
    if (generate_csrf is None or not has_request_context()
            or "csrf" not in current_app.extensions):
        return ""
    return '<meta name="csrf-token" content="%s">' % html_escape(
        generate_csrf(), quote=True)


_DEFAULT_APP_NAME = "Calibre-Web NextGen"


def _app_names():
    """(full name, home-screen name) of the installed app: the instance title."""
    name = (getattr(config, "config_calibre_web_title", None) or "").strip() or _DEFAULT_APP_NAME
    # Phones cut a label off after about 12 characters.
    return name, "CW NextGen" if name == _DEFAULT_APP_NAME else name


@spa.route("/app/manifest.webmanifest")
def web_app_manifest():
    """What a browser needs to install the web app (#2950).

    Installing needs no service worker. The one there is belongs to the books a
    reader keeps on a device (kept_books_worker).
    """
    if not spa_available():
        abort(404)
    prefix = mount_prefix()
    name, short_name = _app_names()
    icons = [(192, "any", "app-icon-192"), (512, "any", "app-icon-512"),
             (512, "maskable", "app-icon-maskable-512")]
    resp = jsonify({
        "id": prefix + "/app/",
        "name": name,
        "short_name": short_name,
        "start_url": prefix + "/app/",
        # The whole site, so the classic pages and readers stay in the window.
        "scope": prefix + "/",
        "display": "standalone",
        "background_color": "#141c24",
        "theme_color": "#141c24",
        "icons": [{"src": "%s/static/img/%s.png" % (prefix, stem), "type": "image/png",
                   "sizes": "%dx%d" % (size, size), "purpose": purpose}
                  for size, purpose, stem in icons],
    })
    resp.mimetype = "application/manifest+json"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@spa.route("/app/kept-books-worker.js")
def kept_books_worker():
    """The service worker behind "Keep on this device".

    Served from here and not from /static, because a worker only reaches pages
    below its own address. A server without this route answers 404, which makes
    the browser drop the worker.
    """
    if not spa_available():
        abort(404)
    resp = send_from_directory(os.path.join(os.path.dirname(__file__), "static", "js"), "kept-books-worker.js",
                               mimetype="text/javascript")
    resp.headers["Service-Worker-Allowed"] = mount_prefix() + "/app"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@spa.route("/app/kept-books-files.json")
def kept_books_files():
    """Every file of the new interface, for a device that keeps it for later."""
    if not spa_available():
        abort(404)
    prefix = mount_prefix()
    files = sorted(
        "%s/static/app/%s" % (prefix, os.path.relpath(os.path.join(folder, name), _SPA_DIR).replace(os.sep, "/"))
        for folder, _folders, names in os.walk(_SPA_DIR) for name in names if name != "index.html")
    resp = jsonify({"files": files})
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _render_shell(index_path, prefix):
    """Serve the built index.html adapted to the current mount prefix.

    The Vite build hardcodes root-absolute asset URLs (``/static/app/…``); behind
    a reverse-proxy subpath those 404 (the reporter's white page, #571). Rewrite
    them to ``<prefix>/static/app/…`` and expose the prefix to the SPA runtime via
    ``window.__CWNG_PREFIX__`` so its API calls, router base and resource URLs are
    prefixed too. Browsers with JavaScript disabled, or without module-script
    support, are returned to the prefix-aware Classic feedback route rather
    than being stranded on the shell's empty root element."""
    with open(index_path, "r", encoding="utf-8") as fh:
        html = fh.read()
    escaped_prefix = html_escape(prefix, quote=True)
    if prefix:
        html = html.replace(
            "/static/app/", escaped_prefix + "/static/app/")
    # Inject, into <head>:
    #  * the favicon (#574 — the Vite shell ships none, so the new UI had a blank
    #    tab icon); reuse the app's existing /static/favicon.ico, prefix-aware.
    #  * self-healing Classic fallbacks for JavaScript-disabled and pre-module
    #    browsers. Modern module-capable browsers ignore both branches.
    #  * the mount prefix (even "") so the SPA reads an authoritative value rather
    #    than guessing from the URL. Inline-script JSON additionally escapes HTML
    #    delimiters because JSON string quoting alone does not neutralize </script>.
    #  * the running version, so the SPA can name its own build. The classic UI
    #    has always had this via the ``cwng_app_version`` context processor; the
    #    SPA had no way to learn it, which meant the single most useful field in
    #    a bug report was the one field the reporter had to look up by hand.
    #    Deliberately NOT sourced from /api/about: that endpoint gates its
    #    version map behind role_admin() (#1287) because it exposes the kernel
    #    build, the Python build and every dependency version — a CVE
    #    fingerprint. This is only our own release tag, which identifies our
    #    build rather than the user, and is what the classic feedback popup
    #    already shows to every user regardless of role.
    static = prefix + "/static"
    classic_fallback = prefix + "/?cwng_feedback=newui"
    escaped_static = html_escape(static, quote=True)
    escaped_classic_fallback = html_escape(classic_fallback, quote=True)
    inject = (
        '<link rel="icon" href="%s/favicon.ico">'
        '<link rel="apple-touch-icon" sizes="180x180" href="%s/img/apple-touch-icon.png">'
        # use-credentials: a login proxy in front of the server would otherwise
        # answer the manifest request, which browsers send without cookies.
        '<link rel="manifest" href="%s" crossorigin="use-credentials">'
        '<meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-title" content="%s">'
        '<noscript><meta http-equiv="refresh" content="0;url=%s"></noscript>'
        '<script nomodule>window.location.replace(%s);</script>'
        '<script>window.__CWNG_PREFIX__=%s;window.__CWNG_VERSION__=%s;</script>'
    ) % (
        escaped_static,
        escaped_static,
        html_escape(prefix + "/app/manifest.webmanifest", quote=True),
        html_escape(_app_names()[1], quote=True),
        escaped_classic_fallback,
        _inline_script_json(classic_fallback),
        _inline_script_json(prefix),
        _inline_script_json(constants.INSTALLED_VERSION),
    )
    inject += _csrf_meta_tag()
    custom_css = _style_safe_css(getattr(config, "config_custom_css", ""))
    if custom_css:
        inject += f'<style id="cwng-custom-css">{custom_css}</style>'
    html = html.replace("</head>", inject + "</head>", 1)
    resp = Response(html, mimetype="text/html")
    # The shell NAMES the content-addressed bundle files, which are served
    # `immutable` for a year (web.add_static_asset_cache_headers) and are deleted
    # by the next Vite build (emptyOutDir). A shell served without cache
    # directives is heuristically cacheable, so a browser could keep asking for
    # an asset filename that no longer exists — a white page after an upgrade.
    # `no-cache` still allows a stored copy, it just requires revalidation, which
    # is exactly the freshness the pointer document needs.
    #
    # Scope, precisely: this keeps a NEWLY LOADED shell from naming deleted
    # bundles. It cannot help a tab that is already running, which may still try
    # to lazy-import a chunk the next build removed; that needs a deploy that
    # retains one previous asset generation, which is a separate change.
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@spa.route("/app")
@spa.route("/app/")
@spa.route("/app/<path:path>")
def spa_shell(path=""):
    if not _spa_enabled():
        abort(404)
    index_path = os.path.join(_SPA_DIR, "index.html")
    if not os.path.isfile(index_path):
        log.warning("SPA shell requested but build artifact not found: %s — run the Vite build "
                    "or set CWNG_SPA=0 to suppress this warning", index_path)
        abort(404)
    if _explicit_spa_choice_requested(path):
        # Consume the preference-mutating marker once, then land on the clean
        # shell URL. Refreshes, bookmarks, and shared SPA URLs are therefore
        # ordinary non-mutating navigations. The fixed redirect target shares
        # the same sanitized mount-prefix path as the marked URL.
        resp = redirect(spa_shell_url())
        clear_prefer_classic_session()
        stamp_prefer_spa_cookie(resp)
        return resp

    resp = _render_shell(index_path, mount_prefix())
    # Every shell load retains the downgrade-compatible SPA cookie. An ordinary
    # deep link is not preference-mutating; only the marked Classic control above
    # clears the session escape hatch.
    stamp_prefer_spa_cookie(resp)
    return resp


@spa.route("/pair")
def pair_shortcut():
    """``<server>/pair``: the short address a KOReader device shows for pairing.

    Lands on the web app's e-readers page with the code box open, and filled in
    when the QR code carried the code. A visitor who is not signed in (often
    the phone that scanned the code) goes through the sign-in page, which
    returns to ``next`` afterwards, so the code survives the sign-in. Only a
    well-formed code is passed on, so nothing typed into this URL reaches the
    page unchecked.
    """
    from .cw_login import current_user
    from .services.koreader_pairing import normalize_user_code
    query = {"pair": "1"}
    code = normalize_user_code(request.args.get("code", ""))
    if code:
        query["code"] = code
    elif config.config_remote_login:
        # A new browser shows a code to type too (the magic link). That page
        # takes either kind and passes an e-reader's code on to the e-readers
        # page. Only an e-reader's QR code carries its code here.
        return redirect(url_for("remotelogin.verify_token"))
    target = "%saccount/devices?%s" % (spa_shell_url(), urlencode(query))
    if not current_user.is_authenticated or current_user.is_anonymous:
        return redirect("%slogin?%s" % (spa_shell_url(), urlencode({"next": target})))
    return redirect(target)
