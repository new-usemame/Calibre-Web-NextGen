# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from functools import wraps
from types import SimpleNamespace

from sqlalchemy import inspect
from sqlalchemy.sql.expression import func
from .cw_login import login_required

from flask import request, g, make_response
from flask import session as flask_session
from flask_babel import gettext as _
from flask_httpauth import HTTPBasicAuth
from werkzeug.datastructures import Authorization
from werkzeug.security import check_password_hash

from . import lm, ub, config, logger, limiter, constants, services, rate_limits, cloudflare_access
from .services import app_passwords, sign_ins
from .ui_themes import config_theme_code
from .ui_font_preferences import seed_new_user_ui_font_defaults


log = logger.create()
auth = HTTPBasicAuth()


_OPDS_UNAUTHORIZED_ATOM = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<feed xmlns="http://www.w3.org/2005/Atom">\n'
    '  <id>opds-unauthorized</id>\n'
    '  <title>Unauthorized</title>\n'
    '</feed>\n'
)


@auth.error_handler
def _http_basic_auth_error(status=401):
    # Fork issue #224 follow-up. v4.0.92 added @opds.errorhandler(401)
    # but the blueprint pipeline never fired for the Basic-auth-rejected
    # case: requires_basic_auth_if_no_ano calls auth.auth_error_callback
    # directly, which (by default) returns a fully-formed HTML Response.
    # OPDS readers (Readest, KOReader, generic Atom clients) can't parse
    # HTML and either show "broken feed" or silently fail.
    #
    # Branch on request.path so /opds/* gets Atom XML + the OPDS realm,
    # while every other Basic-auth consumer (kosync, app-passwords) keeps
    # the historical HTML response with the generic realm.
    if status is None:
        status = 401
    if request.path == "/opds" or request.path.startswith("/opds/"):
        response = make_response(_OPDS_UNAUTHORIZED_ATOM, status)
        response.headers["Content-Type"] = "application/atom+xml; charset=utf-8"
        response.headers["WWW-Authenticate"] = 'Basic realm="OPDS"'
        return response
    response = make_response("Unauthorized Access", status)
    response.headers["WWW-Authenticate"] = 'Basic realm="Authentication Required"'
    return response


def _used(row):
    if row is None:
        return False
    app_passwords.note_use(row, session=ub.session)
    return True


def _verify_app_password_digest(user, password):
    """True when ``password`` is one of ``user``'s live app passwords, found by
    its digest: one indexed lookup, no slow hash, so sign-in tries it first.
    Stamps ``last_used_at`` (to the minute) on a match.

    See fork issue #95, ``notes/oauth-opds-app-passwords-DESIGN.md`` and
    ``cps/services/app_passwords.py``.
    """
    if not user or not password:
        return False
    return _used(app_passwords.find(user, password, session=ub.session))


def _verify_app_password_kosync_key(user, key):
    """True when ``key`` is the MD5 of one of ``user``'s live app passwords,
    which is what stock KOSync clients send."""
    return _used(app_passwords.find_by_kosync_key(user, key, session=ub.session))


def _verify_app_password_older(user, password):
    """True when ``password`` is one of ``user``'s live app passwords saved
    before digests existed. Costs a werkzeug hash per such row, so sign-in
    tries it after the account password; the match gets its digest and takes
    :func:`_verify_app_password_digest` from then on.
    """
    if not user or not password:
        return False
    return _used(app_passwords.find_older(user, password, session=ub.session))


def _verify_app_password(user, password):
    """True when ``password`` is any of ``user``'s live app passwords."""
    return (_verify_app_password_digest(user, password)
            or _verify_app_password_older(user, password))


def _email_taken(email):
    return ub.session.query(ub.User).filter(func.lower(ub.User.email) == email.lower()).first() is not None


