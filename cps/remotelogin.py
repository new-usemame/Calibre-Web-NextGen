# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""The magic link: a signed-in browser lets a new one in.

``/remote/login``      the classic waiting page of the new browser
``/ajax/verify_token`` its poll (the new interface polls ``/api/v1/auth/magic-link/poll``)
``/verify``            type the code the new browser shows
``/verify/<code>``     what its link and QR code open: who is asking. Only the
                       form on that page answers, by POST.
"""

from functools import wraps
from urllib.parse import urlencode

from flask import (Blueprint, abort, current_app, flash, jsonify, make_response, redirect,
                   render_template, request, url_for)
from flask_babel import get_locale, gettext as _

from . import config, limiter, logger, ub
from .cw_login import current_user, login_user
from .render_template import render_title_template
from .services import browser_sign_in, sign_ins
from .services.koreader_pairing import (PairingError, display_user_code, find_waiting,
                                        normalize_user_code, same_network)
from .usermanagement import user_login_required

try:
    from flask_limiter import RateLimitExceeded
except ImportError:  # flask_limiter is optional outside the container
    class RateLimitExceeded(Exception):
        pass


remotelogin = Blueprint('remotelogin', __name__)
log = logger.create()


def remote_login_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        if config.config_remote_login:
            return f(*args, **kwargs)
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify({'status': 'error', 'message': 'Forbidden'}), 403
        abort(403)

    return inner


def verify_link(user_code):
    """The address the new browser shows. It carries the code, no secret."""
    return url_for('remotelogin.verify_token', code=user_code, _external=True)


def qr_data_url(link):
    """A QR code of ``link`` as a data: URL, or "" when it can't be drawn."""
    try:
        import qrcode
        from base64 import b64encode
        from io import BytesIO
        qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_H,
                           box_size=5, border=4)
        qr.add_data(link)
        qr.make(fit=True)
        buffer = BytesIO()
        qr.make_image().save(buffer, format='jpeg')
        return "data:image/jpeg;base64, %s" % b64encode(buffer.getvalue()).decode()
    except Exception:
        return ""


@remotelogin.route('/remote/login')
@remote_login_required
def remote_login():
    try:
        started = browser_sign_in.start(request.headers.get('User-Agent'), request.remote_addr)
    except browser_sign_in.TooManyWaiting:
        flash(_("Too many sign-ins are waiting on this network. Try again in ten minutes."),
              category="error")
        return redirect(url_for('web.login'))
    link = verify_link(started.user_code)
    return render_title_template('remote_login.html', title=_("Login"), page="remotelogin",
                                 token=started.device_code, verify_url=link,
                                 pair_url=url_for('spa.pair_shortcut', _external=True),
                                 user_code=display_user_code(started.user_code),
                                 qrcode_url=qr_data_url(link))


def _user_key():
    return "browser-sign-in:%s" % getattr(current_user, "id", "")


def _was_a_wrong_code(response):
    """Only codes nothing waits with count towards the limit on tries."""
    return response.status_code == 404


def _page(status=200, **context):
    """The confirmation page. The same in both interfaces, so it stands alone."""
    response = make_response(render_template(
        'remote_login_confirm.html', locale=str(get_locale() or 'en'),
        title=config.config_calibre_web_title, account=current_user.name, **context), status)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    # Nobody else's page may put these buttons in a frame.
    response.headers['X-Frame-Options'] = 'DENY'
    return response


def _too_many_tries():
    if limiter is None:
        return False
    try:
        limiter.check()
    except RateLimitExceeded:
        return True
    except Exception as ex:  # a broken limiter store fails open, logged
        log.error("Rate limiter backend error: %s", ex)
    return False


def _koreader_waits(code):
    from .progress_syncing.settings import is_koreader_sync_enabled
    if not is_koreader_sync_enabled():
        return False
    try:
        return find_waiting(code) is not None
    except PairingError:
        return False


@remotelogin.route('/verify', methods=['GET'])
@remotelogin.route('/verify/<code>', methods=['GET', 'POST'])
@remote_login_required
@user_login_required
@limiter.limit("60/hour", key_func=_user_key, deduct_when=_was_a_wrong_code)
@limiter.limit("10/minute", key_func=_user_key, deduct_when=_was_a_wrong_code)
def verify_token(code=None):
    if not current_user.is_authenticated or current_user.is_anonymous:
        return current_app.login_manager.unauthorized()
    code = code or request.args.get('code')
    if not code:
        return _page(state='enter')
    if _too_many_tries():
        return _page(429, state='enter', error=_("Too many attempts. Wait a minute and try again."))
    waiting = browser_sign_in.find_waiting(code)
    if waiting is None:
        if request.method == 'GET' and _koreader_waits(code):
            from .spa import spa_shell_url
            return redirect("%saccount/devices?%s" % (spa_shell_url(), urlencode(
                {"pair": "1", "code": normalize_user_code(code)})))
        return _page(404, state='enter', error=_(
            "Nothing is waiting with this code. Check it, or get a new code on the other device."))

    # The account shown is the account that answers: if another tab signed in
    # as someone else in the meantime, ask again.
    answer = request.form.get('answer') if request.form.get('account') == str(current_user.id) else None
    if request.method == 'POST' and answer in ('approve', 'deny'):
        approve = answer == 'approve'
        if not browser_sign_in.decide(code, current_user.id, approve=approve):
            return _page(409, state='enter', error=_("This code has already been approved or declined."))
        if approve:
            sign_ins.let_in_from_here()
        log.info("Magic link: %s %s a new browser", current_user.name,
                 "let in" if approve else "turned away")
        return _page(state='approved' if approve else 'denied')
    return _page(state='ask', code=waiting.user_code, shown_code=display_user_code(waiting.user_code),
                 browser=waiting.browser, system=waiting.system, address=waiting.requester_ip,
                 elsewhere=same_network(waiting.requester_ip, request.remote_addr) is False,
                 account_id=current_user.id)


@remotelogin.route('/ajax/verify_token', methods=['POST'])
@remote_login_required
def token_verified():
    state, user = browser_sign_in.poll(request.form.get('token'))
    if state == 'success':
        sign_ins.by(sign_ins.LINK)
        login_user(user)
        flash(_("Success! You are now logged in as: %(nickname)s", nickname=user.name), category="success")
        return jsonify({'status': 'success'})
    if state == 'not_verified':
        return jsonify({'status': 'not_verified'})
    return jsonify({'status': 'error', 'message': {
        'denied': _("The other device declined this sign-in."),
        'expired': _("Token has expired"),
    }.get(state, _("Token not found"))})