def _auto_create_email(username, offered=None):
    """Pick the email for a user auto-created from proxy headers.

    Uses the username when it is an email address. Header-auth proxies such as
    Cloudflare Access, Authelia and authentik put the address in the username
    header. A separate Remote-Email style header is deliberately not used: the proxy
    does not always set it, so a client can send any value. Profile emails do not
    prove identity and are never used to select an account for proxy login.
    The username is skipped if it isn't a single valid address or another account
    already has it: User.email is unique, so a clash would fail the insert on every
    login attempt and the person could never get in. Falls back to a placeholder,
    <username>@localhost, with any @ in the username turned into a dot: a double-@
    fails valid_email() on the next profile save, and the user could never set a
    password.

    ``offered`` is an address a trusted caller already knows (an OIDC claim, an
    admin import). It is tried first, with the same checks; the reverse-proxy
    login never passes one.
    """
    from .helper import valid_email
    for candidate in ((offered or "").strip(), (username or "").strip()):
        if "@" not in candidate or "," in candidate:
            continue
        try:
            candidate = valid_email(candidate)
        except Exception:
            candidate = None
        if candidate and _email_taken(candidate):
            log.warning("Email %s already belongs to another account, not using it for new user '%s'",
                        candidate, username)
        elif candidate:
            return candidate
    return f"{username.replace('@', '.')}@localhost"


def _fresh_user(user):
    """The same User with its columns re-read from app.db, or None if the row is gone.

    The app.db session is long-lived, so a User loaded by an earlier request kept
    the values it had then. A password, role or account change written by another
    process (an admin script, a second worker) was not seen: after a browser visit
    a disabled reader could still download over OPDS, and a newly set password was
    refused while the old one still worked. The Basic-auth, reverse-proxy and
    signed-in-session lookups below go through this.
    """
    state = inspect(user, raiseerr=False)
    if state is None or not state.persistent or state.session is not ub.session:
        return user  # An unattached test stand-in has nothing to re-read.
    # Re-populate only this User, retaining its identity. Unlike refresh(), a
    # missing row returns None rather than raising InvalidRequestError, which
    # can also mean a broken session and must not return cached credentials.
    return (ub.session.query(ub.User)
            .populate_existing()
            .filter(ub.User.id == state.identity[0]).first())


def create_authenticated_user(username, email=None, auth_source="unknown"):
    """Create new user with default configuration settings for external authentication"""
    try:
        # Sanitize and validate username
        if not username:
            log.error("Cannot create user: username is None or empty")
            return None
            
        username = username.strip()
        if not username or len(username) < 1:
            log.error("Cannot create user: username is empty after stripping")
            return None
            
        if len(username) > 64:  # Reasonable username length limit
            log.error("Cannot create user: username too long (%d chars)", len(username))
            return None
            
        # Check for existing user to prevent duplicate creation
        existing_user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first()
        if existing_user:
            log.warning("User '%s' already exists, returning existing user", username)
            return existing_user
            
        email = _auto_create_email(username, email)

        # Create user with same defaults as OAuth users
        user = ub.User()
        user.name = username
        user.email = email
        user.password = ''  # No local password for external auth users
        
        # Apply default configuration settings (same pattern as OAuth and normal registration)
        user.role = config.config_default_role
        user.sidebar_view = config.config_default_show
        user.locale = config.config_default_locale
        user.default_language = config.config_default_language
        
        # Apply default restrictions and permissions
        user.allowed_tags = getattr(config, 'config_allowed_tags', '')
        user.denied_tags = getattr(config, 'config_denied_tags', '')
        user.allowed_column_value = getattr(config, 'config_allowed_column_value', '')
        user.denied_column_value = getattr(config, 'config_denied_column_value', '')
        
        # Seed the account with the instance default theme (Admin -> Theme).
        # This used to hardcode dark, from when light was deprecated; #845
        # brought six themes back, so honour whatever the admin configured.
        user.theme = config_theme_code(getattr(config, 'config_theme', None))
        seed_new_user_ui_font_defaults(user, config)
            
        # Match every other new account: send only selected shelves.
        user.kobo_only_shelves_sync = 1
        user.opds_only_shelves_sync = 0
        
        ub.session.add(user)
        ub.session.commit()
        log.info("Auto-created user '%s' from %s authentication", username, auth_source)
        return user
        
    except Exception as e:
        log.error("Failed to create authenticated user '%s': %s", username, e)
        ub.session.rollback()
        return None


def _verify_slower_credentials(user, username, password):
    """The account's directory or local password, then pre-digest app passwords.

    With no account yet, a directory sign-in may create one (OPDS/API access).
    Returns (user or None, wrong): wrong is True only when the checks said
    the password is wrong. It is False when the directory could not be
    asked, or accepted the password but the account could not be created.
    """
    if user:
        wrong = True
        if config.config_login_type == constants.LOGIN_LDAP and services.ldap:
            login_result, error = services.ldap.bind_user(user.name, password)
            if login_result:
                return user, True
            if error is not None:
                log.error(error)
                wrong = False
        else:
            if check_password_hash(str(user.password), password):
                return user, True
        # App passwords saved before digests existed cost a slow hash each,
        # so they come after the account password; each is slow only once.
        if _verify_app_password_older(user, password):
            return user, True
        return None, wrong

    # Handle new LDAP users (auto-creation for OPDS/API access)
    if config.config_login_type == constants.LOGIN_LDAP and services.ldap and getattr(config, 'config_ldap_auto_create_users', True):
        try:
            # Try LDAP authentication for new user
            login_result, error = services.ldap.bind_user(username, password)
            if login_result:
                # Authentication successful, get user details and create account
                ldap_user_details = services.ldap.get_object_details(username)
                if ldap_user_details:
                    from . import admin
                    create_result, error_msg = admin.ldap_import_create_user(username, ldap_user_details)
                    if create_result:
                        # Get the newly created user
                        user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first()
                        if user:
                            log.info("LDAP auto-created user for OPDS/API: '%s'", username)
                            return user, True

                log.warning("LDAP authentication succeeded but user creation failed for '%s'", username)
                return None, False
            elif error:
                log.debug("LDAP authentication failed for new user '%s': %s", username, error)
                return None, False
        except Exception as ex:
            log.error("LDAP auto-creation error for OPDS user '%s': %s", username, ex)
            return None, False
    return None, True


@auth.verify_password
def verify_password(username, password):
    # Issue #121: OPDS clients (Readest, etc.) commonly issue an
    # unauthenticated probe before sending credentials, which lands here as
    # ``verify_password("", "")`` and used to log a WARN per request — log
    # spam without any signal. Short-circuit cleanly: an empty username is
    # "no credentials submitted," not a login failure. The decorator
    # ``requires_basic_auth_if_no_ano`` will fall back to Guest if anonymous
    # browsing is enabled, otherwise return 401.
    if not username:
        return None
    user = _fresh_user(ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first())

    # Handle existing users
    if user:
        if user.name.lower() == "guest":
            if config.config_anonbrowse == 1:
                return user
        # OAuth users have no usable local password and cannot pass through
        # an OAuth redirect flow on OPDS / KOSync; LDAP users may prefer not
        # to expose their directory password to those clients. Try app
        # passwords first — see fork issue #95. This is the digest lookup:
        # no slow hash, and an app password never reaches LDAP as a bind.
        if _verify_app_password_digest(user, password):
            return user

    # Every slower check is a password guess. This client's new wrong
    # passwords for this account are counted, and too many are refused with
    # 429 before their password is looked at (rate_limits.BasicAuthPacing).
    # A right password clears the count.
    pacing = rate_limits.BasicAuthPacing(limiter, "opds")
    pacing.refuse_if_paced(username)
    if pacing.already_refused(username, password):
        return None
    user, wrong = _verify_slower_credentials(user, username, password)
    if user:
        pacing.succeeded(username)
        return user
    if not wrong:
        # The directory could not say, or said yes but the account could not
        # be created: remembering the password as wrong would refuse it once
        # the directory or the import works again.
        log.warning('OPDS Login for user "%s" could not be completed', username)
        return None
    pacing.failed(username, password)

    # Issue #121: only warn when a non-empty username actually failed to
    # authenticate. The empty-username probe case is filtered out at the
    # top of this function, so reaching here means real credentials were
    # rejected — that's worth a WARN. The previous code warned for the
    # probe too, spamming the logs on every OPDS catalogue fetch.
    ip_address = request.remote_addr
    log.warning('OPDS Login failed for user "%s" IP-address: %s', username, ip_address)
    return None


def _names_an_account(authorisation):
    """True when Basic credentials name an account other than Guest."""
    username = ((authorisation or {}).get("username") or "").strip()
    return bool(username) and username.lower() != "guest"


def requires_basic_auth_if_no_ano(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        authorisation = auth.get_auth()
        status = None
        user = None
        if not authorisation:
            user = load_device_user_from_reverse_proxy_header(request)
        # Issue #121: when anonymous browsing is enabled, the previous code
        # only substituted Guest when no auth header was present at all —
        # so a client sending credentials with an empty or wrong username
        # got a 401 instead of the Guest catalog it would have seen without
        # credentials. Anon-enabled deployments should behave the same
        # whether the client tries to authenticate or not: real creds win
        # if they validate, otherwise fall through to Guest.
        if config.config_anonbrowse == 1 and not authorisation:
            authorisation = Authorization(
                b"Basic", {'username': "Guest", 'password': ""})
        if not user:
            user = auth.authenticate(authorisation, "")
        # Issue #121 part 2: with anonymous browsing on, a request that named
        # no account (an empty-username probe such as Readest's) still gets
        # the Guest catalog. #2844: credentials that name an account and are
        # wrong get 401 instead, as KOSync answers and as the web sign-in
        # form does, so a client learns its password is wrong rather than
        # silently browsing as the guest. Unknown and known names get the
        # same 401, so the status reveals nothing about which accounts exist.
        if (user in (False, None) and config.config_anonbrowse == 1
                and not _names_an_account(authorisation)):
            guest_auth = Authorization(
                b"Basic", {'username': "Guest", 'password': ""})
            user = auth.authenticate(guest_auth, "")
        if user in (False, None):
            status = 401
        if status:
            try:
                return auth.auth_error_callback(status)
            except TypeError:
                return auth.auth_error_callback()
        g.flask_httpauth_user = user if user is not True \
            else auth.username if auth else None
        return auth.ensure_sync(f)(*args, **kwargs)
    return decorated


def login_required_if_no_ano(func):
    @wraps(func)
    def decorated_view(*args, **kwargs):
        # An /api/v1 write the API already authenticated by Basic (#2842) runs
        # as that user. Explicit credentials win over a proxy header, as they
        # do on OPDS (requires_basic_auth_if_no_ano).
        if g.get("api_basic_auth_user") is not None:
            return func(*args, **kwargs)
        # An /api/v1 request the API already authenticated by service token
        # (#548) signs in as nobody; the route checks the token's limits itself.
        if g.get("api_service_token") is not None:
            return func(*args, **kwargs)
        if config.config_allow_reverse_proxy_header_login:
            user = load_user_from_reverse_proxy_header(request)
            if user:
                g.flask_httpauth_user = user
                return func(*args, **kwargs)
            g.flask_httpauth_user = None
        if config.config_anonbrowse == 1:
            return func(*args, **kwargs)
        return login_required(func)(*args, **kwargs)

    return decorated_view


def user_login_required(func):
    @wraps(func)
    def decorated_view(*args, **kwargs):
        if config.config_allow_reverse_proxy_header_login:
            user = load_user_from_reverse_proxy_header(request)
            if user:
                g.flask_httpauth_user = user
                return func(*args, **kwargs)
            g.flask_httpauth_user = None
        return login_required(func)(*args, **kwargs)

    return decorated_view


# Set in a browser's signed session when it chose the password sign-in over the
# proxy's (#3289). It only ever switches the header login off: whoever holds it
# is signed out until they sign in some other way. The value is the proxy's
# account that made the choice, so it ends when the proxy names someone else.
LOCAL_SIGN_IN_KEY = "_cwng_local_sign_in"


PROXY_SIGN_IN_SETTINGS = (
    "config_allow_reverse_proxy_header_login", "config_reverse_proxy_only_sign_in",
    "config_reverse_proxy_login_header_name",
    "config_reverse_proxy_access_team_domain", "config_reverse_proxy_access_aud",
)


def proxy_sign_in_settings(**changes):
    """The header login's settings as stored, with ``changes`` on top."""
    stored = {name: getattr(config, name, None) for name in PROXY_SIGN_IN_SETTINGS}
    return {name: value.strip() if isinstance(value, str) else value or ""
            for name, value in {**stored, **changes}.items()}


def proxy_only_sign_in_problem(req, before, after):
    """Why the password sign-in can't be off with the settings ``after``, or None.

    It may go off, and the header's settings may change while it is off, only
    when this very request would then be signed in as an admin: otherwise a wrong
    header name leaves nobody able to come back and correct it (#3451)."""
    enabled, only, header, team_domain, audience = (after[name] for name in PROXY_SIGN_IN_SETTINGS)
    if not (enabled and only) or after == before:
        return None
    name = (req.headers.get(header) or "").strip() if header else ""
    if name and cloudflare_access.header_login_permitted(req, name, SimpleNamespace(
            config_reverse_proxy_access_team_domain=team_domain,
            config_reverse_proxy_access_aud=audience)):
        user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == name.lower()).first()
        if user and user.role_admin():
            return None
    return _("Password sign-in can only be off when your proxy signs this browser in as an admin. "
             "Nothing was saved.")


def reverse_proxy_username(req):
    """The account name the reverse proxy sent with this request, or None."""
    if not config.config_reverse_proxy_login_header_name:
        return None
    return (req.headers.get(config.config_reverse_proxy_login_header_name) or "").strip() or None


def _header_login_enabled():
    # Bootstrap and test configs may lack the setting; missing means off.
    return bool(getattr(config, "config_allow_reverse_proxy_header_login", False))


def local_sign_in_chosen():
    """Whether this browser chose the password sign-in. Ignored while there is no
    password form to offer, so nobody is left without a way in."""
    return bool(flask_session.get(LOCAL_SIGN_IN_KEY)) and not config.standard_login_disabled()


def end_local_sign_in_of_another_proxy_account(req):
    """On a shared browser, the next person the proxy names must not find the last
    one's password sign-in: end that session together with the choice."""
    chosen_by, name = flask_session.get(LOCAL_SIGN_IN_KEY), reverse_proxy_username(req)
    if chosen_by and name and name.lower() != chosen_by:
        from .logout import cleanup_local_logout
        cleanup_local_logout()


def can_choose_local_sign_in():
    """Whether the proxy signed this request in and the password form is on offer."""
    return bool(_header_login_enabled()
                and g.get("flask_httpauth_user") is not None
                and g.get("api_basic_auth_user") is None
                and not config.standard_login_disabled())


def proxy_account_to_return_to():
    """The proxy's account name, for a browser that chose the password sign-in."""
    if _header_login_enabled() and local_sign_in_chosen():
        return reverse_proxy_username(request)
    return None


def keep_admin_signed_in_locally():
    """Called after header login was switched on or changed. The proxy's account
    takes over from the next request; when it isn't an admin, the admin who saved
    would lose these pages. Keep this browser on its own sign-in instead and
    return the proxy's account name."""
    if (not _header_login_enabled() or config.standard_login_disabled()
            or g.get("flask_httpauth_user") is not None or flask_session.get(LOCAL_SIGN_IN_KEY)):
        return None
    name = reverse_proxy_username(request)
    if not name:
        return None
    user = ub.session.query(ub.User).filter(func.lower(ub.User.name) == name.lower()).first()
    if user.role_admin() if user else not config.config_reverse_proxy_auto_create_users:
        return None  # an admin, or a name nobody will be signed in as
    flask_session[LOCAL_SIGN_IN_KEY] = name.lower()
    return name


def load_user_from_reverse_proxy_header(req):
    """Load user from reverse proxy header, optionally creating new users"""
    end_local_sign_in_of_another_proxy_account(req)
    rp_header_username = reverse_proxy_username(req)
    if not rp_header_username or local_sign_in_chosen():
        return None

    if not cloudflare_access.header_login_permitted(req, rp_header_username, config):
        return None

    # Look for existing user first
    user = _fresh_user(ub.session.query(ub.User).filter(func.lower(ub.User.name) == rp_header_username.lower()).first())
    if user:
        rate_limits.clear_current_limits(limiter)
        log.debug("Reverse proxy authentication: found existing user '%s'", user.name)
        return user

    # If user not found and auto-creation is enabled, create new user
    if getattr(config, 'config_reverse_proxy_auto_create_users', False):
        # Profile emails are editable without ownership verification, so only a
        # username match may select an existing account. Separate email headers
        # may be client-controlled and must not populate the new account either.
        log.info("Reverse proxy authentication: attempting to create user '%s'", rp_header_username)

        user = create_authenticated_user(rp_header_username, auth_source="reverse proxy")
        if user:
            rate_limits.clear_current_limits(limiter)
            log.info("Reverse proxy authentication: successfully created user '%s'", user.name)
            return user
        else:
            log.error("Reverse proxy authentication: failed to create user '%s'", rp_header_username)
    else:
        log.debug("Reverse proxy authentication: user '%s' not found, auto-creation disabled", rp_header_username)
    
    return None


def load_device_user_from_reverse_proxy_header(req):
    """The header login on the addresses e-readers use (OPDS and KOReader sync).

    A proxy often lets these through unchecked, because a device can't use its
    sign-in page. The header then comes from whoever is calling, so it counts
    only when it is signed or the administrator says the proxy checks here too.
    """
    if not config.config_allow_reverse_proxy_header_login:
        return None
    if (cloudflare_access.verifies_header(config)
            or getattr(config, "config_reverse_proxy_header_for_devices", False)):
        return load_user_from_reverse_proxy_header(req)
    if reverse_proxy_username(req) and not req.authorization:
        log.warning("Not signing in by the proxy's header at %s: it asks for a password. If your proxy "
                    "checks who calls this address, switch on 'Accept the header for OPDS and KOReader too' "
                    "in Basic Configuration.", req.path.split("/")[1])
    return None


@lm.user_loader
def load_user(user_id, random, session_key):
    try:
        # Handle potential invalid user_id
        if not user_id:
            return None
        user = _fresh_user(ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first())
        if not user:
            return None
            
        entry = None
        if session_key:
            entry = ub.session.query(ub.User_Sessions).filter(ub.User_Sessions.random == random,
                                                              ub.User_Sessions.session_key == session_key).first()
            if not entry or entry.user_id != user.id:
                return None
        elif random:
            entry = ub.session.query(ub.User_Sessions).filter(ub.User_Sessions.random == random).first()
            if not entry or entry.user_id != user.id:
                return None
        if entry is not None:
            sign_ins.note_use(entry)
        return user
    except (ValueError, TypeError) as e:
        log.error("Invalid user_id in load_user: %s", e)
        return None
