# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
from copy import copy
import re
import json
import ipaddress
import operator
import sys
import string
import requests
from datetime import datetime, timedelta
from datetime import time as datetime_time
from functools import wraps
from urllib.parse import urlparse
import shutil  # noqa: F401 -- test/extension monkeypatch compatibility
import subprocess
import tempfile
from types import SimpleNamespace

from flask import Blueprint, current_app, flash, redirect, url_for, abort, request, make_response, send_from_directory, g, Response, jsonify
from markupsafe import Markup, escape
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from .cw_login import current_user
from flask_babel import gettext as _, lazy_gettext as N_
from flask_babel import get_locale, format_time, format_timedelta, LazyString
from sqlalchemy import and_
from sqlalchemy.orm.attributes import flag_modified
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError, OperationalError, InvalidRequestError, SQLAlchemyError
from sqlalchemy.sql.expression import func, or_, text

from .unicode_collation import locale_sort_key
from . import constants, converter, logger, helper, services, cli_param, apply_https_runtime_config
from . import oauth_config, user_account_data, user_book_data
from . import db, calibre_db, ub, web_server, config, updater_thread, gdriveutils, \
    kobo_sync_status, schedule
from .helper import check_valid_domain, send_test_mail, reset_password, generate_password_hash, check_email, \
    valid_email, check_username, send_broadcast_email
from .embed_helper import get_calibre_binarypath
from .gdriveutils import is_gdrive_ready, gdrive_support
from .render_template import render_title_template, get_sidebar_config, get_custom_column_visibility_options
from .custom_column_visibility import load_browsable_columns, save_cc_visibility
from .services import file_lock, page_counts, sign_ins
from .services.worker import WorkerThread
from .services.opds_filename import validate_template as validate_opds_filename_template
from .services.mail_filename import validate_mail_filename_template
from .services.kobo_import import (
    KoboContentDatabaseError,
    KoboUploadError,
    MAX_KOBO_DATABASE_UPLOAD_BYTES,
    ParsedKoboBook,
    parse_kobo_device_books,
    temporary_kobo_database,
)
from .services.kobo_reconcile import (
    build_reconciliation_preview,
    scan_from_candidates,
)
from .services import cover_flag_repair
from .services.calibre_db_lock import metadata_db_write_lock
from .services.sidebar_links import validate_links_text
from .services.support_policy import validate_support_settings
from .usermanagement import (
    keep_admin_signed_in_locally, proxy_only_sign_in_problem, proxy_sign_in_settings, user_login_required,
)
from .ui_themes import config_theme_code
from .ui_font_preferences import seed_new_user_ui_font_defaults, validate_default_font_updates
from .cw_babel import (get_available_locale,
                       get_user_locale_language, sanitize_locale_for_write)
from . import debug_info
from . import content_server
from .string_helper import strip_whitespaces
from .sqlite_utils import copy_sqlite_database
from .custom_column_sort import load_eligible_columns, persist_configured_columns
from . import cc_sidecar
from .services.restriction_columns import (
    BOOL_CHOICES,
    RESTRICTION_DATATYPES,
    bool_tokens_valid,
    normalize_bool_token,
)

log = logger.create()

feature_support = {
    'ldap': bool(services.ldap),
    'goodreads': bool(services.goodreads_support),
    'kobo': bool(services.kobo),
    'hardcover' : bool(services.hardcover),
    'updater': constants.UPDATER_AVAILABLE,
    'gmail': bool(services.gmail),
    'scheduler': schedule.use_APScheduler,
    'gdrive': gdrive_support
}

try:
    import rarfile  # noqa: F401  # pylint: disable=unused-import

    feature_support['rar'] = True
except (ImportError, SyntaxError):
    feature_support['rar'] = False

try:
    from . import oauth_bb

    feature_support['oauth'] = True
except ImportError as err:
    log.debug('Cannot import Flask-Dance, login with Oauth will not work: %s', err)
    feature_support['oauth'] = False
    # Create a mock oauth_bb module with empty lists for when OAuth is not available
    class MockOAuth:
        oauthblueprints = []
        oauth_check = {}
    oauth_bb = MockOAuth()

admi = Blueprint('admin', __name__)


def _selected_generic_oauth_default_role(to_save):
    role = 0
    for key, role_flag in oauth_config.ADMIN_DEFAULT_ROLE_BITS.items():
        if f"config_generic_oauth_default_{key}_role" in to_save:
            role |= role_flag
    return constants.new_account_roles(role)


def _stored_generic_oauth_default_role(provider_id):
    # The OAuth blueprint holds the role currently used for sign-in. Admin
    # settings can be saved again before the next restart, so read the row.
    return ub.session.query(ub.OAuthProvider.oauth_default_role).filter_by(id=provider_id).scalar()


def admin_required(f):
    """
    Checks if current_user.role == 1
    """

    @wraps(f)
    def inner(*args, **kwargs):
        if current_user.role_admin():
            return f(*args, **kwargs)
        abort(403)

    return inner


@admi.before_app_request
def before_request():
    # Theme enforcement (must be FIRST). The light/default theme is fully
    # deprecated; caliBlur (dark) is the only supported theme. Force it before
    # any other work in this handler: the unguarded config reads and the DB
    # autoconfig/recovery block below can raise, and two @app.before_request
    # handlers in cps/__init__.py run before this one. If any of them fails the
    # theme would otherwise stay unset, and templates ({% if g.current_theme == 1 %})
    # silently fall back to the deprecated default theme on the rendered (error)
    # page. That gap is how default-theme-only display bugs (e.g. #320's
    # oversized shelf-reorder covers) reached users. Single source of truth.
    g.current_theme = 1
    # Safety net: if not configured but metadata.db now exists at default location, auto-set without redirect loop
    if not config.db_configured:
        try:
            detected_dir = constants.detected_calibre_library_dir()
            if (not config.config_calibre_dir or not os.path.isfile(os.path.join(config.config_calibre_dir, 'metadata.db'))) \
                    and detected_dir:
                config.config_calibre_dir = detected_dir
                log.info('[autoconfig] Late-detected calibre library at %s; updating config and rebuilding db session', config.config_calibre_dir)
                try:
                    config.save()
                except Exception as e:
                    log.error('Failed to save late autoconfig: %s', e)
                # Re-run calibre db setup so subsequent handlers see a configured DB
                from . import db as _db, cli_param as _cli_param
                _db.CalibreDB.update_config(config)
                _db.CalibreDB.setup_db(config.config_calibre_dir, _cli_param.settings_path)
        except Exception as e:
            log.error('Autoconfig safety net error: %s', e)
    # If config says DB is configured but session is unavailable, try to recover and force reconfig on failure
    if config.db_configured:
        try:
            calibre_db.ensure_session()
        except Exception as e:
            log.error("ensure_session failed in before_request: %s", e)
        if calibre_db.session is None:
            log.error("Calibre DB session unavailable; redirecting to DB configuration")
            config.db_configured = False
            flash(_("Calibre database unavailable. Please reconfigure the library path."), category="error")
    #try:
        #if not ub.check_user_session(current_user.id,
        #                             flask_session.get('_id')) and 'opds' not in request.path \
        #  and config.config_session == 1:
        #    logout_user()
    #except AttributeError:
    #    pass    # ? fails on requesting /ajax/emailstat during restart ?
    g.constants = constants
    g.google_site_verification = os.getenv('GOOGLE_SITE_VERIFICATION', '')
    g.allow_registration = config.config_public_reg
    g.hide_own_ratings = config.config_hide_own_ratings
    g.allow_anonymous = config.config_anonbrowse
    g.allow_upload = config.config_uploading
    # Fork #319 SethMilliken: per-user hide-books gate. Exposed via g so
    # templates rendered by routes that don't explicitly pass `config=config`
    # (e.g. detail.html via show_book) can still read the flag. The Jinja
    # `config` global is Flask's app.config, not cps.config — see PR #335
    # lessons. Using a `g.` attribute mirrors `g.allow_anonymous` above.
    g.user_hide_enabled = bool(getattr(config, 'config_user_hide_enabled', False))
    g.config_authors_max = config.config_authors_max
    if '/static/' not in request.path and not config.db_configured and \
        request.endpoint not in ('admin.ajax_db_config',
                                 'admin.simulatedbchange',
                                 'admin.db_configuration',
                                 'web.login',
                                 'web.login_post',
                                 'web.logout',
                                 'web.health_check',
                                 'admin.load_dialogtexts',
                                 'admin.ajax_pathchooser'):
        return redirect(url_for('admin.db_configuration'))


#@admi.route("/admin")
#@user_login_required
#def admin_forbidden():
#    abort(403)


@admi.route("/shutdown", methods=["POST"])
@user_login_required
@admin_required
def shutdown():
    task = request.get_json().get('parameter', -1)
    show_text = {}
    if task in (0, 1):  # valid commandos received
        # close all database connections
        calibre_db.dispose()
        ub.dispose()

        if task == 0:
            show_text['text'] = _('Server restarted, please reload page.')
        else:
            show_text['text'] = _('Performing Server shutdown, please close window.')
        # stop gevent/tornado server
        web_server.stop(task == 0)
        return json.dumps(show_text)

    if task == 2:
        log.warning("reconnecting to calibre database")
        if calibre_db.reconnect_db(config, ub.app_DB_path):
            show_text['text'] = _('Success! Database Reconnected')
        else:
            show_text['text'] = _('The library is still in use, so it was not reconnected. Try again in a moment.')
        return json.dumps(show_text)

    show_text['text'] = _('Unknown command')
    return json.dumps(show_text), 400


@admi.route("/metadata_backup", methods=["POST"])
@user_login_required
@admin_required
def queue_metadata_backup():
    show_text = {}
    log.warning("Queuing all books for metadata backup")
    helper.set_all_metadata_dirty()
    show_text['text'] = _('Success! Books queued for Metadata Backup, please check Tasks for result')
    return json.dumps(show_text)


def _enqueue_hardcover_auto_fetch(include_pending):
    """Queue an auto-fetch run with the configured confidence, batch and rate."""
    from cps.cwa_db_loader import load_cwa_db
    from cps.tasks.auto_hardcover_id import TaskAutoHardcoverID
    from cps.services.worker import WorkerThread

    cwa_settings = load_cwa_db().CWA_DB().get_cwa_settings()
    task = TaskAutoHardcoverID(
        min_confidence=float(cwa_settings.get('hardcover_auto_fetch_min_confidence', 0.85)),
        batch_size=int(cwa_settings.get('hardcover_auto_fetch_batch_size', 50)),
        rate_limit_delay=float(cwa_settings.get('hardcover_auto_fetch_rate_limit', 5.0)),
        include_pending=include_pending,
    )
    WorkerThread.add(current_user.name, task, hidden=False)


@admi.route("/hardcover_auto_fetch", methods=["POST"])
@user_login_required
@admin_required
def trigger_hardcover_auto_fetch():
    """Manually trigger Hardcover auto-fetch task"""
    show_text = {}
    
    try:
        if not config.hardcover_sync_enabled():
            show_text['text'] = _(
                'Error: Hardcover sync is disabled. Enable it in Basic Configuration or with HARDCOVER_SYNC_ENABLED.'
            )
            return json.dumps(show_text), 400

        # Check if token is available
        token_available = bool(config.resolved_hardcover_token())

        if not token_available:
            show_text['text'] = _('Error: No Hardcover token available. Set HARDCOVER_TOKEN environment variable or configure in Basic Configuration.')
            return json.dumps(show_text), 400
        
        _enqueue_hardcover_auto_fetch(include_pending=False)
        
        log.info(f"Hardcover auto-fetch task manually triggered by {current_user.name}")
        show_text['text'] = _('Success! Hardcover auto-fetch task started. Check Tasks panel for progress.')
        return json.dumps(show_text)
        
    except Exception as e:
        log.error(f"Error triggering Hardcover auto-fetch: {e}")
        show_text['text'] = _('Error starting Hardcover auto-fetch task: %(error)s', error=str(e))
        return json.dumps(show_text), 500


def pending_hardcover_matches():
    """The uncertain matches that still need somebody's choice, newest first."""
    pending = ub.session.query(ub.HardcoverMatchQueue).filter(
        ub.HardcoverMatchQueue.reviewed == 0
    ).order_by(ub.HardcoverMatchQueue.created_at.desc()).all()
    # A book matched from its edit page keeps its queue row; showing its
    # candidates again would only invite a second, conflicting choice.
    already_matched = _books_with_hardcover_id({m.book_id for m in pending})
    return [m for m in pending if m.book_id not in already_matched]


@admi.route("/admin/hardcover/review-matches")
@user_login_required
@admin_required
def hardcover_review_matches():
    """Display queue of Hardcover matches needing manual review"""
    try:
        pending_matches = pending_hardcover_matches()
        
        # Parse JSON data for each match
        matches_data = []
        for match in pending_matches:
            import json
            try:
                results = json.loads(match.hardcover_results)
                scores = json.loads(match.confidence_scores)
                
                matches_data.append({
                    'id': match.id,
                    'book_id': match.book_id,
                    'book_title': match.book_title,
                    'book_authors': match.book_authors,
                    'search_query': match.search_query,
                    'results': results,
                    'scores': scores,
                    'created_at': match.created_at
                })
            except Exception as e:
                log.error(f"Error parsing match queue entry {match.id}: {e}")
                continue
        
        return render_title_template(
            "hardcover_review_matches.html",
            title=_("Review Hardcover Matches"),
            page="hardcover-review",
            matches=matches_data,
            missing_count=len(_book_ids_without_hardcover_id()),
        )
        
    except Exception as e:
        log.error(f"Error loading Hardcover review queue: {e}")
        flash(_("Error loading review queue: %(error)s", error=str(e)), category="error")
        return redirect(url_for('admin.admin'))


def settle_hardcover_match(match, action, result_id=None):
    """Note what somebody chose for one uncertain match. For "accept", the
    candidate's identifiers go to the book first: a Hardcover ID replaces an old
    one, and anything else, such as an ISBN, only fills a gap, because it can
    belong to another edition than the file. Raises LookupError when the
    candidate or the book is gone."""
    if action == 'accept':
        chosen = next((r for r in json.loads(match.hardcover_results) if str(r['id']) == str(result_id)), None)
        if not chosen:
            raise LookupError('Selected result not found')
        book = calibre_db.session.query(db.Books).filter(db.Books.id == match.book_id).first()
        if not book:
            raise LookupError('Book not found')
        try:
            has = {i.type: i for i in calibre_db.session.query(db.Identifiers).filter(
                db.Identifiers.book == match.book_id)}
            for id_type, id_value in chosen.get('identifiers', {}).items():
                id_value = str(id_value).strip() if id_value is not None else ""
                if not id_type or not id_value:
                    continue
                if id_type not in has:
                    calibre_db.session.add(db.Identifiers(id_value, id_type, match.book_id))
                elif id_type.startswith('hardcover-'):
                    has[id_type].val = id_value
            calibre_db.session.commit()
        except Exception:
            calibre_db.session.rollback()
            raise
        match.selected_result_id = str(result_id)
    match.reviewed = 1
    match.review_action = action
    match.reviewed_at = datetime.utcnow().isoformat()
    match.reviewed_by = current_user.name
    ub.session.commit()
    log.info("User %s: Hardcover match for book %s: %s", current_user.name, match.book_id, action)


@admi.route("/admin/hardcover/review-action", methods=["POST"])
@user_login_required
@admin_required
def hardcover_review_action():
    """Process review action (accept/reject/skip) for a queued match"""
    try:
        data = request.get_json(silent=True) or request.form
        if not data:
            return json.dumps({'success': False, 'error': 'Missing request data'}), 400

        queue_id_value = data.get('queue_id')
        if queue_id_value is None:
            return json.dumps({'success': False, 'error': 'Missing queue_id'}), 400

        try:
            queue_id = int(queue_id_value)
        except (TypeError, ValueError):
            return json.dumps({'success': False, 'error': 'Invalid queue_id'}), 400

        action = data.get('action')  # 'accept', 'reject', 'skip'
        selected_result_id = data.get('selected_result_id')
        
        # Get queue entry
        match = ub.session.query(ub.HardcoverMatchQueue).filter(
            ub.HardcoverMatchQueue.id == queue_id
        ).first()
        
        if not match:
            return json.dumps({'success': False, 'error': 'Match not found'}), 404
        
        if action == 'accept' and selected_result_id:
            try:
                settle_hardcover_match(match, action, selected_result_id)
            except LookupError as gone:
                return json.dumps({'success': False, 'error': str(gone)}), 404
            return json.dumps({'success': True, 'message': _('Hardcover ID applied successfully')})

        elif action in ['reject', 'skip']:
            settle_hardcover_match(match, action)
            return json.dumps({'success': True, 'message': _('Match %(action)s', action=action)})

        else:
            return json.dumps({'success': False, 'error': 'Invalid action'}), 400
            
    except Exception as e:
        log.error(f"Error processing review action: {e}")
        return json.dumps({'success': False, 'error': str(e)}), 500


@admi.route("/admin/hardcover/review-reject-all", methods=["POST"])
@user_login_required
@admin_required
def hardcover_review_reject_all():
    """Reject all pending Hardcover matches"""
    try:
        reviewed_at = datetime.utcnow().isoformat()
        updated_count = ub.session.query(ub.HardcoverMatchQueue).filter(
            ub.HardcoverMatchQueue.reviewed == 0
        ).update(
            {
                ub.HardcoverMatchQueue.reviewed: 1,
                ub.HardcoverMatchQueue.review_action: 'reject',
                ub.HardcoverMatchQueue.reviewed_at: reviewed_at,
                ub.HardcoverMatchQueue.reviewed_by: current_user.name
            },
            synchronize_session=False
        )
        ub.session.commit()

        log.info(
            f"User {current_user.name} rejected all pending Hardcover matches "
            f"({updated_count})"
        )

        if updated_count == 0:
            return json.dumps({
                'success': True,
                'message': _('No pending matches to reject'),
                'count': 0
            })

        return json.dumps({
            'success': True,
            'message': _('Rejected %(count)s match(es)', count=updated_count),
            'count': updated_count
        })
    except Exception as e:
        ub.session.rollback()
        log.error(f"Error rejecting all pending matches: {e}")
        return json.dumps({'success': False, 'error': str(e)}), 500


# Rows per page on "books without a Hardcover ID"; counts cover all pages.
HARDCOVER_MISSING_PAGE_LIMIT = 500
HARDCOVER_MISSING_STATUSES = {
    'pending': N_('Waiting for review'),
    'rejected': N_('Rejected'),
    'skipped': N_('Skipped'),
    'unmatched': N_('Not matched yet'),
}


def _chunks(values, size=500):
    values = list(values)
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _book_ids_without_hardcover_id():
    from cps.tasks.auto_hardcover_id import HARDCOVER_IDENTIFIER_TYPES
    rows = calibre_db.session.query(db.Books.id).filter(
        ~db.Books.identifiers.any(db.Identifiers.type.in_(HARDCOVER_IDENTIFIER_TYPES))
    ).all()
    return [row[0] for row in rows]


def _books_with_hardcover_id(book_ids):
    from cps.tasks.auto_hardcover_id import HARDCOVER_IDENTIFIER_TYPES
    found = set()
    for chunk in _chunks(book_ids):
        found.update(row[0] for row in calibre_db.session.query(db.Identifiers.book).filter(
            db.Identifiers.book.in_(chunk),
            db.Identifiers.type.in_(HARDCOVER_IDENTIFIER_TYPES),
        ).all())
    return found


def _hardcover_match_statuses():
    """Book id -> where it stands in the review queue.

    A book waiting for review is "pending" whatever its history; otherwise a
    rejection (which stops auto-fetch for good) wins over a skip.
    """
    statuses = {}
    rank = {'pending': 3, 'rejected': 2, 'skipped': 1}
    rows = ub.session.query(
        ub.HardcoverMatchQueue.book_id,
        ub.HardcoverMatchQueue.reviewed,
        ub.HardcoverMatchQueue.review_action,
    ).all()
    for book_id, reviewed, action in rows:
        if not reviewed:
            status = 'pending'
        elif action == 'reject':
            status = 'rejected'
        elif action == 'skip':
            status = 'skipped'
        else:
            continue
        if rank[status] > rank.get(statuses.get(book_id), 0):
            statuses[book_id] = status
    return statuses


def books_missing_on_hardcover(status_filter='all', page=1, limit=None):
    """One page of the books without a Hardcover ID, and how many there are of each kind."""
    limit = limit or HARDCOVER_MISSING_PAGE_LIMIT
    missing_ids = _book_ids_without_hardcover_id()
    queue_statuses = _hardcover_match_statuses()
    status_of = {book_id: queue_statuses.get(book_id, 'unmatched') for book_id in missing_ids}
    counts = {status: 0 for status in HARDCOVER_MISSING_STATUSES}
    for status in status_of.values():
        counts[status] += 1

    selected = [book_id for book_id, status in status_of.items()
                if status_filter == 'all' or status == status_filter]
    # Sort lightweight rows across both databases, then load only this
    # page's Books and authors. Keep IN clauses below SQLite's bind limit.
    sort_rows = []
    for chunk in _chunks(selected):
        sort_rows.extend(calibre_db.session.query(
            db.Books.id, db.Books.sort, db.Books.title,
        ).filter(db.Books.id.in_(chunk)).all())
    sort_rows.sort(key=lambda row: ((row.sort or row.title or '').lower(), row.id))
    pages = max(1, (len(sort_rows) + limit - 1) // limit)
    page_number = min(pages, max(1, page))
    start = (page_number - 1) * limit
    page_ids = [row.id for row in sort_rows[start:start + limit]]
    books_by_id = {book.id: book for book in calibre_db.session.query(db.Books).options(
        selectinload(db.Books.authors),
    ).filter(db.Books.id.in_(page_ids)).all()} if page_ids else {}
    rows = [{
        'id': book.id,
        'title': book.title,
        'authors': ', '.join(author.name for author in book.authors),
        'status': status_of[book.id],
    } for book in (books_by_id[book_id] for book_id in page_ids if book_id in books_by_id)]
    return {"rows": rows, "total": len(missing_ids), "shown_of": len(selected), "counts": counts,
            "page_number": page_number, "pages": pages}


@admi.route("/admin/hardcover/missing")
@user_login_required
@admin_required
def hardcover_missing_ids():
    """Books with no Hardcover identifier, filterable by review-queue status."""
    status_filter = request.args.get('status', 'all')
    if status_filter not in HARDCOVER_MISSING_STATUSES:
        status_filter = 'all'
    try:
        found = books_missing_on_hardcover(status_filter, request.args.get('page', 1, type=int))
        return render_title_template(
            "hardcover_missing_ids.html",
            title=_("Books without a Hardcover ID"),
            page="hardcover-missing",
            **found,
            status_filter=status_filter,
            status_labels={'all': _('All'), **HARDCOVER_MISSING_STATUSES},
            sync_enabled=config.hardcover_sync_enabled(),
            token_available=bool(config.resolved_hardcover_token()),
        )
    except Exception as e:
        log.error(f"Error listing books without a Hardcover ID: {e}")
        flash(_("Error listing books without a Hardcover ID: %(error)s", error=str(e)), category="error")
        return redirect(url_for('admin.admin'))


@admi.route("/admin/hardcover/rematch", methods=["POST"])
@user_login_required
@admin_required
def hardcover_rematch():
    """Run auto-fetch again over every book without an ID, review queue included.

    The scheduled run leaves books waiting for review alone; this one re-scores
    them too (after a matcher improvement, or once Hardcover gained the book).
    Rejected books stay excluded; "Allow retry" releases them one by one.
    """
    if not config.hardcover_sync_enabled():
        flash(_('Error: Hardcover sync is disabled. Enable it in Basic Configuration or with HARDCOVER_SYNC_ENABLED.'),
              category="error")
    elif not config.resolved_hardcover_token():
        flash(_('Error: No Hardcover token available. Set HARDCOVER_TOKEN environment variable or configure in Basic Configuration.'),
              category="error")
    else:
        try:
            _enqueue_hardcover_auto_fetch(include_pending=True)
            log.info(f"Hardcover re-match (including pending reviews) triggered by {current_user.name}")
            flash(_('Hardcover matching started for every book without a Hardcover ID. Check Tasks for progress.'),
                  category="success")
        except Exception as e:
            log.error(f"Error starting Hardcover re-match: {e}")
            flash(_('Error starting Hardcover auto-fetch task: %(error)s', error=str(e)), category="error")
    return redirect(url_for('admin.hardcover_missing_ids', status=request.form.get('status', 'all')))


def allow_hardcover_retry(book_id):
    updated = ub.session.query(ub.HardcoverMatchQueue).filter(
        ub.HardcoverMatchQueue.book_id == book_id,
        ub.HardcoverMatchQueue.reviewed == 1,
        ub.HardcoverMatchQueue.review_action == 'reject',
    ).update({
        ub.HardcoverMatchQueue.review_action: 'retry',
        ub.HardcoverMatchQueue.reviewed_at: datetime.utcnow().isoformat(),
        ub.HardcoverMatchQueue.reviewed_by: current_user.name,
    }, synchronize_session=False)
    ub.session.commit()
    log.info(f"User {current_user.name} allowed Hardcover retry for book {book_id} ({updated} row(s))")


@admi.route("/admin/hardcover/allow-retry/<int:book_id>", methods=["POST"])
@user_login_required
@admin_required
def hardcover_allow_retry(book_id):
    """Lift a rejection so the next auto-fetch searches this book again."""
    try:
        allow_hardcover_retry(book_id)
        flash(_('The next Hardcover auto-fetch will search this book again.'), category="success")
    except Exception as e:
        ub.session.rollback()
        log.error(f"Error allowing Hardcover retry for book {book_id}: {e}")
        flash(_('Error: %(error)s', error=str(e)), category="error")
    return redirect(url_for('admin.hardcover_missing_ids', status=request.form.get('status', 'all')))


# method is available without login and not protected by CSRF to make it easy reachable, is per default switched off
# needed for docker applications, as changes on metadata.db from host are not visible to application
@admi.route("/reconnect", methods=['GET'])
def reconnect():
    if cli_param.reconnect_enable:
        if not calibre_db.reconnect_db(config, ub.app_DB_path):
            return json.dumps({"error": "library in use"}), 503
        return json.dumps({})
    else:
        log.debug("'/reconnect' was accessed but is not enabled")
        abort(404)


@admi.route("/ajax/updateThumbnails", methods=['POST'])
@user_login_required
@admin_required
def update_thumbnails():
    # Always allow manual thumbnail cache updates
    log.info("Update of Cover cache requested")

    try:
        from .tasks.thumbnail import TaskGenerateCoverThumbnails
        task_id = helper.update_thumbnail_cache()

        # Check if there are any books to process
        books_with_covers = TaskGenerateCoverThumbnails.get_books_with_covers()
        book_count = len(books_with_covers)

        if book_count > 0:
            message = _('Thumbnail cache refresh started for {} book(s). This may take a few minutes.').format(book_count)
        else:
            message = _('No books with covers found to process.')

        return jsonify({
            'success': True,
            'message': message,
            'book_count': book_count,
            'task_id': str(task_id) if task_id else None
        })
    except Exception as e:
        log.error(f"Error starting thumbnail refresh: {e}")
        return jsonify({
            'success': False,
            'message': _('Failed to start thumbnail refresh: {}').format(str(e))
        })


# The banners the two probes print, and the digits to lift out of each.
#
# They are not the same shape, which is why the patterns stay separate while
# the rendering below is shared. Calibre's is fenced — ``(calibre 9.11.0)`` —
# so a lazy quantifier terminates on the closing paren. kepubify prints
# ``kepubify v4.0.4`` with nothing after the digits, so the same lazy pattern
# would stop at the first character it can and render ``vv4``; it needs a
# greedy run of non-space instead. kepubify also supplies its own ``v`` where
# calibre does not, so the optional ``v?`` is consumed rather than captured and
# the caller prepends exactly one.
_CALIBRE_BANNER_RE = re.compile(r'\(calibre (.+?)\)')
_KEPUBIFY_BANNER_RE = re.compile(r'kepubify\s+v?(\S+)')


def _version_label(probe, banner_re, name):
    """Render one row of the admin Version Information table.

    ``probe`` returns one of two shapes: the binary's full version banner, or a
    translated diagnostic (``not installed`` / ``Execution permissions
    missing``) as a LazyString. Only the banner is reduced to a tag; a
    diagnostic is passed through untouched so the admin keeps the actionable,
    translated message instead of an opaque, untranslated "Unknown".

    Shared rather than copied per binary: the discriminator, the passthrough
    and the degrade-to-"Unknown" path are the three things #1274 established
    are easy to get subtly wrong, and a second copy is where one of them drifts.
    """
    try:
        raw = probe()
    except Exception as e:
        # Neither documented return shape raises; something else is wrong.
        # The version row must never take the admin page down with it, but the
        # reason belongs in the log rather than behind a silent "Unknown".
        log.warning("Could not determine the %s version: %s", name, e)
        return "Unknown"
    if not isinstance(raw, str):
        # A LazyString diagnostic. Returning it as-is keeps it translatable.
        return raw
    match = banner_re.search(raw)
    return 'v' + match.group(1) if match else raw


def calibre_version_label():
    """Render the Calibre version for the admin Version Information table."""
    return _version_label(converter.get_calibre_version, _CALIBRE_BANNER_RE, "Calibre")


def kepubify_version_label():
    """Render the Kepubify version for the admin Version Information table."""
    return _version_label(converter.get_kepubify_version, _KEPUBIFY_BANNER_RE, "Kepubify")


def cwa_get_package_versions() -> tuple[str, "str | LazyString", "str | LazyString"]:
    # Members two and three are LazyStrings when the binary could not be
    # probed — the diagnostics are deliberately left translatable rather than
    # flattened here.
    return constants.INSTALLED_VERSION, kepubify_version_label(), calibre_version_label()


def cwa_get_update_indicator() -> tuple[bool, str]:
    """Return ``(is_outdated, latest_tag)`` for the admin Version
    Information table (fork issue #125 follow-up). Docker builds disable
    ``feature_support['updater']`` so the "Check for Update" button never
    renders — Docker users (the operator's deployment, plus everyone
    pulling ``ghcr.io/new-usemame/calibre-web-nextgen``) had no way to
    learn that a newer release existed from the admin UI.
    ``cwa_update_available()`` resolves the latest published tag on
    demand (cached; see ``cps/services/latest_release.py``); we surface
    that comparison next to the installed version in the admin table.
    Returns ``(False, "")`` on any error so the page never fails to
    render because of a version-probe glitch.
    """
    try:
        from .render_template import cwa_update_available
        is_newer, _current, latest = cwa_update_available()
        return bool(is_newer), (latest or "")
    except Exception:
        return False, ""


@admi.route("/admin/view")
@user_login_required
@admin_required
def admin():
    cwa_version, kepubify_version, calibre_version = cwa_get_package_versions()
    is_outdated, latest_tag = cwa_get_update_indicator()
    from .updater import release_url_for_version
    cwa_release_url = release_url_for_version(cwa_version)

    all_user = ub.session.query(ub.User).all()
    # email_settings = mail_config.get_mail_settings()
    schedule_time = format_time(datetime_time(hour=config.schedule_start_time), format="short")
    t = timedelta(hours=config.schedule_duration // 60, minutes=config.schedule_duration % 60)
    schedule_duration = format_timedelta(t, threshold=.99)

    return render_title_template("admin.html", allUser=all_user, config=config,
                                 reproduce=_reproduce_for_page(),
                                 cwa_version=cwa_version, kepubify_version=kepubify_version,
                                 calibre_version=calibre_version,
                                 cwa_release_url=cwa_release_url,
                                 cwa_is_outdated=is_outdated,
                                 cwa_latest_tag=latest_tag,
                                 feature_support=feature_support,
                                 schedule_time=schedule_time, schedule_duration=schedule_duration,
                                 title=_("Admin page"), page="admin")


@admi.route("/admin/dbconfig", methods=["GET", "POST"])
@user_login_required
@admin_required
def db_configuration():
    if request.method == "POST":
        return _db_configuration_update_helper()
    return _db_configuration_result()


@admi.route("/admin/config", methods=["GET"])
@user_login_required
@admin_required
def configuration():
    hardcover_status = None
    if feature_support.get('hardcover'):
        try:
            hardcover_status = services.hardcover.token_status(config.resolved_hardcover_token())
            hardcover_status["expires_label"] = _("Hardcover token expires")
        except Exception:
            log.debug("Unable to inspect Hardcover token status", exc_info=True)
    providers = [dict(provider) for provider in oauth_bb.get_oauth_blueprints()]
    environment = current_app.extensions.get("cps_generic_oauth_environment", {})
    for provider in providers:
        if provider.get("provider_name") != "generic":
            continue
        if provider.get("environment_managed"):
            # The runtime descriptor must retain the secret for Flask-Dance,
            # but an admin page never needs the value.
            provider["oauth_client_secret"] = ""
        else:
            role = oauth_config.effective_default_role(
                _stored_generic_oauth_default_role(provider["id"]), config.config_default_role)
            provider.update({
                f"oauth_default_role_{key}": bool(role & bit)
                for key, bit in oauth_config.ADMIN_DEFAULT_ROLE_BITS.items()
            })

    return render_title_template("config_edit.html",
                                 config=config,
                                 provider=providers,
                                 feature_support=feature_support,
                                 generic_oauth_environment_managed=bool(environment.get("managed")),
                                 generic_oauth_environment_active=bool(environment.get("active")),
                                 generic_oauth_environment_error=environment.get("error"),
                                 kobo_two_way_emergency_disabled=(
                                     os.environ.get("CWNG_KOBO_TWO_WAY_ANNOTATIONS", "").strip().lower()
                                     in {"0", "false", "off", "no"}
                                 ),
                                 hardcover_token_status=hardcover_status,
                                 cover_generator=cover_generator_choices(),
                                 title=_("Basic Configuration"), page="config")


def cover_generator_choices():
    """Preset list + renderer availability for the "Design a cover" settings.

    Built from the renderer's own catalogue so the admin page can never offer a
    preset the renderer does not have, and so an installation without Calibre
    and without Pillow says so instead of advertising a feature that will fail.
    """
    from .services import cover_generator
    return {
        "presets": cover_generator.catalogue()["presets"],
        "availability": cover_generator.renderer_availability(
            getattr(config, "config_binariesdir", "") or ""),
    }


@admi.route("/admin/ajaxconfig", methods=["POST"])
@user_login_required
@admin_required
def ajax_config():
    return _configuration_update_helper()


@admi.route("/admin/ajaxdbconfig", methods=["POST"])
@user_login_required
@admin_required
def ajax_db_config():
    return _db_configuration_update_helper()


@admi.route("/admin/alive", methods=["GET"])
@user_login_required
@admin_required
def calibreweb_alive():
    return "", 200


def _view_configuration_draft(form):
    """Render an invalid submission without persisting or losing its edits."""
    draft = copy(config)
    if hasattr(draft, 'dirty'):
        object.__setattr__(draft, 'dirty', [])
    for key, value in form.items():
        if not key.startswith('config_') or not hasattr(config, key):
            continue
        original = getattr(config, key)
        if isinstance(original, bool):
            value = bool(value)
        elif isinstance(original, int):
            try:
                value = int(value)
            except (TypeError, ValueError):
                continue
        elif not isinstance(original, (str, type(None))):
            continue
        setattr(draft, key, value)
    draft.config_default_role = constants.new_account_roles(constants.selected_roles(form))
    draft.config_default_show = sum(int(k[5:]) for k in form
                                   if k.startswith('show_') and k[5:].isdigit())
    if 'Show_detail_random' in form:
        draft.config_default_show |= constants.DETAIL_RANDOM
    if form.get('support_settings_present') == '1':
        draft.config_show_project_support = 'config_show_project_support' in form
    if hasattr(config, 'config_sortable_custom_columns'):
        draft.config_sortable_custom_columns = ','.join(form.getlist('config_sortable_custom_columns'))
    return draft


KOBO_SUBTITLE_EXCLUDED_DATATYPES = tuple(db.cc_exceptions) + ("bool", "comments")


def kobo_subtitle_columns(cdb=None):
    """The library's custom columns offered for the Kobo subtitle setting."""
    cdb = calibre_db if cdb is None else cdb
    if cdb.session is None:
        return []
    try:
        return (cdb.session.query(db.CustomColumns)
                .filter(db.CustomColumns.mark_for_delete == 0)
                .filter(db.CustomColumns.datatype.notin_(KOBO_SUBTITLE_EXCLUDED_DATATYPES))
                .order_by(db.CustomColumns.name)
                .all())
    except SQLAlchemyError as ex:
        cdb.session.rollback()
        log.warning("Custom columns could not be read for the Kobo subtitle setting: %s", ex)
        return []


def _is_valid_kobo_subtitle_column(column_id):
    current = getattr(config, "config_kobo_subtitle_column", 0) or 0
    return column_id in (0, current) or any(column.id == column_id for column in kobo_subtitle_columns())


def custom_column_choices():
    """The library's custom columns, by what the Display settings can use them for."""
    def of_type(*datatypes):
        return calibre_db.session.query(db.CustomColumns).filter(
            db.CustomColumns.datatype.in_(datatypes), db.CustomColumns.mark_for_delete == 0).all()

    # Every browsable column with its stored hierarchy verdict, so the admin can
    # override the data-derived one. The verdict is a tri-state and is passed
    # through as a string for exactly that reason: "automatic" is a real answer
    # and collapsing it into a boolean would make it indistinguishable from
    # "flat", which is the opposite.
    modes = {True: "hierarchical", False: "flat"}
    return {
        "read": of_type("bool"),
        "restrict": of_type(*RESTRICTION_DATATYPES),
        "page_count": page_counts.whole_number_columns(calibre_db),
        # Display-ignore policy hides reader fields, not the administrator's choices.
        "sortable": load_eligible_columns() or [],
        "hierarchy": [{"id": column.id, "name": column.name,
                       "mode": modes.get(cc_sidecar.hierarchy_verdict(column.id).value, "auto")}
                      for column in (load_browsable_columns() or [])],
    }


@admi.route("/admin/viewconfig")
@user_login_required
@admin_required
def view_configuration(opds_filename_template=None, opds_filename_error=None, draft_config=None):
    columns = custom_column_choices()
    languages = calibre_db.speaking_language()
    translations = get_available_locale()
    return render_title_template("config_view_edit.html", conf=draft_config or config,
                                 opds_filename_template=opds_filename_template,
                                 opds_filename_error=opds_filename_error, readColumns=columns["read"],
                                 pageCountColumns=columns["page_count"],
                                 restrictColumns=columns["restrict"], sortableColumns=columns["sortable"],
                                 ccModes=columns["hierarchy"],
                                 restriction_is_bool=(restricted_column_datatype(
                                     (draft_config or config).config_restricted_column) == "bool"),
                                 languages=languages,
                                 translations=translations,
                                 title=_("UI Configuration"), page="uiconfig")


@admi.route("/admin/usertable")
@user_login_required
@admin_required
def edit_user_table():
    visibility = current_user.view_settings.get('useredit', {})
    languages = calibre_db.speaking_language()
    translations = get_available_locale()
    all_user = ub.session.query(ub.User)
    tags = calibre_db.session.query(db.Tags) \
        .join(db.books_tags_link) \
        .join(db.Books) \
        .filter(calibre_db.common_filters()) \
        .group_by(text('books_tags_link.tag')) \
        .order_by(locale_sort_key(db.Tags.name), db.Tags.name, db.Tags.id).all()
    if config.config_restricted_column:
        try:
            if restricted_column_datatype(config.config_restricted_column) == "bool":
                custom_values = [
                    SimpleNamespace(id=token, name=_(label))
                    for token, label in BOOL_CHOICES
                ]
            else:
                custom_values = calibre_db.session.query(db.cc_classes[config.config_restricted_column]).all()
        except (KeyError, AttributeError, IndexError):
            custom_values = []
            log.error("Custom Column No.{} does not exist in calibre database".format(
                config.config_restricted_column))
            flash(_("Custom Column No.%(column)d does not exist in calibre database",
                    column=config.config_restricted_column),
                  category="error")
    else:
        custom_values = []
    if not config.config_anonbrowse:
        all_user = all_user.filter(ub.User.role.op('&')(constants.ROLE_ANONYMOUS) != constants.ROLE_ANONYMOUS)
    kobo_support = feature_support['kobo'] and config.config_kobo_sync
    return render_title_template("user_table.html",
                                 users=all_user.all(),
                                 tags=tags,
                                 custom_values=custom_values,
                                 restriction_is_bool=(restricted_column_datatype(
                                     config.config_restricted_column) == "bool"),
                                 translations=translations,
                                 languages=languages,
                                 visiblility=visibility,
                                 all_roles=constants.ALL_ROLES,
                                 kobo_support=kobo_support,
                                 sidebar_settings=constants.sidebar_settings,
                                 title=_("Edit Users"),
                                 page="usertable")


@admi.route("/ajax/listusers")
@user_login_required
@admin_required
def list_users():
    off = int(request.args.get("offset") or 0)
    limit = int(request.args.get("limit") or 10)
    search = request.args.get("search")
    sort = request.args.get("sort", "id")
    state = None
    if sort == "state":
        state = json.loads(request.args.get("state", "[]"))
    else:
        if sort not in ub.User.__table__.columns.keys():
            sort = "id"
    order = request.args.get("order", "").lower()

    if sort != "state" and order:
        order = text(sort + " " + order)
    elif not state:
        order = ub.User.id.asc()

    all_user = ub.session.query(ub.User)
    if not config.config_anonbrowse:
        all_user = all_user.filter(ub.User.role.op('&')(constants.ROLE_ANONYMOUS) != constants.ROLE_ANONYMOUS)

    total_count = filtered_count = all_user.count()

    if search:
        all_user = all_user.filter(or_(func.lower(ub.User.name).ilike("%" + search + "%"),
                                       func.lower(ub.User.kindle_mail).ilike("%" + search + "%"),
                                       func.lower(ub.User.email).ilike("%" + search + "%")))
    if state:
        users = calibre_db.get_checkbox_sorted(all_user.all(), state, off, limit, request.args.get("order", "").lower())
    else:
        users = all_user.order_by(order).offset(off).limit(limit).all()
    if search:
        filtered_count = len(users)

    for user in users:
        if user.default_language == "all":
            user.default = _("All")
        else:
            user.default = get_user_locale_language(user.default_language)

    table_entries = {'totalNotFiltered': total_count, 'total': filtered_count, "rows": users}
    js_list = json.dumps(table_entries, cls=db.AlchemyEncoder)
    response = make_response(js_list)
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


@admi.route("/ajax/deleteuser", methods=['POST'])
@user_login_required
@admin_required
def delete_user():
    user_ids = request.form.to_dict(flat=False)
    users = None
    message = ""
    if "userid[]" in user_ids:
        users = ub.session.query(ub.User).filter(ub.User.id.in_(user_ids['userid[]'])).all()
    elif "userid" in user_ids:
        users = ub.session.query(ub.User).filter(ub.User.id == user_ids['userid'][0]).all()
    count = 0
    errors = list()
    success = list()
    if not users:
        log.error("User not found")
        return Response(json.dumps({'type': "danger", 'message': _("User not found")}), mimetype='application/json')
    for user in users:
        try:
            message = _delete_user(user)
            count += 1
        except Exception as ex:
            log.error(ex)
            errors.append({'type': "danger", 'message': str(ex)})

    if count == 1:
        log.info("User {} deleted".format(user_ids))
        success = [{'type': "success", 'message': message}]
    elif count > 1:
        log.info("Users {} deleted".format(user_ids))
        success = [{'type': "success", 'message': _("{} users deleted successfully").format(count)}]
    success.extend(errors)
    return Response(json.dumps(success), mimetype='application/json')


@admi.route("/ajax/getlocale")
@user_login_required
@admin_required
def table_get_locale():
    locale = get_available_locale()
    ret = list()
    current_locale = get_locale()
    for loc in locale:
        ret.append({'value': str(loc), 'text': loc.get_language_name(current_locale)})
    return json.dumps(ret)


@admi.route("/ajax/getdefaultlanguage")
@user_login_required
@admin_required
def table_get_default_lang():
    languages = calibre_db.speaking_language()
    ret = list()
    ret.append({'value': 'all', 'text': _('Show All')})
    for lang in languages:
        ret.append({'value': lang.lang_code, 'text': lang.name})
    return json.dumps(ret)


@admi.route("/ajax/editlistusers/<param>", methods=['POST'])
@user_login_required
@admin_required
def edit_list_user(param):
    vals = request.form.to_dict(flat=False)
    all_user = ub.session.query(ub.User)
    # #1009: users switched off -> on in this request, reconciled after the
    # commit is confirmed. See the end of this function.
    kobo_shelf_sync_users = []
    if not config.config_anonbrowse:
        all_user = all_user.filter(ub.User.role.op('&')(constants.ROLE_ANONYMOUS) != constants.ROLE_ANONYMOUS)
    # only one user is posted
    if "pk" in vals:
        users = [all_user.filter(ub.User.id == vals['pk'][0]).one_or_none()]
    else:
        if "pk[]" in vals:
            users = all_user.filter(ub.User.id.in_(vals['pk[]'])).all()
        else:
            return _("Malformed request"), 400
    if 'field_index' in vals:
        vals['field_index'] = vals['field_index'][0]
    if 'value' in vals:
        vals['value'] = vals['value'][0]
    elif 'value[]' not in vals:
        return _("Malformed request"), 400
    if (param in ('allowed_column_value', 'denied_column_value')
            and restricted_column_datatype(config.config_restricted_column) == "bool"):
        try:
            if 'value[]' in vals:
                vals['value[]'] = [_canonical_boolean_restriction(value)
                                   for value in vals['value[]']]
            else:
                vals['value'] = _canonical_boolean_restrictions_csv(vals['value'])
        except ValueError as ex:
            return str(ex), 400
    for user in users:
        try:
            if param in ['denied_tags', 'allowed_tags', 'allowed_column_value', 'denied_column_value']:
                if 'value[]' in vals:
                    setattr(user, param, prepare_tags(user, vals['action'][0], param, vals['value[]']))
                else:
                    setattr(user, param, strip_whitespaces(vals['value']))
            else:
                vals['value'] = strip_whitespaces(vals['value'])
                if param == 'name':
                    if user.name == "Guest":
                        raise Exception(_("Guest Name can't be changed"))
                    user.name = check_username(vals['value'], user.id)
                elif param == 'email':
                    user.email = check_email(vals['value'], user.id)
                elif param == 'kobo_only_shelves_sync':
                    old_state = user.kobo_only_shelves_sync
                    user.kobo_only_shelves_sync = int(vals['value'] == 'true')
                    if kobo_sync_status.needs_shelf_reconciliation(old_state,
                                                                   user.kobo_only_shelves_sync):
                        kobo_shelf_sync_users.append(user.id)
                elif param == 'opds_only_shelves_sync':
                    user.opds_only_shelves_sync = int(vals['value'] == 'true')
                elif param == 'opds_shelves_newest_first':
                    user.opds_shelves_newest_first = int(vals['value'] == 'true')
                elif param == 'has_own_library':
                    from . import user_library
                    user_library.set_enabled(user, vals['value'] == 'true')
                elif param == 'kindle_mail':
                    user.kindle_mail = valid_email(vals['value']) if vals['value'] else ""
                elif param == 'kindle_mail_subject':
                    user.kindle_mail_subject = vals['value']
                elif param.endswith('role'):
                    value = int(vals['field_index'])
                    if user.name == "Guest" and value in \
                      [constants.ROLE_ADMIN, constants.ROLE_PASSWD, constants.ROLE_EDIT_SHELFS]:
                        raise Exception(_("Guest can't have this role"))
                    # check for valid value, last on checks for power of 2 value
                    if value > 0 and value <= constants.ROLE_BROWSE_GLOBAL and (value & value - 1 == 0 or value == 1):
                        if vals['value'] == 'true':
                            user.role |= value
                        elif vals['value'] == 'false':
                            if value == constants.ROLE_ADMIN:
                                if not ub.session.query(ub.User). \
                                    filter(ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
                                           ub.User.id != user.id).count():
                                    return Response(
                                        json.dumps([{'type': "danger",
                                                     'message': _("No admin user remaining, can't remove admin role",
                                                                  nick=user.name)}]), mimetype='application/json')
                            user.role &= ~value
                        else:
                            raise Exception(_("Value has to be true or false"))
                    else:
                        raise Exception(_("Invalid role"))
                elif param.startswith('sidebar'):
                    value = int(vals['field_index'])
                    if user.name == "Guest" and value == constants.SIDEBAR_READ_AND_UNREAD:
                        raise Exception(_("Guest can't have this view"))
                    # check for valid value, last on checks for power of 2 value
                    if value > 0 and value <= constants.SIDEBAR_DUPLICATES and (value & value - 1 == 0 or value == 1):
                        if vals['value'] == 'true':
                            user.sidebar_view |= value
                        elif vals['value'] == 'false':
                            user.sidebar_view &= ~value
                        else:
                            raise Exception(_("Value has to be true or false"))
                    else:
                        raise Exception(_("Invalid view"))
                elif param == 'locale':
                    if user.name == "Guest":
                        raise Exception(_("Guest's Locale is determined automatically and can't be set"))
                    # One mechanism for every locale write, so the four sites
                    # cannot drift apart again (F-011141).
                    validated_locale = sanitize_locale_for_write(vals['value'])
                    if validated_locale:
                        user.locale = validated_locale
                    else:
                        raise Exception(_("No Valid Locale Given"))
                elif param == 'default_language':
                    languages = calibre_db.session.query(db.Languages) \
                        .join(db.books_languages_link) \
                        .join(db.Books) \
                        .filter(calibre_db.common_filters()) \
                        .group_by(text('books_languages_link.lang_code')).all()
                    lang_codes = [lang.lang_code for lang in languages] + ["all"]
                    if vals['value'] in lang_codes:
                        user.default_language = vals['value']
                    else:
                        raise Exception(_("No Valid Book Language Given"))
                else:
                    return _("Parameter not found"), 400
        except Exception as ex:
            log.error_or_exception(ex)
            # Drop the half-applied edits with the request. ub.session is not a
            # request-scoped session and nothing rolls it back on teardown, so a
            # dirty user left here is flushed by the next commit anywhere in the
            # process — a change the admin was told (400) had failed.
            ub.session.rollback()
            return str(ex), 400
    # Not ub.session_commit(): it swallows OperationalError/InvalidRequestError,
    # rolls back and returns "" either way, so the caller cannot tell a saved
    # setting from a lost one. The admin gets told, and — #1009 — the shelf
    # reconciliation below only runs against settings that actually landed.
    try:
        ub.session.commit()
    except Exception as ex:
        ub.session.rollback()
        log.error_or_exception(ex)
        # Existing, already-translated msgid — app.db is the settings DB this
        # endpoint writes, and a failed commit here means exactly that.
        return _("Settings DB is not Writeable"), 400
    for user_id in kobo_shelf_sync_users:
        kobo_sync_status.reconcile_shelves_safely(user_id)
    return ""


@admi.route("/ajax/user_table_settings", methods=['POST'])
@user_login_required
@admin_required
def update_table_settings():
    current_user.view_settings['useredit'] = json.loads(request.data)
    try:
        try:
            flag_modified(current_user, "view_settings")
        except AttributeError:
            pass
        ub.session.commit()
    except (InvalidRequestError, OperationalError):
        log.error("Invalid request received: {}".format(request))
        return "Invalid request", 400
    return ""


def _save_cc_hierarchy_verdicts(form):
    """Write the per-column hierarchy modes submitted with the UI config.

    One field, ``cc_hierarchy_mode_<id>``, carrying one of ``auto`` /
    ``hierarchical`` / ``flat``. ``auto`` is the third state and the only way
    back to deriving the answer from the data -- which is what every install
    does today -- so it is stored as NULL rather than as a boolean. Losing that
    distinction would make "reset to automatic" indistinguishable from "declare
    it flat", and those are opposites.

    Columns absent from the submission are left alone rather than reset: this
    form is also posted by partial clients, and a missing field means "not
    mentioned", not "clear it".
    """
    failed = 0
    for field, value in form.items():
        if not field.startswith("cc_hierarchy_mode_"):
            continue
        # The field NAME carries the id, so it is attacker-controlled form input
        # like any other. Reuse the sidecar's own bound rather than inventing a
        # second one: it rejects anything that will not fit Calibre's signed
        # INTEGER key, which is also what the cc_value_order table uses.
        column_id = cc_sidecar.parse_column_id(field[len("cc_hierarchy_mode_"):])
        if column_id is None:
            log.error("Ignoring malformed custom-column id in %r", field)
            continue
        if value == "hierarchical":
            verdict = True
        elif value == "flat":
            verdict = False
        elif value in ("auto", ""):
            verdict = None
        else:
            log.error("Ignoring unknown custom-column hierarchy mode %r for id %s",
                      value, column_id)
            continue
        if not cc_sidecar.set_hierarchy_verdict(column_id, verdict):
            failed += 1
    if not failed:
        return []
    return [_("Could not save the custom column hierarchy setting for {count} "
              "column(s).").format(count=failed)]


class SettingRefused(ValueError):
    """A submitted setting can't be stored; the text says why, ``key`` which one."""

    def __init__(self, message, key=None):
        super().__init__(message)
        self.key = key


@admi.route("/admin/viewconfig", methods=["POST"])
@user_login_required
@admin_required
def update_view_configuration():
    try:
        notes = save_view_configuration(request.form)
    except SettingRefused as refused:
        draft = _view_configuration_draft(request.form)
        if refused.key == "config_opds_filename_template":
            return view_configuration(opds_filename_template=request.form[refused.key],
                                      opds_filename_error=str(refused), draft_config=draft)
        flash(str(refused), category="error")
        return view_configuration(draft_config=draft)
    for note in notes:
        flash(note, category="error")
    flash(_("Calibre-Web NextGen configuration updated"), category="success")
    before_request()

    return view_configuration()


def save_view_configuration(form):
    """Store the fields of the classic Display page; the new UI saves through it too.

    Everything is checked before anything changes, or ``SettingRefused`` is raised.
    Returns what did not work although the settings are saved.
    """
    notes = []
    to_save = form.to_dict()

    if "config_opds_filename_template" in to_save:
        try:
            validate_opds_filename_template(to_save["config_opds_filename_template"])
        except ValueError as error:
            raise SettingRefused(_("Invalid OPDS filename template: %(error)s", error=str(error)),
                                 "config_opds_filename_template") from None

    # Validate a switch to Boolean restrictions before changing any settings:
    # these persisted fields are comma-separated literals, so silently changing
    # their meaning would either hide the whole library (fail-closed) or damage
    # existing restrictions. Keep every saved value intact and require the
    # administrator to correct or clear incompatible entries first.
    selected_restriction_column = to_save.get("config_restricted_column", "0")
    if (restricted_column_datatype(selected_restriction_column) == "bool"
            and str(selected_restriction_column) != str(config.config_restricted_column)
            and not boolean_restrictions_compatible()):
        raise SettingRefused(_("Cannot select this Boolean column until incompatible global and user restrictions are corrected or cleared."))

    for key in ("config_columns_to_ignore", "config_title_regex"):
        if to_save.get(key, getattr(config, key, "")) != getattr(config, key, ""):
            try:
                re.compile(to_save[key])
            except re.error as error:
                raise SettingRefused(_("“%(text)s” is not a valid regular expression: %(error)s",
                                       text=to_save[key], error=str(error)), key) from None

    # This settings card is optional on legacy/partial POST clients. Validate
    # its complete submitted value before mutating any other configuration.
    support_settings_submitted = form.get("support_settings_present") == "1"
    support_url = support_label = None
    if support_settings_submitted:
        try:
            support_url, support_label = validate_support_settings(
                form.get("config_support_url", ""),
                form.get("config_support_label", ""),
            )
        except ValueError:
            raise SettingRefused(_("Support settings were not saved. Use an HTTP or HTTPS URL without credentials, with a URL up to 2048 characters and a label up to 80 characters.")) from None

    sidebar_links = None
    if "config_sidebar_links" in form:
        try:
            sidebar_links = validate_links_text(form["config_sidebar_links"])
        except ValueError:
            raise SettingRefused(_("The sidebar links were not saved. Write each one as a name, a | and an address that starts with http://, https:// or /.")) from None

    # Validate both presets before any other form fields mutate the config.
    # This keeps a stale/manual POST from partially applying unrelated settings.
    try:
        font_updates = validate_default_font_updates(to_save)
    except ValueError as ex:
        raise SettingRefused(_("Invalid default body font option") if "body" in str(ex)
                             else _("Invalid default display font option")) from None

    if not check_valid_read_column(to_save.get("config_read_column", "0")):
        raise SettingRefused(_("Invalid Read Column"))

    page_count_column = to_save.get("config_page_count_column", "0")
    if not page_count_column.isdecimal() or not page_counts.is_choice(calibre_db, int(page_count_column)):
        raise SettingRefused(_("Invalid page count column"))

    if not check_valid_restricted_column(to_save.get("config_restricted_column", "0")):
        raise SettingRefused(_("Invalid Restricted Column"))

    _config_string(to_save, "config_calibre_web_title")
    _config_string(to_save, "config_columns_to_ignore")
    # Preserve valid choices across temporary hides and invalid ignore patterns.
    persist_configured_columns(
        config,
        form.getlist("config_sortable_custom_columns"),
        load_eligible_columns(),
    )
    if _config_string(to_save, "config_title_regex"):
        # title_sort UDF reads ``CalibreDB.config.config_title_regex`` at
        # call time via closure in ``_register_sqlite_udfs``; updating the
        # config object is sufficient — no per-connection re-registration.
        db.CalibreDB.update_config(config)
        # New regex only changes title_sort() output going forward; existing
        # books keep their previously-stored ``sort`` column (the metadata.db
        # trigger recomputes it only when a title changes), so listings stay
        # in the old order until each book is edited. Recompute the whole
        # library now, like Calibre desktop does on a regex change. (#522)
        try:
            updated = calibre_db.reapply_title_sort()
            log.info("Title-sort regex changed; recomputed sort for %s books", updated)
        except Exception as ex:
            log.error("Title-sort recompute failed: %s", ex)
            notes.append(_("The title-sort rule was saved, but reordering the existing "
                           "library failed — books may keep their previous order until "
                           "you retry or edit them."))

    if "sort_settings_present" in to_save:
        _config_checkbox(to_save, "config_author_sort_as_written")
        _config_checkbox(to_save, "config_ignore_file_sort")

    if "own_ratings_present" in to_save:
        _config_checkbox(to_save, "config_hide_own_ratings")

    _config_int(to_save, "config_read_column")
    _config_int(to_save, "config_page_count_column")
    _config_int(to_save, "config_restricted_column")

    _config_int(to_save, "config_theme")
    _config_int(to_save, "config_random_books")
    _config_int(to_save, "config_books_per_page")
    _config_int(to_save, "config_authors_max")
    _config_string(to_save, "config_default_language")
    _config_string(to_save, "config_default_locale")
    for key, value in font_updates.items():
        setattr(config, key, value)
    _config_string(to_save, "config_opds_default_locale")
    _config_string(to_save, "config_opds_filename_template")
    # An unticked box is not sent, so ask for the field beside it on the page.
    if "config_opds_filename_template" in to_save:
        _config_checkbox(to_save, "config_crosspoint_pictures")

    # Fork #463 (@Andrew-H2O): site-wide appearance settings live on the UI
    # Configuration page, not buried under Logfile Configuration on the Basic
    # page where they were originally added.
    # Fork #225 (@froggybottomboys): admin-set server-wide announcement banner.
    _config_string(to_save, "config_server_announcement")
    # Fork #323 (@olskar): admin-set custom CSS injected site-wide.
    _config_string(to_save, "config_custom_css")

    config.config_default_role = constants.new_account_roles(constants.selected_roles(to_save))

    config.config_default_show = sum(int(k[5:]) for k in to_save if k.startswith('show_') and not k.startswith('show_magic_shelf_') and not k.startswith('show_custom_shelf_'))
    if "Show_detail_random" in to_save:
        config.config_default_show |= constants.DETAIL_RANDOM

    if support_settings_submitted:
        config.config_show_project_support = "config_show_project_support" in form
        config.config_support_url = support_url
        config.config_support_label = support_label
    if sidebar_links is not None:
        config.config_sidebar_links = sidebar_links

    notes += _save_cc_hierarchy_verdicts(form)
    config.save()
    log.debug("Calibre-Web NextGen configuration updated")
    return notes


@admi.route("/ajax/loaddialogtexts/<element_id>", methods=['POST'])
@user_login_required
def load_dialogtexts(element_id):
    texts = {"header": "", "main": "", "valid": 1}
    if element_id == "config_delete_kobo_token":
        texts["main"] = _('Do you really want to delete the Kobo Token?')
    elif element_id == "btndeletedomain":
        texts["main"] = _('Do you really want to delete this domain?')
    elif element_id == "btndeluser":
        texts["main"] = _('Do you really want to delete this user?')
    elif element_id == "delete_shelf":
        texts["main"] = _('Are you sure you want to delete this shelf?')
    elif element_id == "select_locale":
        texts["main"] = _('Are you sure you want to change locales of selected user(s)?')
    elif element_id == "select_default_language":
        texts["main"] = _('Are you sure you want to change visible book languages for selected user(s)?')
    elif element_id == "role":
        texts["main"] = _('Are you sure you want to change the selected role for the selected user(s)?')
    elif element_id == "restrictions":
        texts["main"] = _('Are you sure you want to change the selected restrictions for the selected user(s)?')
    elif element_id == "sidebar_view":
        texts["main"] = _('Are you sure you want to change the selected visibility restrictions '
                          'for the selected user(s)?')
    elif element_id in ("kobo_only_shelves_sync", "opds_shelves_newest_first"):
        texts["main"] = _('Are you sure you want to change shelf sync behavior for the selected user(s)?')
    elif element_id == "opds_only_shelves_sync":
        texts["main"] = _('Are you sure you want to change OPDS shelf exposure for the selected user(s)?')
    elif element_id == "db_submit":
        texts["main"] = _('Are you sure you want to change Calibre library location?')
    elif element_id == "admin_refresh_cover_cache":
        texts["main"] = _('Calibre-Web NextGen will search for updated Covers '
                          'and update Cover Thumbnails, this may take a while?')
    elif element_id == "btnfullsync":
        texts["main"] = _("Are you sure you want delete Calibre-Web NextGen's sync database "
                          "to force a full sync with your Kobo Reader?")
    return json.dumps(texts)


@admi.route("/ajax/editdomain/<int:allow>", methods=['POST'])
@user_login_required
@admin_required
def edit_domain(allow):
    # POST /post
    # name:  'username',  //name of field (column in db)
    # pk:    1            //primary key (record id)
    # value: 'superuser!' //new value
    vals = request.form.to_dict()
    answer = ub.session.query(ub.Registration).filter(ub.Registration.id == vals['pk']).first()
    answer.domain = vals['value'].replace('*', '%').replace('?', '_').lower()
    # #1318: x-editable takes any 2xx as "saved" and paints the new value into
    # the table, so a rolled-back edit used to leave the admin looking at a
    # domain rule that is not in the database.
    if not ub.session_commit("Registering Domains edited {}".format(answer.domain)):
        return "", 500
    return ""


@admi.route("/ajax/adddomain/<int:allow>", methods=['POST'])
@user_login_required
@admin_required
def add_domain(allow):
    domain_name = request.form.to_dict()['domainname'].replace('*', '%').replace('?', '_').lower()
    check = ub.session.query(ub.Registration).filter(ub.Registration.domain == domain_name) \
        .filter(ub.Registration.allow == allow).first()
    if not check:
        new_domain = ub.Registration(domain=domain_name, allow=allow)
        ub.session.add(new_domain)
        ub.session_commit("Registering Domains added {}".format(domain_name))
    return ""


@admi.route("/ajax/deletedomain", methods=['POST'])
@user_login_required
@admin_required
def delete_domain():
    try:
        domain_id = request.form.to_dict()['domainid'].replace('*', '%').replace('?', '_').lower()
        ub.session.query(ub.Registration).filter(ub.Registration.id == domain_id).delete()
        ub.session_commit("Registering Domains deleted {}".format(domain_id))
        # If last domain was deleted, add all domains by default
        if not ub.session.query(ub.Registration).filter(ub.Registration.allow == 1).count():
            new_domain = ub.Registration(domain="%.%", allow=1)
            ub.session.add(new_domain)
            ub.session_commit("Last Registering Domain deleted, added *.* as default")
    except KeyError:
        pass
    return ""


@admi.route("/ajax/domainlist/<int:allow>")
@user_login_required
@admin_required
def list_domain(allow):
    answer = ub.session.query(ub.Registration).filter(ub.Registration.allow == allow).all()
    json_dumps = json.dumps([{"domain": r.domain.replace('%', '*').replace('_', '?'), "id": r.id} for r in answer])
    js = json.dumps(json_dumps.replace('"', "'")).strip('"')
    response = make_response(js.replace("'", '"'))
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


@admi.route("/ajax/editrestriction/<int:res_type>", defaults={"user_id": 0}, methods=['POST'])
@admi.route("/ajax/editrestriction/<int:res_type>/<int:user_id>", methods=['POST'])
@user_login_required
@admin_required
def edit_restriction(res_type, user_id):
    element = request.form.to_dict()
    if res_type in (1, 3) and restricted_column_datatype(
            config.config_restricted_column) == "bool":
        try:
            element["Element"] = _canonical_boolean_restriction(element["Element"])
        except (KeyError, ValueError) as ex:
            return str(ex), 400
    if element['id'].startswith('a'):
        if res_type == 0:  # Tags as template
            elementlist = config.list_allowed_tags()
            elementlist[int(element['id'][1:])] = element['Element']
            config.config_allowed_tags = ','.join(elementlist)
            config.save()
        if res_type == 1:  # CustomC
            elementlist = config.list_allowed_column_values()
            elementlist[int(element['id'][1:])] = element['Element']
            config.config_allowed_column_value = ','.join(elementlist)
            config.save()
        if res_type == 2:  # Tags per user
            if isinstance(user_id, int):
                usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
            else:
                usr = current_user
            elementlist = usr.list_allowed_tags()
            elementlist[int(element['id'][1:])] = element['Element']
            usr.allowed_tags = ','.join(elementlist)
            ub.session_commit("Changed allowed tags of user {} to {}".format(usr.name, usr.allowed_tags))
        if res_type == 3:  # CColumn per user
            if isinstance(user_id, int):
                usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
            else:
                usr = current_user
            elementlist = usr.list_allowed_column_values()
            elementlist[int(element['id'][1:])] = element['Element']
            usr.allowed_column_value = ','.join(elementlist)
            ub.session_commit("Changed allowed columns of user {} to {}".format(usr.name, usr.allowed_column_value))
    if element['id'].startswith('d'):
        if res_type == 0:  # Tags as template
            elementlist = config.list_denied_tags()
            elementlist[int(element['id'][1:])] = element['Element']
            config.config_denied_tags = ','.join(elementlist)
            config.save()
        if res_type == 1:  # CustomC
            elementlist = config.list_denied_column_values()
            elementlist[int(element['id'][1:])] = element['Element']
            config.config_denied_column_value = ','.join(elementlist)
            config.save()
        if res_type == 2:  # Tags per user
            if isinstance(user_id, int):
                usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
            else:
                usr = current_user
            elementlist = usr.list_denied_tags()
            elementlist[int(element['id'][1:])] = element['Element']
            usr.denied_tags = ','.join(elementlist)
            ub.session_commit("Changed denied tags of user {} to {}".format(usr.name, usr.denied_tags))
        if res_type == 3:  # CColumn per user
            if isinstance(user_id, int):
                usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
            else:
                usr = current_user
            elementlist = usr.list_denied_column_values()
            elementlist[int(element['id'][1:])] = element['Element']
            usr.denied_column_value = ','.join(elementlist)
            ub.session_commit("Changed denied columns of user {} to {}".format(usr.name, usr.denied_column_value))
    return ""


@admi.route("/ajax/addrestriction/<int:res_type>", methods=['POST'])
@user_login_required
@admin_required
def add_user_0_restriction(res_type):
    return add_restriction(res_type, 0)


@admi.route("/ajax/addrestriction/<int:res_type>/<int:user_id>", methods=['POST'])
@user_login_required
@admin_required
def add_restriction(res_type, user_id):
    element = request.form.to_dict()
    if res_type in (1, 3) and restricted_column_datatype(
            config.config_restricted_column) == "bool":
        try:
            element["add_element"] = _canonical_boolean_restriction(element["add_element"])
        except (KeyError, ValueError) as ex:
            return str(ex), 400
    if res_type == 0:  # Tags as template
        if 'submit_allow' in element:
            config.config_allowed_tags = restriction_addition(element, config.list_allowed_tags)
            config.save()
        elif 'submit_deny' in element:
            config.config_denied_tags = restriction_addition(element, config.list_denied_tags)
            config.save()
    if res_type == 1:  # CCustom as template
        if 'submit_allow' in element:
            config.config_allowed_column_value = restriction_addition(element, config.list_allowed_column_values)
            config.save()
        elif 'submit_deny' in element:
            config.config_denied_column_value = restriction_addition(element, config.list_denied_column_values)
            config.save()
    if res_type == 2:  # Tags per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        else:
            usr = current_user
        if 'submit_allow' in element:
            usr.allowed_tags = restriction_addition(element, usr.list_allowed_tags)
            ub.session_commit("Changed allowed tags of user {} to {}".format(usr.name, usr.list_allowed_tags()))
        elif 'submit_deny' in element:
            usr.denied_tags = restriction_addition(element, usr.list_denied_tags)
            ub.session_commit("Changed denied tags of user {} to {}".format(usr.name, usr.list_denied_tags()))
    if res_type == 3:  # CustomC per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        else:
            usr = current_user
        if 'submit_allow' in element:
            usr.allowed_column_value = restriction_addition(element, usr.list_allowed_column_values)
            ub.session_commit("Changed allowed columns of user {} to {}".format(usr.name, usr.list_allowed_column_values()))
        elif 'submit_deny' in element:
            usr.denied_column_value = restriction_addition(element, usr.list_denied_column_values)
            ub.session_commit("Changed denied columns of user {} to {}".format(usr.name, usr.list_denied_column_values()))
    return ""


@admi.route("/ajax/deleterestriction/<int:res_type>", methods=['POST'])
@user_login_required
@admin_required
def delete_user_0_restriction(res_type):
    return delete_restriction(res_type, 0)


@admi.route("/ajax/deleterestriction/<int:res_type>/<int:user_id>", methods=['POST'])
@user_login_required
@admin_required
def delete_restriction(res_type, user_id):
    element = request.form.to_dict()
    bool_column_restriction = (res_type in (1, 3) and restricted_column_datatype(
        config.config_restricted_column) == "bool")
    if res_type == 0:  # Tags as template
        if element['id'].startswith('a'):
            config.config_allowed_tags = restriction_deletion(element, config.list_allowed_tags)
            config.save()
        elif element['id'].startswith('d'):
            config.config_denied_tags = restriction_deletion(element, config.list_denied_tags)
            config.save()
    elif res_type == 1:  # CustomC as template
        if element['id'].startswith('a'):
            config.config_allowed_column_value = (
                restriction_delete_by_id(element, config.list_allowed_column_values)
                if bool_column_restriction else
                restriction_deletion(element, config.list_allowed_column_values))
            config.save()
        elif element['id'].startswith('d'):
            config.config_denied_column_value = (
                restriction_delete_by_id(element, config.list_denied_column_values)
                if bool_column_restriction else
                restriction_deletion(element, config.list_denied_column_values))
            config.save()
    elif res_type == 2:  # Tags per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        else:
            usr = current_user
        if element['id'].startswith('a'):
            usr.allowed_tags = restriction_deletion(element, usr.list_allowed_tags)
            ub.session_commit("Deleted allowed tags of user {}: {}".format(usr.name, element['Element']))
        elif element['id'].startswith('d'):
            usr.denied_tags = restriction_deletion(element, usr.list_denied_tags)
            ub.session_commit("Deleted denied tag of user {}: {}".format(usr.name, element['Element']))
    elif res_type == 3:  # Columns per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()
        else:
            usr = current_user
        if element['id'].startswith('a'):
            usr.allowed_column_value = (
                restriction_delete_by_id(element, usr.list_allowed_column_values)
                if bool_column_restriction else
                restriction_deletion(element, usr.list_allowed_column_values))
            ub.session_commit("Deleted allowed columns of user {}: {}".format(usr.name, usr.list_allowed_column_values()))

        elif element['id'].startswith('d'):
            usr.denied_column_value = (
                restriction_delete_by_id(element, usr.list_denied_column_values)
                if bool_column_restriction else
                restriction_deletion(element, usr.list_denied_column_values))
            ub.session_commit("Deleted denied columns of user {}: {}".format(usr.name, usr.list_denied_column_values()))
    return ""


@admi.route("/ajax/listrestriction/<int:res_type>", defaults={"user_id": 0})
@admi.route("/ajax/listrestriction/<int:res_type>/<int:user_id>")
@user_login_required
@admin_required
def list_restriction(res_type, user_id):
    is_bool_column = (res_type in (1, 3) and restricted_column_datatype(
        config.config_restricted_column) == "bool")
    if res_type == 0:  # Tags as template
        restrict = [{'Element': x, 'type': _('Deny'), 'id': 'd' + str(i)}
                    for i, x in enumerate(config.list_denied_tags()) if x != '']
        allow = [{'Element': x, 'type': _('Allow'), 'id': 'a' + str(i)}
                 for i, x in enumerate(config.list_allowed_tags()) if x != '']
        json_dumps = restrict + allow
    elif res_type == 1:  # CustomC as template
        restrict = [{'Element': display_boolean_restriction(x, is_bool_column), 'type': _('Deny'), 'id': 'd' + str(i)}
                    for i, x in enumerate(config.list_denied_column_values()) if x != '']
        allow = [{'Element': display_boolean_restriction(x, is_bool_column), 'type': _('Allow'), 'id': 'a' + str(i)}
                 for i, x in enumerate(config.list_allowed_column_values()) if x != '']
        json_dumps = restrict + allow
    elif res_type == 2:  # Tags per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
        else:
            usr = current_user
        restrict = [{'Element': x, 'type': _('Deny'), 'id': 'd' + str(i)}
                    for i, x in enumerate(usr.list_denied_tags()) if x != '']
        allow = [{'Element': x, 'type': _('Allow'), 'id': 'a' + str(i)}
                 for i, x in enumerate(usr.list_allowed_tags()) if x != '']
        json_dumps = restrict + allow
    elif res_type == 3:  # CustomC per user
        if isinstance(user_id, int):
            usr = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
        else:
            usr = current_user
        restrict = [{'Element': display_boolean_restriction(x, is_bool_column), 'type': _('Deny'), 'id': 'd' + str(i)}
                    for i, x in enumerate(usr.list_denied_column_values()) if x != '']
        allow = [{'Element': display_boolean_restriction(x, is_bool_column), 'type': _('Allow'), 'id': 'a' + str(i)}
                 for i, x in enumerate(usr.list_allowed_column_values()) if x != '']
        json_dumps = restrict + allow
    else:
        json_dumps = ""
    js = json.dumps(json_dumps)
    response = make_response(js)
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    return response


@admi.route("/ajax/fullsync", methods=["POST"])
@user_login_required
def ajax_self_fullsync():
    return do_full_kobo_sync(current_user.id)


@admi.route("/ajax/fullsync/<int:userid>", methods=["POST"])
@user_login_required
@admin_required
def ajax_fullsync(userid):
    return do_full_kobo_sync(userid)


@admi.route("/ajax/pathchooser/")
@user_login_required
@admin_required
def ajax_pathchooser():
    return pathchooser()


def do_full_kobo_sync(userid):
    count, _committed = reset_kobo_sync_state(userid)
    message = _("{} sync entries deleted").format(count)
    return Response(json.dumps([{"type": "success", "message": message}]), mimetype='application/json')


def reset_kobo_sync_state(userid):
    """Forget what every one of the user's Kobos has been sent.

    The next sync then delivers the whole library again, each book as New.
    Returns ``(synced_book_rows_deleted, committed)``; shared by the classic
    profile button and the SPA device page (#2334).
    """
    device_ids = ub.session.query(ub.Device.id).filter(
        ub.Device.user_id == userid).scalar_subquery()
    ub.session.query(ub.KoboDeviceBookEntitlement).filter(
        ub.KoboDeviceBookEntitlement.device_id.in_(device_ids),
    ).delete(synchronize_session=False)
    ub.session.query(ub.KoboDeviceDeletedEntitlement).filter(
        ub.KoboDeviceDeletedEntitlement.device_id.in_(device_ids),
    ).delete(synchronize_session=False)
    # A reset has already decided that everything goes out New.  Leave every
    # Kobo sealed and audited, or the next sync's one-time audit would turn a
    # saved reading position into a row that announces its book Changed.
    from .kobo import ENTITLEMENT_CLASSIFICATION_VERSION
    kobo_ids = [row.id for row in ub.session.query(ub.Device.id).filter(
        ub.Device.user_id == userid, ub.Device.kind == "kobo",
    ).all()]
    kobo_sync_status.mark_device_entitlement_ledgers_seeded(kobo_ids)
    kobo_sync_status.mark_device_entitlement_classification(
        kobo_ids, ENTITLEMENT_CLASSIFICATION_VERSION,
    )
    ub.session.query(ub.KoboDevicePendingSyncPage).filter(
        ub.KoboDevicePendingSyncPage.device_id.in_(device_ids),
    ).delete(synchronize_session=False)
    count = ub.session.query(ub.KoboSyncedBooks).filter(userid == ub.KoboSyncedBooks.user_id).delete()
    committed = ub.session_commit("Kobo full sync: {} sync entries deleted for user {}".format(count, userid))
    return count, committed


@admi.route("/ajax/kobo_resend/<int:userid>/<int:bookid>", methods=["POST"])
@user_login_required
def ajax_kobo_resend(userid, bookid):
    # Same IDOR guard as the Kobo token routes: a user may act only on their
    # own device state, while admins retain the existing targeted action.
    if current_user.id != userid and not current_user.role_admin():
        abort(403)
    return do_kobo_resend(userid, bookid)


def do_kobo_resend(userid, bookid):
    # Re-deliver one book to the user's Kobos on the next sync.  Clearing its
    # ledger rows is enough: the sync's recovery arm reselects a book missing
    # from a Kobo's ledger wherever the cursor sits, and classifies it New.
    # Never touch Books.last_modified: that clock is the library's, and every
    # other account's Kobo holding the book would get it as Changed.  Run the
    # one-time upgrade audit first: run later, it would give a book with a
    # saved reading position a sentinel row and announce it Changed, which a
    # reader that no longer holds the book can drop.
    from .kobo import (_migrate_device_entitlement_classification,
                       _seed_existing_device_entitlement_ledgers)
    book = calibre_db.session.query(db.Books).filter(db.Books.id == bookid).first()
    if book is None:
        message = _("Book {} not found").format(bookid)
        return Response(json.dumps([{"type": "danger", "message": message}]),
                        mimetype='application/json')
    if (not _seed_existing_device_entitlement_ledgers(userid)
            or not _migrate_device_entitlement_classification(userid)):
        abort(503)
    device_ids = ub.session.query(ub.Device.id).filter(
        ub.Device.user_id == userid,
    ).scalar_subquery()
    ledger_deleted = ub.session.query(ub.KoboDeviceBookEntitlement).filter(
        ub.KoboDeviceBookEntitlement.device_id.in_(device_ids),
        ub.KoboDeviceBookEntitlement.book_id == bookid,
    ).delete(synchronize_session=False)
    # The bounded pending body may contain this book. It cannot be rewritten
    # without violating byte-identical retry, so invalidate the user's page and
    # let the next request build a fresh NewEntitlement after the ledger clear.
    ub.session.query(ub.KoboDevicePendingSyncPage).filter(
        ub.KoboDevicePendingSyncPage.device_id.in_(device_ids),
    ).delete(synchronize_session=False)
    deleted = ub.session.query(ub.KoboSyncedBooks).filter(
        ub.KoboSyncedBooks.user_id == userid,
        ub.KoboSyncedBooks.book_id == bookid,
    ).delete()
    if deleted or ledger_deleted:
        message = _("Cleared sync state for book {0} (user {1}); the device "
                    "will re-receive the book on next sync").format(bookid, userid)
    else:
        message = _("Book {0} was not in the sync record for user {1}; the "
                    "device will receive it on next sync").format(bookid, userid)
    ub.session_commit(message)
    return Response(json.dumps([{"type": "success", "message": message}]),
                    mimetype='application/json')


_KOBO_RECONCILE_TOKEN_SALT = "kobo-stranded-entitlement-preview"
_KOBO_RECONCILE_TOKEN_MAX_AGE = 30 * 60


def _kobo_reconcile_serializer():
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"], salt=_KOBO_RECONCILE_TOKEN_SALT)


def _kobo_reconcile_user(user_id):
    return ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()


def _kobo_reconciliation_preview(user_id, scan):
    tombstone_uuids = {
        row.book_uuid for row in
        ub.session.query(ub.KoboDeletedBook.book_uuid).filter(
            ub.KoboDeletedBook.user_id == user_id).all()
    }
    synced_book_uuids = {
        row.book_uuid for row in
        ub.session.query(ub.KoboSyncedBooks.book_uuid).filter(
            ub.KoboSyncedBooks.user_id == user_id,
            ub.KoboSyncedBooks.book_uuid.isnot(None),
        ).all()
    }
    return build_reconciliation_preview(
        scan,
        existing_tombstone_uuids=tombstone_uuids,
        synced_book_uuids=synced_book_uuids,
        book_lookup=calibre_db.get_book_by_uuid,
    )


def _render_kobo_reconcile(user, preview=None, confirmation_token=None,
                           result=None, error=None):
    return render_title_template(
        "kobo_reconcile.html",
        user=user,
        preview=preview,
        confirmation_token=confirmation_token,
        result=result,
        error=error,
        max_upload_mb=MAX_KOBO_DATABASE_UPLOAD_BYTES // (1024 * 1024),
        title=_("Reconcile deleted Kobo books for %(user)s", user=user.name),
        page="edituser",
    )


@admi.route("/admin/user/<int:user_id>/kobo-reconcile", methods=["GET", "POST"])
@user_login_required
@admin_required
def kobo_reconcile(user_id):
    user = _kobo_reconcile_user(user_id)
    if user is None or user.role_anonymous():
        abort(404)
    if request.method == "GET":
        return _render_kobo_reconcile(user)

    try:
        with temporary_kobo_database(
                request.files.get("file"), request.content_length or 0) as sqlite_path:
            scan = parse_kobo_device_books(sqlite_path)
    except KoboUploadError as upload_error:
        messages = {
            "no_file": _("Choose a KoboReader.sqlite file."),
            "not_sqlite": _("The uploaded file is not a SQLite database."),
            "too_large": _(
                "The file is larger than %(max)d MB.",
                max=MAX_KOBO_DATABASE_UPLOAD_BYTES // (1024 * 1024),
            ),
        }
        return _render_kobo_reconcile(user, error=messages[upload_error.code]), \
            upload_error.status_code
    except KoboContentDatabaseError as database_error:
        return _render_kobo_reconcile(user, error=str(database_error)), 400

    preview = _kobo_reconciliation_preview(user.id, scan)
    confirmation_token = None
    if preview.candidates:
        confirmation_token = _kobo_reconcile_serializer().dumps({
            "user_id": user.id,
            "books": [
                [book.uuid, book.title]
                for book in preview.candidates
            ],
        })
    return _render_kobo_reconcile(
        user, preview=preview, confirmation_token=confirmation_token)


@admi.route("/admin/user/<int:user_id>/kobo-reconcile/confirm", methods=["POST"])
@user_login_required
@admin_required
def kobo_reconcile_confirm(user_id):
    user = _kobo_reconcile_user(user_id)
    if user is None or user.role_anonymous():
        abort(404)
    try:
        payload = _kobo_reconcile_serializer().loads(
            request.form.get("confirmation_token", ""),
            max_age=_KOBO_RECONCILE_TOKEN_MAX_AGE,
        )
        if payload.get("user_id") != user.id:
            raise BadSignature("preview belongs to another user")
        preview_books = {
            str(book_uuid): ParsedKoboBook(uuid=str(book_uuid), title=str(title))
            for book_uuid, title in payload.get("books", [])
        }
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return _render_kobo_reconcile(
            user,
            error=_("This preview is invalid or expired. Upload the device database again."),
        ), 400

    selected_uuids = list(dict.fromkeys(request.form.getlist("book_uuid")))
    if not selected_uuids:
        return _render_kobo_reconcile(
            user, error=_("Select at least one book to archive.")), 400
    if any(book_uuid not in preview_books for book_uuid in selected_uuids):
        return _render_kobo_reconcile(
            user,
            error=_("The selected books do not match this preview. Upload the device database again."),
        ), 400
    candidates = tuple(preview_books[book_uuid] for book_uuid in selected_uuids)

    preview = _kobo_reconciliation_preview(user.id, scan_from_candidates(candidates))
    written = kobo_sync_status.record_user_book_deletions(
        user.id,
        [book.uuid for book in preview.candidates],
        session=ub.session,
    )
    result = {
        "written": written,
        "already_scheduled": preview.already_scheduled,
        "skipped_present": preview.skipped_present,
        "skipped_unresolved": preview.skipped_unresolved,
    }
    return _render_kobo_reconcile(user, result=result)


def _render_cover_flag_repair(preview=None, confirmation_token=None,
                              result=None, error=None):
    return render_title_template(
        "cover_flag_repair.html",
        preview=preview,
        confirmation_token=confirmation_token,
        result=result,
        error=error,
        gdrive=bool(config.config_use_google_drive),
        title=_("Restore missing covers"),
        page="admin",
    )


@admi.route("/admin/cover-flags", methods=["GET", "POST"])
@user_login_required
@admin_required
def cover_flag_repair_scan():
    if request.method == "GET":
        return _render_cover_flag_repair()
    if config.config_use_google_drive:
        return _render_cover_flag_repair(
            error=_("This is not available for Google Drive libraries.")), 400

    rows = cover_flag_repair.book_rows(calibre_db.session, db.Books)
    candidates = cover_flag_repair.find_candidates(rows, config.get_book_path())
    confirmation_token = None
    if candidates:
        confirmation_token = cover_flag_repair.make_token(
            current_app.config["SECRET_KEY"], candidates)
    return _render_cover_flag_repair(
        preview=candidates, confirmation_token=confirmation_token)


@admi.route("/admin/cover-flags/confirm", methods=["POST"])
@user_login_required
@admin_required
def cover_flag_repair_confirm():
    if config.config_use_google_drive:
        return _render_cover_flag_repair(
            error=_("This is not available for Google Drive libraries.")), 400
    try:
        preview_ids = cover_flag_repair.read_token(
            current_app.config["SECRET_KEY"], request.form.get("confirmation_token", ""))
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return _render_cover_flag_repair(
            error=_("This preview is invalid or expired. Scan the library again.")), 400

    try:
        selected_ids = cover_flag_repair.parse_selection(
            request.form.getlist("book_id"), preview_ids)
    except cover_flag_repair.SelectionError as selection_error:
        messages = {
            "empty": _("Select at least one book to restore."),
            "invalid": _("The selected books do not match this preview. Scan the library again."),
            "outside_preview": _("The selected books do not match this preview. Scan the library again."),
        }
        return _render_cover_flag_repair(error=messages[selection_error.code]), 400

    try:
        outcome = cover_flag_repair.apply_selection(
            calibre_db.session, db.Books, selected_ids, config.get_book_path(),
            write_lock=metadata_db_write_lock,
            on_fixed=helper.clear_cover_thumbnail_cache)
    except Exception as ex:
        log.error_or_exception(ex)
        return _render_cover_flag_repair(
            error=_("Could not update the library database. No covers were changed.")), 500
    log.info("Restored the cover flag on %d book(s); %d skipped",
             len(outcome.fixed), outcome.skipped)
    return _render_cover_flag_repair(
        result={"fixed": len(outcome.fixed), "skipped": outcome.skipped})


def check_valid_read_column(column):
    if column != "0":
        if not calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column) \
          .filter(and_(db.CustomColumns.datatype == 'bool', db.CustomColumns.mark_for_delete == 0)).all():
            return False
    return True


def check_valid_restricted_column(column):
    if column != "0":
        if not calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.id == column) \
          .filter(db.CustomColumns.datatype.in_(RESTRICTION_DATATYPES)) \
          .filter(db.CustomColumns.mark_for_delete == 0).all():
            return False
    return True


def restricted_column_datatype(column):
    """Return the active custom-column datatype selected for restrictions."""
    if not column or str(column) == "0":
        return None
    custom_column = calibre_db.session.query(db.CustomColumns).filter(
        db.CustomColumns.id == column,
        db.CustomColumns.mark_for_delete == 0,
    ).first()
    return custom_column.datatype if custom_column else None


def _canonical_boolean_restriction(value):
    token = normalize_bool_token(value)
    if token is None:
        raise ValueError(_("Boolean restrictions must be Yes, No, or Undefined."))
    return token


def _canonical_boolean_restrictions_csv(value):
    if value == "":
        return ""
    values = value.split(",")
    if not bool_tokens_valid(values):
        raise ValueError(_("Boolean restrictions must be Yes, No, or Undefined."))
    return ",".join(_canonical_boolean_restriction(item) for item in values)


def display_boolean_restriction(value, is_bool_column=None):
    """Show canonical Boolean tokens while preserving legacy bad values for repair."""
    if is_bool_column is None:
        is_bool_column = restricted_column_datatype(
            config.config_restricted_column) == "bool"
    if not is_bool_column:
        return value
    return normalize_bool_token(value) or value


def restriction_delete_by_id(element, list_func):
    """Delete a Boolean state by its stored list index, including legacy aliases."""
    values = list_func()
    if values == [""]:
        values = []
    index = int(element["id"][1:])
    if 0 <= index < len(values):
        del values[index]
    return ",".join(values)


def boolean_restrictions_compatible():
    """Whether every saved global and user restriction is a Boolean state."""
    if not all(bool_tokens_valid(values) for values in (
            config.list_allowed_column_values(),
            config.list_denied_column_values())):
        return False
    users = ub.session.query(ub.User.allowed_column_value,
                             ub.User.denied_column_value).all()
    return all(bool_tokens_valid(allowed) and bool_tokens_valid(denied)
               for allowed, denied in users)


def restriction_addition(element, list_func):
    elementlist = list_func()
    if elementlist == ['']:
        elementlist = []
    if element['add_element'] not in elementlist:
        elementlist += [element['add_element']]
    return ','.join(elementlist)


def restriction_deletion(element, list_func):
    elementlist = list_func()
    if element['Element'] in elementlist:
        elementlist.remove(element['Element'])
    return ','.join(elementlist)


def prepare_tags(user, action, tags_name, id_list):
    if "tags" in tags_name:
        tags = calibre_db.session.query(db.Tags).filter(db.Tags.id.in_(id_list)).all()
        if not tags:
            raise Exception(_("Tag not found"))
        new_tags_list = [x.name for x in tags]
    else:
        if restricted_column_datatype(config.config_restricted_column) == "bool":
            new_tags_list = [_canonical_boolean_restriction(value) for value in id_list]
        else:
            try:
                tags = calibre_db.session.query(db.cc_classes[config.config_restricted_column]) \
                    .filter(db.cc_classes[config.config_restricted_column].id.in_(id_list)).all()
            except (KeyError, AttributeError, IndexError):
                log.error("Custom Column No.{} does not exist in calibre database".format(
                    config.config_restricted_column))
                raise Exception(_("Custom Column No.%(column)d does not exist in calibre database",
                        column=config.config_restricted_column))
            new_tags_list = [x.value for x in tags]
    saved_tags_list = user.__dict__[tags_name].split(",") if len(user.__dict__[tags_name]) else []
    if action == "remove":
        saved_tags_list = [x for x in saved_tags_list if x not in new_tags_list]
    elif action == "add":
        saved_tags_list.extend(x for x in new_tags_list if x not in saved_tags_list)
    else:
        raise Exception(_("Invalid Action"))
    return ",".join(saved_tags_list)


def get_drives(current):
    drive_letters = []
    for d in string.ascii_uppercase:
        if os.path.exists('{}:'.format(d)) and current[0].lower() != d.lower():
            drive = "{}:\\".format(d)
            data = {"name": drive, "fullpath": drive, "type": "dir", "size": "", "sort": "_" + drive.lower()}
            drive_letters.append(data)
    return drive_letters


def pathchooser():
    browse_for = "folder"
    folder_only = request.args.get('folder', False) == "true"
    file_filter = request.args.get('filter', "")
    path = os.path.normpath(request.args.get('path', ""))

    if os.path.isfile(path):
        old_file = path
        path = os.path.dirname(path)
    else:
        old_file = ""

    absolute = False

    if os.path.isdir(path):
        cwd = os.path.realpath(path)
        absolute = True
    else:
        cwd = os.getcwd()

    cwd = os.path.normpath(os.path.realpath(cwd))
    parent_dir = os.path.dirname(cwd)
    if not absolute:
        if os.path.realpath(cwd) == os.path.realpath("/"):
            cwd = os.path.relpath(cwd)
        else:
            cwd = os.path.relpath(cwd) + os.path.sep
        parent_dir = os.path.relpath(parent_dir) + os.path.sep

    files = []
    if os.path.realpath(cwd) == os.path.realpath("/") \
            or (sys.platform == "win32" and os.path.realpath(cwd)[1:] == os.path.realpath("/")[1:]):
        # we are in root
        parent_dir = ""
        if sys.platform == "win32":
            files = get_drives(cwd)

    try:
        folders = os.listdir(cwd)
    except Exception:
        folders = []

    for f in folders:
        try:
            sanitized_f = str(Markup.escape(f))
            data = {"name": sanitized_f, "fullpath": os.path.join(cwd, sanitized_f)}
            data["sort"] = data["fullpath"].lower()
        except Exception:
            continue

        if os.path.isfile(os.path.join(cwd, f)):
            if folder_only:
                continue
            if file_filter != "" and file_filter != f:
                continue
            data["type"] = "file"
            data["size"] = os.path.getsize(os.path.join(cwd, f))

            power = 0
            while (data["size"] >> 10) > 0.3:
                power += 1
                data["size"] >>= 10
            units = ("", "K", "M", "G", "T")
            data["size"] = str(data["size"]) + " " + units[power] + "Byte"
        else:
            data["type"] = "dir"
            data["size"] = ""

        files.append(data)

    files = sorted(files, key=operator.itemgetter("type", "sort"))

    context = {
        "cwd": cwd,
        "files": files,
        "parentdir": parent_dir,
        "type": browse_for,
        "oldfile": old_file,
        "absolute": absolute,
    }
    return json.dumps(context)


def _config_int(to_save, x, func=int):
    return config.set_from_dictionary(to_save, x, func)


def _config_checkbox(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: y == "on", False)


def _config_checkbox_int(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: 1 if (y == "on") else 0, 0)


def _cloudflare_access_error(to_save):
    """Check the submitted Cloudflare Access fields. Return an error message, or None.

    This only reads. A refused save does not roll back values already set on config,
    so the fields are validated here before _config_string applies them.
    """
    team = strip_whitespaces(to_save.get("config_reverse_proxy_access_team_domain",
                                         config.config_reverse_proxy_access_team_domain) or "")
    aud = strip_whitespaces(to_save.get("config_reverse_proxy_access_aud",
                                        config.config_reverse_proxy_access_aud) or "")
    if bool(team) != bool(aud):
        return _('Cloudflare Access verification needs both a team domain and an AUD tag')
    # A wrong team domain would refuse every header login, so check it can serve
    # signing keys before saving. Only when it changed, so other saves don't call out.
    if team and team != (config.config_reverse_proxy_access_team_domain or ""):
        from . import cloudflare_access
        # Cloudflare serves the keys over http too, but its tokens name the https
        # address as issuer, so an http team domain would pass here and refuse every login.
        if not cloudflare_access.normalize_team_domain(team).lower().startswith("https://"):
            return _('The Cloudflare Access team domain must start with https://')
        problem = cloudflare_access.team_domain_problem(team)
        if problem:
            return _('Could not get signing keys from that Cloudflare Access team domain: %(error)s', error=problem)
    return None


def _config_string(to_save, x):
    return config.set_from_dictionary(to_save, x, lambda y: strip_whitespaces(y) if y else y)


def _configuration_gdrive_helper(to_save):
    gdrive_error = None
    if to_save.get("config_use_google_drive"):
        gdrive_secrets = {}

        if not os.path.isfile(gdriveutils.SETTINGS_YAML):
            config.config_use_google_drive = False

        if gdrive_support:
            gdrive_error = gdriveutils.get_error_text(gdrive_secrets)
        if "config_use_google_drive" in to_save and not config.config_use_google_drive and not gdrive_error:
            with open(gdriveutils.CLIENT_SECRETS, 'r') as settings:
                gdrive_secrets = json.load(settings)['web']
            if not gdrive_secrets:
                return _configuration_result(_('client_secrets.json Is Not Configured For Web Application'))
            gdriveutils.update_settings(
                gdrive_secrets['client_id'],
                gdrive_secrets['client_secret'],
                gdrive_secrets['redirect_uris'][0]
            )

    # always show Google Drive settings, but in case of error deny support
    new_gdrive_value = (not gdrive_error) and ("config_use_google_drive" in to_save)
    if config.config_use_google_drive and not new_gdrive_value:
        config.config_google_drive_watch_changes_response = {}
    config.config_use_google_drive = new_gdrive_value
    if _config_string(to_save, "config_google_drive_folder"):
        gdriveutils.deleteDatabaseOnChange()
    return gdrive_error


def _configuration_oauth_helper(to_save):
    reboot_required = False

    for element in oauth_bb.get_oauth_blueprints():
        update = {}
        if element["provider_name"] == "generic":
            if element.get("environment_managed"):
                # Deployment owns every Generic OIDC setting, including the
                # secret and activation state. Ignore even forged POST values.
                continue
            if to_save["config_generic_oauth_client_id"] != element["oauth_client_id"]:
                reboot_required = True
                update["oauth_client_id"] = to_save["config_generic_oauth_client_id"]
            if to_save["config_generic_oauth_client_secret"] != element["oauth_client_secret"]:
                reboot_required = True
                update["oauth_client_secret"] = to_save["config_generic_oauth_client_secret"]

            # Handle metadata URL (takes precedence over manual configuration)
            metadata_url = to_save.get("config_generic_oauth_metadata_url", "")
            if metadata_url != element.get("metadata_url", ""):
                reboot_required = True
                update["metadata_url"] = metadata_url

                # If metadata URL is provided, try to fetch endpoints
                if metadata_url:
                    try:
                        resp = requests.get(metadata_url, timeout=3, verify=constants.OAUTH_SSL_STRICT)
                        if resp.status_code == 200:
                            data = resp.json()
                            update["oauth_base_url"] = data.get("issuer", "")
                            update["oauth_authorize_url"] = data.get("authorization_endpoint", "")
                            update["oauth_token_url"] = data.get("token_endpoint", "")
                            update["oauth_userinfo_url"] = data.get("userinfo_endpoint", "")
                        else:
                            log.warning(f"Failed to fetch OAuth metadata: HTTP {resp.status_code}")
                    except requests.exceptions.Timeout:
                        log.warning("OAuth metadata fetch timed out - configuration saved but endpoints not auto-discovered")
                    except requests.exceptions.RequestException as ex:
                        log.warning(f"Failed to fetch OAuth metadata: {ex}")
                    except Exception as ex:
                        log.error(f"Unexpected error fetching OAuth metadata: {ex}")

            # Handle manual server URL (fallback or override)
            elif to_save["config_generic_oauth_server_url"] != element["oauth_base_url"]:
                reboot_required = True
                update["oauth_base_url"] = to_save["config_generic_oauth_server_url"]
                try:
                    resp = requests.get(
                        os.path.join(update["oauth_base_url"], ".well-known/openid-configuration"),
                        timeout=3,
                        verify=constants.OAUTH_SSL_STRICT
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        update["oauth_authorize_url"] = data.get("authorization_endpoint", "")
                        update["oauth_token_url"] = data.get("token_endpoint", "")
                        update["oauth_userinfo_url"] = data.get("userinfo_endpoint", "")
                    else:
                        log.warning(f"Failed to fetch OIDC configuration: HTTP {resp.status_code}")
                except requests.exceptions.Timeout:
                    log.warning("OIDC configuration fetch timed out - configuration saved but endpoints not auto-discovered")
                except requests.exceptions.RequestException as ex:
                    log.warning(f"Failed to fetch OIDC configuration: {ex}")
                except Exception as ex:
                    log.error(f"Unexpected error fetching OIDC configuration: {ex}")

            # Handle manual endpoint URLs if metadata URL is not used
            if not metadata_url:
                # Map form field names to database field names
                endpoint_mappings = {
                    "config_generic_oauth_auth_url": "oauth_authorize_url",
                    "config_generic_oauth_token_url": "oauth_token_url",
                    "config_generic_oauth_userinfo_url": "oauth_userinfo_url"
                }

                for form_field, db_field in endpoint_mappings.items():
                    if form_field in to_save and to_save[form_field] != element.get(db_field, ""):
                        reboot_required = True
                        update[db_field] = to_save[form_field]

            # Handle scope
            if to_save.get("config_generic_oauth_scope", "") != element.get("scope", ""):
                reboot_required = True
                update["scope"] = to_save.get("config_generic_oauth_scope", "")

            # Handle username mapper
            if to_save.get("config_generic_oauth_username_mapper", "") != element.get("username_mapper", ""):
                reboot_required = True
                update["username_mapper"] = to_save.get("config_generic_oauth_username_mapper", "")

            # Handle email mapper
            if to_save.get("config_generic_oauth_email_mapper", "") != element.get("email_mapper", ""):
                reboot_required = True
                update["email_mapper"] = to_save.get("config_generic_oauth_email_mapper", "")

            # Handle login button text
            if to_save.get("config_generic_oauth_login_button", "") != element.get("login_button", ""):
                reboot_required = True
                update["login_button"] = to_save.get("config_generic_oauth_login_button", "")

            if to_save["config_generic_oauth_admin_group"] != element["oauth_admin_group"]:
                reboot_required = True
                update["oauth_admin_group"] = to_save["config_generic_oauth_admin_group"]

            if to_save.get("config_generic_oauth_group_claim", "groups") != element.get("oauth_group_claim", "groups"):
                reboot_required = True
                update["oauth_group_claim"] = to_save.get("config_generic_oauth_group_claim", "groups")

            if to_save.get("config_generic_oauth_allowed_groups", "") != element.get("oauth_allowed_groups", ""):
                reboot_required = True
                update["oauth_allowed_groups"] = to_save.get("config_generic_oauth_allowed_groups", "")

            require_group = "config_generic_oauth_require_group" in to_save
            if require_group != bool(element.get("oauth_require_group")):
                reboot_required = True
                update["oauth_require_group"] = require_group

            oauth_default_role = _selected_generic_oauth_default_role(to_save)
            # Compare with the inherited checkboxes when the provider has no
            # override, so saving unchanged keeps inheritance and clearing the
            # last inherited checkbox can store an explicit zero.
            inherited_role = config.config_default_role & sum(oauth_config.ADMIN_DEFAULT_ROLE_BITS.values())
            current_role = oauth_config.effective_default_role(
                _stored_generic_oauth_default_role(element["id"]), inherited_role)
            if oauth_default_role != current_role:
                reboot_required = True
                update["oauth_default_role"] = oauth_default_role
        else:
            if to_save["config_" + str(element['id']) + "_oauth_client_id"] != element["oauth_client_id"]:
                reboot_required = True
                update["oauth_client_id"] = to_save["config_" + str(element['id']) + "_oauth_client_id"]
            if to_save["config_" + str(element['id']) + "_oauth_client_secret"] != element["oauth_client_secret"]:
                reboot_required = True
                update["oauth_client_secret"] = to_save["config_" + str(element['id']) + "_oauth_client_secret"]

        oauth_client_id = update.get("oauth_client_id", element["oauth_client_id"])
        oauth_client_secret = update.get("oauth_client_secret", element["oauth_client_secret"])
        update["active"] = 1 if oauth_client_id and oauth_client_secret else 0

        ub.session.query(ub.OAuthProvider).filter(ub.OAuthProvider.id == element['id']).update(update)

    return reboot_required, None


def _configuration_logfile_helper(to_save):
    reboot_required = False
    reboot_required |= _config_int(to_save, "config_log_level")
    reboot_required |= _config_string(to_save, "config_logfile")
    if not logger.is_valid_logfile(config.config_logfile):
        return reboot_required, \
               _configuration_result(_('Logfile Location is not Valid, Please Enter Correct Path'))

    reboot_required |= _config_checkbox_int(to_save, "config_access_log")
    reboot_required |= _config_string(to_save, "config_access_logfile")
    if not logger.is_valid_logfile(config.config_access_logfile):
        return reboot_required, \
               _configuration_result(_('Access Logfile Location is not Valid, Please Enter Correct Path'))
    return reboot_required, None


def _configuration_ldap_helper(to_save):
    reboot_required = False
    reboot_required |= _config_int(to_save, "config_ldap_port")
    reboot_required |= _config_int(to_save, "config_ldap_authentication")
    reboot_required |= _config_string(to_save, "config_ldap_dn")
    reboot_required |= _config_string(to_save, "config_ldap_serv_username")
    reboot_required |= _config_string(to_save, "config_ldap_user_object")
    reboot_required |= _config_string(to_save, "config_ldap_group_object_filter")
    reboot_required |= _config_string(to_save, "config_ldap_group_members_field")
    reboot_required |= _config_string(to_save, "config_ldap_member_user_object")
    reboot_required |= _config_checkbox(to_save, "config_ldap_openldap")
    _config_checkbox(to_save, "config_ldap_auto_create_users")
    reboot_required |= _config_int(to_save, "config_ldap_encryption")
    reboot_required |= _config_string(to_save, "config_ldap_cacert_path")
    reboot_required |= _config_string(to_save, "config_ldap_cert_path")
    reboot_required |= _config_string(to_save, "config_ldap_key_path")
    _config_string(to_save, "config_ldap_group_name")

    address = urlparse(to_save.get("config_ldap_provider_url", ""))
    to_save["config_ldap_provider_url"] = (address.hostname or address.path).strip("/")
    reboot_required |= _config_string(to_save, "config_ldap_provider_url")

    if to_save.get("config_ldap_serv_password_e", "") != "":
        reboot_required |= 1
        config.set_from_dictionary(to_save, "config_ldap_serv_password_e")
    config.save()

    if not config.config_ldap_provider_url \
      or not config.config_ldap_port \
      or not config.config_ldap_dn \
      or not config.config_ldap_user_object:
        return reboot_required, _configuration_result(_('Please Enter a LDAP Provider, '
                                                        'Port, DN and User Object Identifier'))

    if config.config_ldap_authentication > constants.LDAP_AUTH_ANONYMOUS:
        if config.config_ldap_authentication > constants.LDAP_AUTH_UNAUTHENTICATE:
            if not config.config_ldap_serv_username or not bool(config.config_ldap_serv_password_e):
                return reboot_required, _configuration_result(_('Please Enter a LDAP Service Account and Password'))
        else:
            if not config.config_ldap_serv_username:
                return reboot_required, _configuration_result(_('Please Enter a LDAP Service Account'))

    if config.config_ldap_group_object_filter:
        if config.config_ldap_group_object_filter.count("%s") != 1:
            return reboot_required, \
                   _configuration_result(_('LDAP Group Object Filter Needs to Have One "%s" Format Identifier'))
        if config.config_ldap_group_object_filter.count("(") != config.config_ldap_group_object_filter.count(")"):
            return reboot_required, _configuration_result(_('LDAP Group Object Filter Has Unmatched Parenthesis'))

    if config.config_ldap_user_object.count("%s") != 1:
        return reboot_required, \
               _configuration_result(_('LDAP User Object Filter needs to Have One "%s" Format Identifier'))
    if config.config_ldap_user_object.count("(") != config.config_ldap_user_object.count(")"):
        return reboot_required, _configuration_result(_('LDAP User Object Filter Has Unmatched Parenthesis'))

    if to_save.get("ldap_import_user_filter") == '0':
        config.config_ldap_member_user_object = ""
    else:
        if config.config_ldap_member_user_object.count("%s") != 1:
            return reboot_required, \
                   _configuration_result(_('LDAP Member User Filter needs to Have One "%s" Format Identifier'))
        if config.config_ldap_member_user_object.count("(") != config.config_ldap_member_user_object.count(")"):
            return reboot_required, _configuration_result(_('LDAP Member User Filter Has Unmatched Parenthesis'))

    if config.config_ldap_cacert_path or config.config_ldap_cert_path or config.config_ldap_key_path:
        if not (os.path.isfile(config.config_ldap_cacert_path) and
                os.path.isfile(config.config_ldap_cert_path) and
                os.path.isfile(config.config_ldap_key_path)):
            return reboot_required, \
                   _configuration_result(_('LDAP CACertificate, Certificate or Key Location is not Valid, '
                                           'Please Enter Correct Path'))
    return reboot_required, None


@admi.route("/ajax/simulatedbchange", methods=['POST'])
@user_login_required
@admin_required
def simulatedbchange():
    db_change, db_valid = _db_simulate_change()
    return Response(json.dumps({"change": db_change, "valid": db_valid}), mimetype='application/json')


@admi.route("/admin/user/new", methods=["GET", "POST"])
@user_login_required
@admin_required
def new_user():
    content = ub.User()
    content.kobo_only_shelves_sync = 1
    languages = calibre_db.speaking_language()
    translations = get_available_locale()
    kobo_support = feature_support['kobo'] and config.config_kobo_sync
    if request.method == "POST":
        to_save = request.form.to_dict()
        _handle_new_user(to_save, content, languages, translations, kobo_support)
    else:
        content.role = config.config_default_role
        content.share_shelfs = True
        content.sidebar_view = config.config_default_show
        content.locale = config.config_default_locale
        content.default_language = config.config_default_language
    opds_context = _build_opds_context(content)
    magic_shelf_context = _build_magic_shelf_order_context(content)
    return render_title_template("user_edit.html", new_user=1, content=content,
                                 config=config, translations=translations,
                                 restriction_is_bool=(restricted_column_datatype(
                                     config.config_restricted_column) == "bool"),
                                 languages=languages, title=_("Add New User"), page="newuser",
                                 kobo_support=kobo_support, registered_oauth=oauth_bb.oauth_check,
                                 opds_root_order_string=opds_context["opds_root_order_string"],
                                 opds_hidden_entries_string=opds_context["opds_hidden_entries_string"],
                                 opds_root_labels=opds_context["opds_root_labels"],
                                 magic_shelf_order_string=magic_shelf_context["magic_shelf_order_string"],
                                 magic_shelf_order_labels=magic_shelf_context["magic_shelf_order_labels"],
                                 magic_shelf_order_mode=magic_shelf_context["magic_shelf_order_mode"])


@admi.route("/admin/mailsettings", methods=["GET"])
@user_login_required
@admin_required
def edit_mailsettings(mail_filename_template=None):
    content = config.get_mail_settings()
    if mail_filename_template is not None:
        content["mail_filename_template"] = mail_filename_template
    return render_title_template("email_edit.html", content=content, title=_("Edit Email Server Settings"),
                                 page="mailset", feature_support=feature_support)


@admi.route("/admin/mailsettings", methods=["POST"])
@user_login_required
@admin_required
def update_mailsettings():
    to_save = request.form.to_dict()
    if "mail_filename_template" in to_save:
        try:
            validate_mail_filename_template(to_save["mail_filename_template"])
        except ValueError as error:
            flash(str(error), category="error")
            return edit_mailsettings(mail_filename_template=to_save["mail_filename_template"])
    _config_int(to_save, "mail_server_type")
    if to_save.get("invalidate"):
        config.mail_gmail_token = {}
        try:
            flag_modified(config, "mail_gmail_token")
        except AttributeError:
            pass
    elif to_save.get("gmail"):
        try:
            config.mail_gmail_token = services.gmail.setup_gmail(config.mail_gmail_token)
            flash(_("Success! Gmail Account Verified."), category="success")
        except Exception as ex:
            flash(str(ex), category="error")
            log.error(ex)
            return edit_mailsettings()

    else:
        _config_int(to_save, "mail_port")
        _config_int(to_save, "mail_use_ssl")
        if to_save.get("mail_password_e", ""):
            _config_string(to_save, "mail_password_e")
        _config_int(to_save, "mail_size", lambda y: int(y) * 1024 * 1024)
        config.mail_server = strip_whitespaces(to_save.get('mail_server', ""))
        config.mail_from = strip_whitespaces(to_save.get('mail_from', ""))
        config.mail_login = strip_whitespaces(to_save.get('mail_login', ""))
    # Fork #428 (@iroQuai): admin-set custom message body. Saved on every
    # branch (standard / gmail / invalidate) since the textarea is always
    # submitted; blank reverts to the shipped default at send time.
    _config_string(to_save, "mail_body_text")
    _config_string(to_save, "mail_filename_template")
    try:
        config.save()
    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        flash(_("Oops! Database Error: %(error)s.", error=e.orig), category="error")
        return edit_mailsettings()
    except Exception as e:
        flash(_("Oops! Database Error: %(error)s.", error=e.orig), category="error")
        return edit_mailsettings()

    if to_save.get("test"):
        if current_user.email:
            result = send_test_mail(current_user.email, current_user.name)
            if result is None:
                flash(_("Test e-mail queued for sending to %(email)s, please check Tasks for result",
                        email=current_user.email), category="info")
            else:
                flash(_("There was an error sending the Test e-mail: %(res)s", res=result), category="error")
        else:
            flash(_("Please configure your e-mail address first..."), category="error")
    else:
        flash(_("Email Server Settings updated"), category="success")

    return edit_mailsettings()


# ---------------------------------------------------------------------------
# Fork #225 (@froggybottomboys): admin email broadcast to users. Lets an admin
# compose an HTML message and send it to selected users (or all users with an
# email) via the existing async mail worker. Delivers the reporter's actual
# ask (reach users proactively) on top of the v4.0.118 login banner.
# ---------------------------------------------------------------------------

def _broadcast_recipient_users():
    """Users eligible to receive a broadcast: anyone with a non-empty email.

    Returns lightweight dicts (id/name/email) ordered by name, for the
    recipient picker. The Anonymous/guest account is excluded.
    """
    rows = ub.session.query(ub.User).filter(
        ub.User.email.isnot(None), func.trim(ub.User.email) != ""
    ).order_by(func.lower(ub.User.name)).all()
    # Only offer users whose stored email yields at least one valid address,
    # using the SAME canonicalizer the sender uses — so the picker shows exactly
    # who would be mailed (no whitespace-only/malformed row that appears
    # selectable then gets silently skipped) and displays the cleaned
    # address(es).
    out = []
    for u in rows:
        if u.role_anonymous():
            continue
        addrs = helper.valid_broadcast_addresses(u.email)
        if addrs:
            out.append({"id": u.id, "name": u.name, "email": ", ".join(addrs)})
    return out


def _render_broadcast_page(subject="", body=""):
    recipients = _broadcast_recipient_users()
    return render_title_template(
        "broadcast_email.html",
        title=_("Email Your Users"),
        page="broadcast",
        recipients=recipients,
        mail_configured=config.get_mail_server_configured(),
        announcement=config.config_server_announcement or "",
        subject_value=subject,
        body_value=body,
    )


@admi.route("/admin/broadcast", methods=["GET"])
@user_login_required
@admin_required
def broadcast_email():
    return _render_broadcast_page()


@admi.route("/admin/broadcast", methods=["POST"])
@user_login_required
@admin_required
def send_broadcast():
    subject = strip_whitespaces(request.form.get("subject", "") or "")
    body = request.form.get("body", "") or ""
    is_test = bool(request.form.get("test"))

    if not config.get_mail_server_configured():
        flash(_("Please configure the email server under Edit Email Server Settings first."),
              category="error")
        return _render_broadcast_page(subject, body)

    if not subject:
        flash(_("Please enter a subject for the announcement email."), category="error")
        return _render_broadcast_page(subject, body)
    if not strip_whitespaces(body):
        flash(_("Please enter a message body for the announcement email."), category="error")
        return _render_broadcast_page(subject, body)

    if is_test:
        # Send-to-self preview: only ever the current admin's own address.
        if not current_user.email:
            flash(_("Please set an email address on your own account first..."), category="error")
            return _render_broadcast_page(subject, body)
        recipients = [current_user.email]
    else:
        # Resolve recipient emails SERVER-SIDE from the posted user ids — never
        # trust posted email strings. "select all" sends to every eligible user.
        eligible = {str(u["id"]): u["email"] for u in _broadcast_recipient_users()}
        if request.form.get("select_all"):
            recipients = list(eligible.values())
        else:
            chosen = request.form.getlist("recipients")
            recipients = [eligible[cid] for cid in chosen if cid in eligible]
        if not recipients:
            flash(_("Please select at least one recipient."), category="error")
            return _render_broadcast_page(subject, body)

    queued, skipped = send_broadcast_email(subject, body, recipients, current_user.name)

    if queued == 0:
        flash(_("No valid recipients — nothing was sent."), category="error")
        return _render_broadcast_page(subject, body)

    if is_test:
        flash(_("Test announcement email queued to %(email)s — check Tasks for the result.",
                email=current_user.email), category="info")
        return _render_broadcast_page(subject, body)

    msg = _("Announcement email queued for %(num)s recipient(s) — check Tasks for delivery.", num=queued)
    if skipped:
        msg += " " + _("%(num)s address(es) were skipped as invalid or duplicate.", num=skipped)
    flash(msg, category="success")
    return redirect(url_for('admin.broadcast_email'))


@admi.route("/admin/scheduledtasks")
@user_login_required
@admin_required
def edit_scheduledtasks():
    start_times, durations = scheduled_task_choices()
    return render_title_template("schedule_edit.html",
                                 config=config.get_scheduled_task_settings(),
                                 starttime=start_times,
                                 duration=durations,
                                 title=_("Edit Scheduled Tasks Settings"))


def scheduled_task_choices():
    """(value, text) pairs for when the scheduled tasks start and how long they may run."""
    start_times = [(n, format_time(datetime_time(hour=n), format="short")) for n in range(24)]
    durations = [(n, format_timedelta(timedelta(minutes=n), threshold=.97)) for n in range(5, 65, 5)]
    return start_times, durations


@admi.route("/admin/scheduledtasks", methods=["POST"])
@user_login_required
@admin_required
def update_scheduledtasks():
    problems = save_scheduled_tasks(request.form.to_dict())
    for problem in problems:
        flash(problem, category="error")
    if not problems:
        flash(_("Scheduled tasks settings updated"), category="success")
    return edit_scheduledtasks()


def save_scheduled_tasks(to_save):
    """Store what a whole Scheduled tasks form sent and plan the tasks anew.

    Returns what is wrong with it; then nothing is stored.
    """
    problems = []
    if not 0 <= int(to_save.get("schedule_start_time")) <= 23:
        problems.append(_("Invalid start time for task specified"))
    if not 0 < int(to_save.get("schedule_duration")) <= 60:
        problems.append(_("Invalid duration for task specified"))
    if problems:
        return problems
    _config_int(to_save, "schedule_start_time")
    _config_int(to_save, "schedule_duration")
    _config_checkbox(to_save, "schedule_generate_book_covers")
    _config_checkbox(to_save, "schedule_generate_series_covers")
    _config_checkbox(to_save, "schedule_metadata_backup")
    _config_checkbox(to_save, "schedule_reconnect")
    try:
        config.save()
        # Cancel any running tasks
        schedule.end_scheduled_tasks()
        # Re-register tasks with new settings
        schedule.register_scheduled_tasks(config.schedule_reconnect)
    except IntegrityError:
        ub.session.rollback()
        log.error("An unknown error occurred while saving scheduled tasks settings")
        return [_("Oops! An unknown error occurred. Please try again later.")]
    except OperationalError:
        ub.session.rollback()
        log.error("Settings DB is not Writeable")
        return [_("Settings DB is not Writeable")]
    return []


def _build_opds_context(user):
    from .opds import (
        get_opds_root_order_for_user,
        get_opds_hidden_entries_for_user,
        OPDS_ROOT_ENTRY_DEFS,
        OPDS_ROOT_ORDER_DEFAULT,
    )
    opds_root_order = get_opds_root_order_for_user(user)
    opds_root_order_string = ",".join(opds_root_order)
    opds_hidden_entries = list(get_opds_hidden_entries_for_user(user))
    opds_hidden_entries_string = ",".join(opds_hidden_entries)
    opds_root_labels = [
        {
            "key": key,
            "label": _(OPDS_ROOT_ENTRY_DEFS[key]['title']),
        }
        for key in OPDS_ROOT_ORDER_DEFAULT
        if key in OPDS_ROOT_ENTRY_DEFS
    ]
    return {
        "opds_root_order_string": opds_root_order_string,
        "opds_hidden_entries_string": opds_hidden_entries_string,
        "opds_root_labels": opds_root_labels,
    }


def _build_magic_shelf_order_context(user):
    from . import magic_shelf
    if not user or not getattr(user, 'id', None):
        return {
            "magic_shelf_order_string": "",
            "magic_shelf_order_labels": [],
            "magic_shelf_order_mode": magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE,
        }

    shelves = magic_shelf.get_visible_magic_shelves_for_user(user.id)
    magic_shelf_order_labels = [
        {
            "key": str(shelf.id),
            "label": shelf.name,
            "icon": shelf.icon,
        }
        for shelf in shelves
    ]
    settings = (user.view_settings or {}).get('magic_shelves', {})
    order_mode = settings.get('order_mode', magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE)
    if order_mode not in magic_shelf.MAGIC_SHELF_ORDER_MODES:
        order_mode = magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE
    available_ids = [shelf.id for shelf in shelves]
    normalized = magic_shelf.normalize_magic_shelf_order(settings.get('order', []), available_ids)
    order_string = ",".join(str(sid) for sid in normalized)
    return {
        "magic_shelf_order_string": order_string,
        "magic_shelf_order_labels": magic_shelf_order_labels,
        "magic_shelf_order_mode": order_mode,
    }


@admi.route("/admin/user/<int:user_id>", methods=["GET", "POST"])
@user_login_required
@admin_required
def edit_user(user_id):
    content = ub.session.query(ub.User).filter(ub.User.id == int(user_id)).first()  # type: ub.User
    if not content or (not config.config_anonbrowse and content.name == "Guest"):
        flash(_("User not found"), category="error")
        return redirect(url_for('admin.admin'))
    languages = calibre_db.speaking_language(return_all_languages=True)
    translations = get_available_locale()
    kobo_support = feature_support['kobo'] and config.config_kobo_sync
    
    # Get system shelf templates and hidden templates for this user
    from . import magic_shelf
    system_shelf_templates = magic_shelf.SYSTEM_SHELF_TEMPLATES
    hidden_items = ub.session.query(
        ub.HiddenMagicShelfTemplate.template_key,
        ub.HiddenMagicShelfTemplate.shelf_id
    ).filter(
        ub.HiddenMagicShelfTemplate.user_id == content.id
    ).all()
    hidden_shelf_templates = {item.template_key for item in hidden_items if item.template_key}
    hidden_custom_shelf_ids = {item.shelf_id for item in hidden_items if item.shelf_id}
    
    # Get ALL public custom shelves that user doesn't own (both hidden and visible)
    all_public_shelves = ub.session.query(ub.MagicShelf).filter(
        ub.MagicShelf.is_public == 1,
        ub.MagicShelf.user_id != content.id,
        ub.MagicShelf.is_system.is_(False)
    ).all()
    
    # Separate into hidden and visible
    hidden_custom_shelves = [s for s in all_public_shelves if s.id in hidden_custom_shelf_ids]
    visible_public_shelves = [s for s in all_public_shelves if s.id not in hidden_custom_shelf_ids]
    
    if request.method == "POST":
        to_save = request.form.to_dict()
        resp = _handle_edit_user(to_save, content, languages, translations, kobo_support)
        if resp:
            return resp
    opds_context = _build_opds_context(content)
    magic_shelf_context = _build_magic_shelf_order_context(content)
    return render_title_template("user_edit.html",
                                 translations=translations,
                                 languages=languages,
                                 new_user=0,
                                 content=content,
                                 cc_visibility=get_custom_column_visibility_options(content),
                                 config=config,
                                 restriction_is_bool=(restricted_column_datatype(
                                     config.config_restricted_column) == "bool"),
                                 registered_oauth=oauth_bb.oauth_check,
                                 mail_configured=config.get_mail_server_configured(),
                                 kobo_support=kobo_support,
                                 system_shelf_templates=system_shelf_templates,
                                 hidden_shelf_templates=hidden_shelf_templates,
                                 hidden_custom_shelf_ids=hidden_custom_shelf_ids,
                                 hidden_custom_shelves=hidden_custom_shelves,
                                 visible_public_shelves=visible_public_shelves,
                                 opds_root_order_string=opds_context["opds_root_order_string"],
                                 opds_hidden_entries_string=opds_context["opds_hidden_entries_string"],
                                 opds_root_labels=opds_context["opds_root_labels"],
                                 magic_shelf_order_string=magic_shelf_context["magic_shelf_order_string"],
                                 magic_shelf_order_labels=magic_shelf_context["magic_shelf_order_labels"],
                                 magic_shelf_order_mode=magic_shelf_context["magic_shelf_order_mode"],
                                 title=_("Edit User %(nick)s", nick=content.name),
                                 page="edituser")


@admi.route("/admin/resetpassword/<int:user_id>", methods=["POST"])
@user_login_required
@admin_required
def reset_user_password(user_id):
    if current_user is not None and current_user.is_authenticated:
        ret, message = reset_password(user_id)
        if ret == 1:
            log.debug("Password for user %s reset", message)
            flash(_("Success! Password for user %(user)s reset", user=message), category="success")
        elif ret == 0:
            log.error("An unknown error occurred. Please try again later.")
            flash(_("Oops! An unknown error occurred. Please try again later."), category="error")
        else:
            log.error("Please configure the SMTP mail settings.")
            flash(_("Oops! Please configure the SMTP mail settings."), category="error")
    return redirect(url_for('admin.admin'))


@admi.route("/admin/logfile")
@user_login_required
@admin_required
def view_logfile():
    logfiles = {0: logger.get_logfile(config.config_logfile),
                1: logger.get_accesslogfile(config.config_access_logfile)}
    return render_title_template("logviewer.html",
                                 title=_("Logfile viewer"),
                                 accesslog_enable=config.config_access_log,
                                 log_enable=bool(config.config_logfile != logger.LOG_TO_STDOUT),
                                 logfiles=logfiles,
                                 page="logfile")


@admi.route("/ajax/log/<int:logtype>")
@user_login_required
@admin_required
def send_logfile(logtype):
    if logtype == 1:
        logfile = logger.get_accesslogfile(config.config_access_logfile)
        return send_from_directory(os.path.dirname(logfile),
                                   os.path.basename(logfile))
    if logtype == 0:
        logfile = logger.get_logfile(config.config_logfile)
        return send_from_directory(os.path.dirname(logfile),
                                   os.path.basename(logfile))
    else:
        return ""


@admi.route("/admin/logdownload/<int:logtype>")
@user_login_required
@admin_required
def download_log(logtype):
    if logtype == 0:
        file_name = logger.get_logfile(config.config_logfile)
    elif logtype == 1:
        file_name = logger.get_accesslogfile(config.config_access_logfile)
    else:
        abort(404)
    if logger.is_valid_logfile(file_name):
        return debug_info.assemble_logfiles(file_name)
    abort(404)


@admi.route("/admin/debug")
@user_login_required
@admin_required
def download_debug():
    return debug_info.send_debug()


@admi.route("/admin/debug/support-pack")
@user_login_required
@admin_required
def download_support_pack():
    """Sanitized debug pack — passwords, OAuth tokens, public IPs, and
    install paths stripped. Safe for non-technical users to attach to a
    public GitHub issue. Fork issue #312."""
    return debug_info.send_debug_sanitized()


def _reproduce_for_page():
    status = logger.reproduce_status()
    if status["active"]:
        # In the server's own time zone, not UTC.
        ends = datetime.fromisoformat(status["ends_at_utc"]).astimezone()
        status["ends_at_local"] = ends.strftime("%H:%M %Z")
        status["seconds_left"] = max(0, int((ends - datetime.now(ends.tzinfo)).total_seconds()))
    return status


@admi.app_context_processor
def reproduce_context():
    """For the classic header's notice (#3429); called only for administrators."""
    return {"reproduce_header": _reproduce_for_page}


@admi.route("/admin/debug/reproduce", methods=["POST"])
@user_login_required
@admin_required
def reproduce_mode():
    """The classic Admin page's buttons for reproduce mode (#3429)."""
    if request.form.get("action") == "stop":
        logger.stop_reproduce()
    elif not logger.start_reproduce():
        flash(_("The log level is already DEBUG."), category="warning")
    return redirect(url_for("admin.admin"))


@admi.route("/get_update_status", methods=['GET'])
@user_login_required
@admin_required
def get_update_status():
    if feature_support['updater']:
        log.info("Update status requested")
        return updater_thread.get_available_updates(request.method)
    else:
        return ''


@admi.route("/get_updater_status", methods=['GET', 'POST'])
@user_login_required
@admin_required
def get_updater_status():
    status = {}
    if feature_support['updater']:
        if request.method == "POST":
            commit = request.form.to_dict()
            if "start" in commit and commit['start'] == 'True':
                txt = {
                    "1": _(u'Requesting update package'),
                    "2": _(u'Downloading update package'),
                    "3": _(u'Unzipping update package'),
                    "4": _(u'Replacing files'),
                    "5": _(u'Database connections are closed'),
                    "6": _(u'Stopping server'),
                    "7": _(u'Update finished, please press okay and reload page'),
                    "8": _(u'Update failed:') + u' ' + _(u'HTTP Error'),
                    "9": _(u'Update failed:') + u' ' + _(u'Connection error'),
                    "10": _(u'Update failed:') + u' ' + _(u'Timeout while establishing connection'),
                    "11": _(u'Update failed:') + u' ' + _(u'General error'),
                    "12": _(u'Update failed:') + u' ' + _(u'Update file could not be saved in temp dir'),
                    "13": _(u'Update failed:') + u' ' + _(u'Files could not be replaced during update')
                }
                status['text'] = txt
                updater_thread.status = 0
                updater_thread.resume()
                status['status'] = updater_thread.get_update_status()
        elif request.method == "GET":
            try:
                status['status'] = updater_thread.get_update_status()
                if status['status'] == -1:
                    status['status'] = 7
            except Exception:
                status['status'] = 11
        return json.dumps(status)
    return ''


def ldap_import_create_user(user, user_data):
    user_login_field = extract_dynamic_field_from_filter(user, config.config_ldap_user_object)

    try:
        username = user_data[user_login_field][0].decode('utf-8')
    except KeyError as ex:
        log.error("Failed to extract LDAP user: %s - %s", user, ex)
        message = _(u'Failed to extract at least One LDAP User')
        return 0, message

    # check for duplicate username
    if ub.session.query(ub.User).filter(func.lower(ub.User.name) == username.lower()).first():
        # if ub.session.query(ub.User).filter(ub.User.name == username).first():
        log.warning("LDAP User  %s Already in Database", user_data)
        return 0, None

    ereader_mail = ''
    if 'mail' in user_data:
        useremail = user_data['mail'][0].decode('utf-8')
        if len(user_data['mail']) > 1:
            ereader_mail = user_data['mail'][1].decode('utf-8')

    else:
        log.debug('No Mail Field Found in LDAP Response')
        useremail = username + '@email.com'

    try:
        # check for duplicate email
        useremail = check_email(useremail)
    except Exception as ex:
        log.warning("LDAP Email Error: {}, {}".format(user_data, ex))
        return 0, None
    content = ub.User()
    content.name = username
    content.password = ''  # dummy password which will be replaced by ldap one
    content.email = useremail
    content.kindle_mail = ereader_mail
    content.default_language = config.config_default_language
    content.locale = config.config_default_locale
    content.role = config.config_default_role
    content.sidebar_view = config.config_default_show
    content.allowed_tags = config.config_allowed_tags
    content.denied_tags = config.config_denied_tags
    content.allowed_column_value = config.config_allowed_column_value
    content.denied_column_value = config.config_denied_column_value
    # Seed the instance default theme (Admin -> Theme) like every other create
    # path. Without this the column default (dark) silently wins over whatever
    # the admin configured.
    content.theme = config_theme_code(config.config_theme)
    seed_new_user_ui_font_defaults(content, config)
    ub.session.add(content)
    try:
        ub.session.commit()
        return 1, None  # increase no of users
    except Exception as ex:
        log.warning("Failed to create LDAP user: %s - %s", user, ex)
        ub.session.rollback()
        message = _(u'Failed to Create at Least One LDAP User')
        return 0, message


def import_users_from_ldap():
    """Create an account for every member of the configured LDAP group that has none yet.

    Returns how many were created, and what went wrong or None."""
    try:
        new_users = services.ldap.get_group_members(config.config_ldap_group_name)
    except (services.ldap.LDAPException, TypeError, AttributeError, KeyError) as e:
        log.error_or_exception(e)
        return 0, _(u'Error: %(ldaperror)s', ldaperror=e)
    if not new_users:
        log.debug('LDAP empty response')
        return 0, _(u'Error: No user returned in response of LDAP server')

    imported, problem = 0, None
    for username in new_users:
        user = username.decode('utf-8') if isinstance(username, bytes) else username
        if '=' in user:
            # if member object field is empty take user object as filter
            query_filter = config.config_ldap_member_user_object or config.config_ldap_user_object
            try:
                user_identifier = extract_user_identifier(user, query_filter)
            except Exception as ex:
                log.warning(ex)
                continue
        else:
            user_identifier = user
            query_filter = None
        try:
            user_data = services.ldap.get_object_details(user=user_identifier, query_filter=query_filter)
        except AttributeError as ex:
            log.error_or_exception(ex)
            continue
        if user_data:
            user_count, message = ldap_import_create_user(user, user_data)
            if message:
                problem = message
            else:
                imported += user_count
        else:
            log.warning("LDAP User: %s Not Found", user)
            problem = _(u'At Least One LDAP User Not Found in Database')
    return imported, problem


@admi.route('/import_ldap_users', methods=["POST"])
@user_login_required
@admin_required
def import_ldap_users():
    imported, problem = import_users_from_ldap()
    return json.dumps({'text': problem or _(u'{} User Successfully Imported'.format(imported))})


@admi.route("/ajax/canceltask", methods=['POST'])
@user_login_required
@admin_required
def cancel_task():
    task_id = request.get_json().get('task_id', None)
    worker = WorkerThread.get_instance()
    worker.end_task(task_id)
    return ""


def _db_simulate_change():
    param = request.form.to_dict()
    to_save = dict()
    incoming = param.get('config_calibre_dir', config.config_calibre_dir or '')
    incoming = strip_whitespaces(re.sub(r'[\\/]metadata\.db$', '', incoming, flags=re.IGNORECASE))
    # Fallback: if nothing provided and default metadata exists, assume the configured library dir
    if not incoming:
        incoming = constants.detected_calibre_library_dir() or ''
    to_save['config_calibre_dir'] = incoming
    db_valid, db_change = calibre_db.check_valid_db(to_save["config_calibre_dir"],
                                                    ub.app_DB_path,
                                                    config.config_calibre_uuid)
    db_change = bool(db_change and config.config_calibre_dir)
    return db_change, db_valid


def _library_busy_configuration_result():
    return _configuration_result(_("Library maintenance is running; try again when it finishes."))


def _library_busy_db_configuration_result():
    return _db_configuration_result(_("Library maintenance is running; try again when it finishes."))


@content_server.configuration_update(on_busy=_library_busy_db_configuration_result)
def _db_configuration_update_helper():
    db_change = False
    to_save = request.form.to_dict()
    gdrive_error = None
    if to_save.get("config_calibre_split") == "on" and content_server.setting("config_calibre_server_enabled"):
        return _db_configuration_result(_("Disable the Calibre content server before enabling split library mode."), gdrive_error)

    incoming = to_save.get('config_calibre_dir')
    if incoming is None:
        log.warning("DB config update missing config_calibre_dir; using current config value")
        incoming = config.config_calibre_dir or ''
    incoming = re.sub(r'[\\/]metadata\.db$', '', incoming, flags=re.IGNORECASE)
    if not incoming:
        incoming = constants.detected_calibre_library_dir() or ''
    to_save['config_calibre_dir'] = incoming
    db_valid = False
    try:
        db_change, db_valid = _db_simulate_change()

        # gdrive_error drive setup
        gdrive_error = _configuration_gdrive_helper(to_save)
    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        _db_configuration_result(_("Oops! Database Error: %(error)s.", error=e.orig), gdrive_error)
    try:
        metadata_db = os.path.join(to_save.get('config_calibre_dir', ''), "metadata.db")
        if config.config_use_google_drive and is_gdrive_ready() and not os.path.exists(metadata_db):
            gdriveutils.downloadFile(None, "metadata.db", metadata_db)
            db_change = True
    except Exception as ex:
        return _db_configuration_result('{}'.format(ex), gdrive_error)
    error = save_library_location(to_save, db_change, db_valid)
    if error:
        return _db_configuration_result(error, gdrive_error)
    if not os.access(os.path.join(config.config_calibre_dir, "metadata.db"), os.W_OK):
        flash(_("DB is not Writeable"), category="warning")
    return _db_configuration_result(None, gdrive_error)


def save_library_location(to_save, db_change, db_valid):
    """Use the library at ``config_calibre_dir``, with its books beside it or in ``config_calibre_split_dir``.

    ``db_change``: it is another library than the one in use, so everything people stored with
    their books goes. Returns what is wrong, or None. After an error the caller reloads the config."""
    server_before = content_server.configuration_identity()
    config.config_calibre_split = to_save.get('config_calibre_split', 0) == "on"
    if config.config_calibre_split:
        split_dir = to_save.get("config_calibre_split_dir") or ""
        if not split_dir or not os.path.exists(split_dir):
            return _("Books path not valid")
        else:
            _config_string(to_save, "config_calibre_split_dir")

    if db_change or not db_valid or not config.db_configured \
      or config.config_calibre_dir != to_save["config_calibre_dir"]:
        if not os.path.exists(os.path.join(to_save["config_calibre_dir"], "metadata.db")) or not to_save['config_calibre_dir']:
            return _('DB Location is not Valid, Please Enter Correct Path')
        else:
            calibre_db.setup_db(to_save['config_calibre_dir'], ub.app_DB_path)
        config.store_calibre_uuid(calibre_db, db.Library_Id)
        # if db changed -> delete shelfs, delete download books, delete read books, kobo sync...
        if db_change:
            log.info("Calibre Database changed, all Calibre-Web NextGen info related to old Database gets deleted")
            # The old hand-written delete list here missed annotations and
            # half the Kobo state children; the single enumerator gets all
            # of it (D4). Book ids from the old library mean nothing in the
            # new one, so the backup snapshots go too.
            user_book_data.purge_user_book_data()
            helper.delete_thumbnail_cache()
            ub.session_commit()
            # deleted visibilities based on custom column and tags
            config.config_restricted_column = 0
            config.config_denied_tags = ""
            config.config_allowed_tags = ""
            config.config_columns_to_ignore = ""
            config.config_denied_column_value = ""
            config.config_allowed_column_value = ""
            config.config_read_column = 0
            config.config_page_count_column = 0
            config.config_kobo_subtitle_column = 0
        _config_string(to_save, "config_calibre_dir")
        calibre_db.update_config(config)
    calibre_db.update_config(config)
    config.save()
    if content_server.configuration_identity() != server_before:
        content_server.start()
    return None


def _content_server_settings_error(to_save):
    """Validate the submitted server draft before any shared settings change."""
    if to_save.get("config_calibre_server_enabled") == "on" and not content_server.platform_supported():
        return _('The managed Calibre content server requires a POSIX platform. Use the Linux container on Windows.')
    server_username = to_save.get("config_calibre_server_username", content_server.setting("config_calibre_server_username"))
    server_password = to_save.get("config_calibre_server_password_e") or content_server.setting("config_calibre_server_password_e")
    if (to_save.get("config_calibre_server_enabled") == "on"
            and to_save.get("config_calibre_server_anonymous_writes") != "on"
            and not (server_username and server_password)):
        return (_('Please enter a content server username and password, or allow anonymous writes'))
    problem = content_server.settings_problem(
        to_save.get("config_calibre_server_port", content_server.setting("config_calibre_server_port")),
        server_username, to_save.get("config_calibre_server_password_e"),
        (web_server.listen_port or constants.DEFAULT_PORT)
        if to_save.get("config_calibre_server_enabled") == "on" else None)
    if problem:
        return ({
            "port": _('Content server port must be a number from 1 to 65535'),
            "port-in-use": _('Content server port must differ from the port this server listens on'),
            "username": _('Content server username may only use the letters A-Z, numbers, spaces, '
                          'underscores and hyphens'),
            "password": _('Content server password must use only ASCII (English) characters'),
        }[problem])
    listen_address = strip_whitespaces(to_save.get("config_calibre_server_listen", ""))
    if listen_address:
        try:
            ipaddress.ip_address(listen_address)
        except ValueError:
            return (_('Invalid content server listen address: %(address)s',
                                           address=listen_address))
    trusted_ips = []
    for entry in to_save.get("config_calibre_server_trusted_ips", "").split(","):
        entry = strip_whitespaces(entry)
        if not entry:
            continue
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError:
            return (_('Invalid content server trusted IP/CIDR entry: %(entry)s', entry=entry))
        trusted_ips.append(entry)
    to_save["config_calibre_server_trusted_ips"] = ",".join(trusted_ips)
    return None


class _ChangedSettings(dict):
    """The settings a new UI page changed, written the way the classic form writes them.

    The classic form sends everything it shows, so a checkbox missing from it was
    cleared. Here a missing setting was not touched, whatever default is asked for.
    """

    def get(self, key, default=None):
        return super().get(key)


@content_server.configuration_update(on_busy=_library_busy_configuration_result)
def _configuration_update_helper(changes=None):
    """Save the posted classic form, or only ``changes`` (cps/api/admin_server.py)."""
    reboot_required = False
    content_server_changed = False
    whole_form = changes is None
    to_save = request.form.to_dict() if whole_form else _ChangedSettings(changes)
    server_before = content_server.configuration_identity()
    if to_save.get("config_calibre_server_enabled") == "on" and content_server.setting("config_calibre_split"):
        return _configuration_result(_("Disable split library mode before enabling the Calibre content server."))
    checks_server = whole_form or "config_calibre_server_enabled" in to_save
    server_error = _content_server_settings_error(to_save) if checks_server else None
    if server_error:
        return _configuration_result(server_error)
    if "config_kobo_subtitle_column" in to_save:
        subtitle_column = str(to_save["config_kobo_subtitle_column"])
        if not subtitle_column.isdecimal() or not _is_valid_kobo_subtitle_column(int(subtitle_column)):
            return _configuration_result(_("Invalid Kobo subtitle column"))
    prev_hardcover_sync = config.hardcover_sync_enabled()
    prev_kobo_prefer_kepub = bool(config.config_kobo_prefer_kepub)
    queue_kepub_backfill = False
    prev_hardcover_token_available = bool(config.resolved_hardcover_token())
    try:
        reboot_required |= _config_string(to_save, "config_trustedhosts")
        reboot_required |= _config_string(to_save, "config_keyfile")
        if config.config_keyfile and not os.path.isfile(config.config_keyfile):
            return _configuration_result(_('Keyfile Location is not Valid, Please Enter Correct Path'))

        reboot_required |= _config_string(to_save, "config_certfile")
        if config.config_certfile and not os.path.isfile(config.config_certfile):
            return _configuration_result(_('Certfile Location is not Valid, Please Enter Correct Path'))

        _config_checkbox_int(to_save, "config_uploading")
        _config_checkbox(to_save, "config_upload_user_tag")
        _config_string(to_save, "config_upload_tags")
        _config_checkbox_int(to_save, "config_unicode_filename")
        _config_checkbox_int(to_save, "config_embed_metadata")
        # Per-user hide-books feature flag (fork #319 SethMilliken). Off
        # by default — the hide button is hidden until admin opts in.
        _config_checkbox_int(to_save, "config_user_hide_enabled")
        _config_checkbox_int(to_save, "config_reader_notifications")

        # "Design a cover" defaults (cps/services/cover_generator.py). An
        # unknown preset id is not stored: the value reaches the renderer for
        # every automatically generated cover, and resolve_spec would silently
        # fall back, leaving the admin page showing a choice nothing honours.
        if "config_cover_generator_default_preset" in to_save:
            from .services import cover_generator
            if to_save["config_cover_generator_default_preset"] not in cover_generator.PRESETS:
                to_save["config_cover_generator_default_preset"] = cover_generator.DEFAULT_PRESET
        _config_string(to_save, "config_cover_generator_default_preset")
        _config_checkbox_int(to_save, "config_cover_generator_auto_enabled")
        _config_checkbox_int(to_save, "config_import_no_made_up_covers")
        if not whole_form:
            _config_checkbox_int(to_save, "config_cover_stretch")
            _config_int(to_save, "config_cover_min_width")
        # Reboot on config_anonbrowse with enabled ldap, as decoraters are changed in this case
        reboot_required |= (_config_checkbox_int(to_save, "config_anonbrowse")
                            and config.config_login_type == constants.LOGIN_LDAP)
        _config_checkbox_int(to_save, "config_public_reg")
        _config_checkbox_int(to_save, "config_register_email")
        prev_kobo_sync = bool(config.config_kobo_sync)
        reboot_required |= _config_checkbox_int(to_save, "config_kobo_sync")
        _config_checkbox_int(to_save, "config_kobo_two_way_annotation_sync")
        _config_int(to_save, "config_external_port")
        _config_checkbox_int(to_save, "config_kobo_proxy")
        _config_checkbox(to_save, "config_kobo_prefer_kepub")
        _config_checkbox_int(to_save, "config_kobo_suppress_replayed_entitlements")

        # Kobo cover aspect-ratio padding (server-side letterbox elimination)
        _config_checkbox_int(to_save, "config_kobo_cover_padding_enabled")
        _config_string(to_save, "config_kobo_cover_padding_aspect")
        _config_string(to_save, "config_kobo_cover_padding_fill_mode")
        _config_string(to_save, "config_kobo_cover_padding_color")
        _config_int(to_save, "config_kobo_subtitle_column")
        config.set_from_dictionary(to_save, "config_kobo_subtitle_before")
        config.set_from_dictionary(to_save, "config_kobo_subtitle_after")

        # Default-on coupling: when the user first enables Kobo sync, auto-
        # enable cover padding too (the padding section was hidden in the
        # form they just submitted, so they couldn't have set it). They can
        # untoggle padding on a later save while keeping kobo_sync on; the
        # auto-enable only fires on the off→on transition.
        if not prev_kobo_sync and bool(config.config_kobo_sync):
            config.config_kobo_cover_padding_enabled = 1

        if not prev_kobo_prefer_kepub and bool(config.config_kobo_prefer_kepub):
            queue_kepub_backfill = True
        elif "kobo_kepub_backfill" in to_save:
            queue_kepub_backfill = True

        if "config_upload_formats" in to_save:
            to_save["config_upload_formats"] = ','.join(
                helper.uniq([x.strip().lower() for x in to_save["config_upload_formats"].split(',')]))
            _config_string(to_save, "config_upload_formats")

        _config_string(to_save, "config_calibre")
        _config_string(to_save, "config_binariesdir")
        _config_string(to_save, "config_kepubifypath")
        arch_warning = None
        if "config_binariesdir" in to_save:
            calibre_status = helper.check_calibre(config.config_binariesdir)
            arch_warning = helper.check_architecture()
            if calibre_status:
                if arch_warning:
                    calibre_status += " " + arch_warning
                return _configuration_result(calibre_status)
            to_save["config_converterpath"] = get_calibre_binarypath("ebook-convert")
            _config_string(to_save, "config_converterpath")

        env_oauth = current_app.extensions.get("cps_generic_oauth_environment", {})
        if not (env_oauth.get("managed") and env_oauth.get("active")):
            reboot_required |= _config_int(to_save, "config_login_type")

        # LDAP configurator
        if whole_form and config.config_login_type == constants.LOGIN_LDAP:
            reboot, message = _configuration_ldap_helper(to_save)
            if message:
                return message
            reboot_required |= reboot

        # Remote login configuration
        _config_checkbox(to_save, "config_remote_login")
        if not config.config_remote_login:
            from .services import browser_sign_in
            browser_sign_in.drop_all()

        # Goodreads configuration
        _config_checkbox(to_save, "config_use_goodreads")
        _config_string(to_save, "config_goodreads_api_key")
        if services.goodreads_support:
            services.goodreads_support.connect(config.config_goodreads_api_key,
                                               config.config_use_goodreads)

        # Hardcover configuration
        # A deployment-managed override disables the checkbox in HTML, so it
        # submits no value. Preserve the stored fallback rather than silently
        # clearing it on an unrelated Basic Configuration save.
        if config.hardcover_sync_source() == "database":
            _config_checkbox(to_save, "config_hardcover_sync")
        _config_checkbox(to_save, "config_hardcover_annotations_sync")
        _config_string(to_save, "config_hardcover_token")

        # Google Books API key (lifts the anonymous quota of 1k req/IP/day to
        # the project's authenticated quota, default 100k/day). Optional.
        _config_string(to_save, "config_google_books_api_key")

        _config_int(to_save, "config_updatechannel")

        # Reverse proxy login configuration
        proxy_before = proxy_sign_in_settings()
        _config_checkbox(to_save, "config_allow_reverse_proxy_header_login")
        _config_string(to_save, "config_reverse_proxy_login_header_name")
        _config_checkbox(to_save, "config_reverse_proxy_auto_create_users")
        _config_checkbox(to_save, "config_reverse_proxy_header_for_devices")

        # Validate the Cloudflare Access fields before applying them
        access_error = _cloudflare_access_error(to_save)
        if access_error:
            return _configuration_result(access_error)
        _config_string(to_save, "config_reverse_proxy_access_team_domain")
        _config_string(to_save, "config_reverse_proxy_access_aud")
        # Header login off takes "proxy only" with it, so it can't come back by surprise.
        if not config.config_allow_reverse_proxy_header_login:
            to_save["config_reverse_proxy_only_sign_in"] = "off"
        _config_checkbox(to_save, "config_reverse_proxy_only_sign_in")
        proxy_problem = proxy_only_sign_in_problem(request, proxy_before, proxy_sign_in_settings())
        if proxy_problem:
            return _configuration_result(proxy_problem)

        # Validate reverse proxy configuration
        if config.config_reverse_proxy_auto_create_users and not config.config_allow_reverse_proxy_header_login:
            return _configuration_result(_('Auto-create users cannot be enabled without enabling reverse proxy authentication'))

        if config.config_reverse_proxy_auto_create_users and not config.config_reverse_proxy_login_header_name:
            return _configuration_result(_('Auto-create users requires a valid reverse proxy header name'))

        # OAuth configuration
        oauth_redirect_host_changed = False
        if "config_oauth_redirect_host" in to_save:
            old_host = getattr(config, 'config_oauth_redirect_host', '')
            new_host = to_save["config_oauth_redirect_host"].strip()

            # Validate OAuth redirect host format if provided
            if new_host:
                try:
                    # Add https:// if no scheme is provided
                    if not new_host.startswith(('http://', 'https://')):
                        new_host = f"https://{new_host}"
                        to_save["config_oauth_redirect_host"] = new_host

                    # Parse the URL to validate it
                    parsed = urlparse(new_host)
                    if not parsed.netloc:
                        return _configuration_result(_('Invalid OAuth Redirect Host format. Please include the full URL with protocol (e.g., https://your-domain.com)'))

                    # Warn if URL contains a path (could cause redirect URI issues)
                    if parsed.path and parsed.path != '/':
                        return _configuration_result(_('OAuth Redirect Host should not include a path. Use only the base URL (e.g., https://your-domain.com)'))

                except Exception:
                    return _configuration_result(_('Invalid OAuth Redirect Host format. Please include the full URL with protocol (e.g., https://your-domain.com)'))

            if old_host != new_host:
                oauth_redirect_host_changed = True

        _config_string(to_save, "config_oauth_redirect_host")

        if whole_form and config.config_login_type == constants.LOGIN_OAUTH:
            reboot, message = _configuration_oauth_helper(to_save)
            if message:
                return message
            reboot_required |= reboot or oauth_redirect_host_changed

        # logfile configuration
        reboot, message = _configuration_logfile_helper(to_save)
        if message:
            return message
        reboot_required |= reboot

        # security configuration
        _config_checkbox(to_save, "config_disable_standard_login")
        _config_checkbox(to_save, "config_enable_oauth_auto_forward")
        _config_checkbox(to_save, "config_enable_oauth_group_admin_management")
        _config_checkbox(to_save, "config_check_extensions")
        _config_checkbox(to_save, "config_use_https")
        _config_checkbox(to_save, "config_password_policy")
        _config_checkbox(to_save, "config_password_number")
        _config_checkbox(to_save, "config_password_lower")
        _config_checkbox(to_save, "config_password_upper")
        _config_checkbox(to_save, "config_password_character")
        _config_checkbox(to_save, "config_password_special")
        if not whole_form and "config_password_min_length" not in to_save:
            pass
        elif 0 < int(to_save.get("config_password_min_length", "0")) < 41:
            _config_int(to_save, "config_password_min_length")
        else:
            return _configuration_result(_('Password length has to be between 1 and 40'))
        reboot_required |= _config_int(to_save, "config_session")
        reboot_required |= _config_checkbox(to_save, "config_ratelimiter")
        reboot_required |= _config_string(to_save, "config_limiter_uri")
        reboot_required |= _config_string(to_save, "config_limiter_options")

        # Calibre content server configuration (validated before mutation)
        content_server_changed |= _config_checkbox(to_save, "config_calibre_server_enabled")
        content_server_changed |= _config_int(to_save, "config_calibre_server_port")
        content_server_changed |= _config_string(to_save, "config_calibre_server_listen")
        content_server_changed |= _config_checkbox(to_save, "config_calibre_server_anonymous_writes")
        content_server_changed |= _config_string(to_save, "config_calibre_server_trusted_ips")
        content_server_changed |= _config_string(to_save, "config_calibre_server_username")
        if to_save.get("config_calibre_server_password_e"):
            content_server_changed |= _config_string(to_save, "config_calibre_server_password_e")

        # Rarfile Content configuration
        _config_string(to_save, "config_rarfile_location")
        unrar_warning = None
        if "config_rarfile_location" in to_save:
            unrar_status = helper.check_unrar(config.config_rarfile_location)
            if unrar_status:
                # Store warning but don't prevent saving other settings
                unrar_warning = unrar_status
    except (OperationalError, InvalidRequestError) as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        _configuration_result(_("Oops! Database Error: %(error)s.", error=e.orig))

    config.save()
    if content_server_changed or content_server.configuration_identity() != server_before:
        if content_server.setting("config_calibre_server_enabled"):
            content_server.start()
        else:
            content_server.stop()
    kepub_note = None
    if queue_kepub_backfill:
        from .tasks.kepub_backfill import enqueue_kepub_backfill, is_kepub_backfill_pending
        if enqueue_kepub_backfill(current_user.name):
            kepub_note = ("success", _("Converting the missing KEPUBs. You can follow it under Tasks."))
        elif is_kepub_backfill_pending():
            kepub_note = ("info", _("The missing KEPUBs are already being converted. You can follow it under Tasks."))
        else:
            kepub_note = ("warning", _("KEPUB conversion was not queued. Check that the preference and Kepubify path are enabled."))
    # Keep the retired cwa.db auto-fetch flag synchronized solely for safe
    # rollback. Runtime consumers use ConfigSQL.hardcover_sync_enabled().
    effective_hardcover_sync, _hardcover_sync_changed = \
        schedule.reconcile_hardcover_configuration()
    hardcover_token_available = bool(config.resolved_hardcover_token())
    if (effective_hardcover_sync != prev_hardcover_sync
            or hardcover_token_available != prev_hardcover_token_available):
        schedule.refresh_hardcover_auto_fetch()
    apply_https_runtime_config()
    proxy_warning = None
    if kept_from := keep_admin_signed_in_locally():
        proxy_warning = _("Your proxy signs you in as “%(name)s”, who is not an admin, so this browser "
                          "keeps its current sign-in. Sign out to switch.", name=escape(kept_from))  # shown as HTML
    if reboot_required:
        web_server.stop(True)

    return _configuration_result(None, reboot_required, " ".join(filter(
        None, [unrar_warning, arch_warning, proxy_warning])), kepub_note)


@admi.route("/admin/config/clear_calibre_server_password", methods=['POST'])
@user_login_required
@admin_required
@content_server.configuration_update(on_busy=_library_busy_configuration_result)
def clear_calibre_server_password():
    config.config_calibre_server_password_e = ""
    config.save()
    if content_server.setting("config_calibre_server_enabled") and not content_server.setting("config_calibre_server_anonymous_writes"):
        # No password means no authentication; the server stays down until a
        # new one is saved rather than restarting open (#2210 review).
        content_server.stop()
    elif content_server.setting("config_calibre_server_enabled"):
        content_server.start()
    return _configuration_result()


def _configuration_result(error_flash=None, reboot=False, warning_flash=None, note=None):
    """The save's answer. ``note`` is one more ``(alert type, message)`` to show with it."""
    resp = {}
    if error_flash:
        log.error(error_flash)
        config.load()
        resp['result'] = [{'type': "danger", 'message': error_flash}]
    else:
        resp['result'] = [{'type': "success", 'message': _("Calibre-Web NextGen configuration updated")}]
        # Add warning message if present (configuration was saved, but with a warning)
        if warning_flash:
            log.warning(warning_flash)
            resp['result'].append({'type': "warning", 'message': warning_flash})
        if note:
            resp['result'].append({'type': note[0], 'message': note[1]})
    resp['reboot'] = reboot
    resp['config_upload'] = config.config_upload_formats
    resp['calibre_server_password_set'] = bool(content_server.setting("config_calibre_server_password_e"))
    resp['calibre_server_password_env'] = getattr(config, 'config_calibre_server_env', {}).get('password', False)
    return Response(json.dumps(resp), mimetype='application/json')


def _db_configuration_result(error_flash=None, gdrive_error=None):
    gdrive_authenticate = not is_gdrive_ready()
    gdrivefolders = []
    if not gdrive_error and config.config_use_google_drive:
        gdrive_error = gdriveutils.get_error_text()
    if gdrive_error and gdrive_support:
        log.error(gdrive_error)
        gdrive_error = _(gdrive_error)
        flash(gdrive_error, category="error")
    else:
        if not gdrive_authenticate and gdrive_support:
            gdrivefolders = gdriveutils.listRootFolders()
    if error_flash:
        log.error(error_flash)
        config.load()
        flash(error_flash, category="error")
    elif request.method == "POST" and not gdrive_error:
        flash(_("Database Settings updated"), category="success")

    return render_title_template("config_db.html",
                                 config=config,
                                 backup_root=constants.config_path("backup"),
                                 library_location_locked=constants.library_location_is_automounted(),
                                 show_authenticate_google_drive=gdrive_authenticate,
                                 gdriveError=gdrive_error,
                                 gdrivefolders=gdrivefolders,
                                 feature_support=feature_support,
                                 title=_("Database Configuration"), page="dbconfig")


def _handle_new_user(to_save, content, languages, translations, kobo_support):
    content.default_language = to_save["default_language"]
    # Only a locale we ship may be stored: get_locale() returns it verbatim
    # on every later request (F-011141).
    validated_locale = sanitize_locale_for_write(to_save.get("locale"))
    if validated_locale:
        content.locale = validated_locale

    content.sidebar_view = sum(int(key[5:]) for key in to_save if key.startswith('show_'))
    if "show_detail_random" in to_save:
        content.sidebar_view |= constants.DETAIL_RANDOM

    # The form has no boxes for book sources: those start as the defaults say.
    content.role = (constants.selected_roles(to_save)
                    | constants.preserved_roles(to_save, config.config_default_role))
    content.share_shelfs = to_save.get("share_shelfs") == "on"
    # Seed the account with the instance default theme (Admin -> Theme). The
    # account owns its theme from here on, via Account -> Theme in the New UI.
    try:
        content.theme = config_theme_code(config.config_theme)
    except Exception:
        pass
    try:
        if not to_save["name"] or not to_save["email"] or not to_save["password"]:
            log.info("Missing entries on new user")
            raise Exception(_("Oops! Please complete all fields."))
        content.password = generate_password_hash(helper.valid_password(to_save.get("password", "")))
        content.email = check_email(to_save["email"])
        # Query username, if not existing, change
        content.name = check_username(to_save["name"])
        if to_save.get("kindle_mail"):
            content.kindle_mail = valid_email(to_save["kindle_mail"])
        if config.config_public_reg and not check_valid_domain(content.email):
            log.info("E-mail: {} for new user is not from valid domain".format(content.email))
            raise Exception(_("E-mail is not from valid domain"))
    except Exception as ex:
        flash(str(ex), category="error")
        opds_context = _build_opds_context(content)
        magic_shelf_context = _build_magic_shelf_order_context(content)
        return render_title_template("user_edit.html", new_user=1, content=content,
                                     config=config,
                                     restriction_is_bool=(restricted_column_datatype(
                                         config.config_restricted_column) == "bool"),
                                     translations=translations,
                                     languages=languages, title=_("Add new user"), page="newuser",
                                     kobo_support=kobo_support, registered_oauth=oauth_bb.oauth_check,
                                     opds_root_order_string=opds_context["opds_root_order_string"],
                                     opds_hidden_entries_string=opds_context["opds_hidden_entries_string"],
                                     opds_root_labels=opds_context["opds_root_labels"],
                                     magic_shelf_order_string=magic_shelf_context["magic_shelf_order_string"],
                                     magic_shelf_order_labels=magic_shelf_context["magic_shelf_order_labels"],
                                     magic_shelf_order_mode=magic_shelf_context["magic_shelf_order_mode"])
    try:
        content.allowed_tags = config.config_allowed_tags
        content.denied_tags = config.config_denied_tags
        content.allowed_column_value = config.config_allowed_column_value
        content.denied_column_value = config.config_denied_column_value
        # An unchecked, visible checkbox is an explicit whole-library choice.
        # When Kobo is disabled the form has no control: retain the new-user
        # default so enabling Kobo later cannot unexpectedly send everything.
        if kobo_support:
            content.kobo_only_shelves_sync = to_save.get("kobo_only_shelves_sync") == "on"
        else:
            content.kobo_only_shelves_sync = 1
        content.kobo_two_way_annotation_sync = (
            to_save.get("kobo_two_way_annotation_sync", 0) == "on"
        )
        content.opds_only_shelves_sync = to_save.get("opds_only_shelves_sync", 0) == "on"
        content.opds_shelves_newest_first = to_save.get("opds_shelves_newest_first", 0) == "on"
        seed_new_user_ui_font_defaults(content, config)
        ub.session.add(content)
        ub.session.commit()
        flash(_("User '%(user)s' created", user=content.name), category="success")
        log.debug("User {} created".format(content.name))
        return redirect(url_for('admin.admin'))
    except IntegrityError:
        ub.session.rollback()
        log.error("Found an existing account for {} or {}".format(content.name, content.email))
        flash(_("Oops! An account already exists for this Email. or name."), category="error")
    except OperationalError as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        flash(_("Oops! Database Error: %(error)s.", error=e.orig), category="error")


def _delete_user(content):
    if ub.session.query(ub.User).filter(ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
                                        ub.User.id != content.id).count():
        if content.name != "Guest":
            # Everything app.db holds for the account — per-user-book rows,
            # devices and their ledgers, KOReader progress, shelves and magic
            # shelves, credentials — goes through the single enumerator. The
            # hand-written list that used to live here fell behind the schema
            # and left devices, reading positions and magic shelves behind.
            name = content.name
            user_account_data.purge_user_account(content.id)
            ub.session_commit()
            log.info("User {} deleted".format(name))
            return _("User '%(nick)s' deleted", nick=name)
        else:
            # log.warning(_("Can't delete Guest User"))
            raise Exception(_("Can't delete Guest User"))
    else:
        # log.warning("No admin user remaining, can't delete user")
        raise Exception(_("No admin user remaining, can't delete user"))


def _handle_edit_user(to_save, content, languages, translations, kobo_support):
    if to_save.get("delete"):
        try:
            flash(_delete_user(content), category="success")
        except Exception as ex:
            log.error(ex)
            flash(str(ex), category="error")
        return redirect(url_for('admin.admin'))
    # Proceed with remaining updates (previously skipped when 'theme' in to_save)
    if not ub.session.query(ub.User).filter(ub.User.role.op('&')(constants.ROLE_ADMIN) == constants.ROLE_ADMIN,
                                            ub.User.id != content.id).count() and 'admin_role' not in to_save:
        log.warning("No admin user remaining, can't remove admin role from {}".format(content.name))
        flash(_("No admin user remaining, can't remove admin role"), category="error")
        return redirect(url_for('admin.admin'))

    from . import user_library
    desired_library_mode = to_save.get(
        "library_mode", user_library.mode_for_user(content)
    )
    if desired_library_mode not in constants.LIBRARY_MODES:
        flash(_("Invalid library mode"), category="error")
        return "", 400
    # The checkbox only applies alongside the My Library radio. Pass even a
    # stale form's choice to the validator instead of silently ignoring it.
    library_start_empty = bool(
        to_save.get("library_start_empty")
        and desired_library_mode == constants.LIBRARY_MODE_PERSONAL
    )
    auto_add_was_on = user_library.auto_adds_new_books(content)
    library_seed_prepared = False
    if (desired_library_mode == constants.LIBRARY_MODE_PERSONAL
            and not bool(content.user_library_seeded)
            and not library_start_empty):
        try:
            # Seed before mutating the rest of the combined admin form. Its
            # bounded commits must never make unrelated half-validated edits
            # durable; the membership rows remain dormant if a later field
            # fails validation.
            user_library.prepare_user_library_seed(content)
            library_seed_prepared = True
        except Exception as ex:
            ub.session.rollback()
            flash(str(ex), category="error")
            return "", 400

    val = [int(k[5:]) for k in to_save if k.startswith('show_') and not k.startswith('show_magic_shelf_') and not k.startswith('show_custom_shelf_') and not k.startswith('show_cc_')]
    sidebar, __ = get_sidebar_config()
    for element in sidebar:
        value = element['visibility']
        if value in val and not content.check_visibility(value):
            content.sidebar_view |= value
        elif value not in val and content.check_visibility(value):
            content.sidebar_view &= ~value

    if to_save.get("Show_detail_random"):
        content.sidebar_view |= constants.DETAIL_RANDOM
    else:
        content.sidebar_view &= ~constants.DETAIL_RANDOM

    old_state = content.kobo_only_shelves_sync
    content.kobo_only_shelves_sync = int(to_save.get("kobo_only_shelves_sync") == "on") or 0
    if kobo_sync_status.needs_shelf_reconciliation(old_state, content.kobo_only_shelves_sync):
        # Before the commit here: a failed save rolls the tombstones back with
        # the setting, so the two cannot disagree.
        kobo_sync_status.update_on_sync_shelfs(content.id)
    content.opds_only_shelves_sync = int(to_save.get("opds_only_shelves_sync") == "on") or 0
    content.opds_shelves_newest_first = int(to_save.get("opds_shelves_newest_first") == "on") or 0
    if "kobo_two_way_annotation_sync_present" in to_save:
        content.kobo_two_way_annotation_sync = int(
            to_save.get("kobo_two_way_annotation_sync") == "on"
        ) or 0
    # Auto-send and metadata fetch settings
    content.auto_send_enabled = to_save.get("auto_send_enabled") == "on"
    content.auto_metadata_fetch = to_save.get("auto_metadata_fetch") == "on"

    # OPDS root order
    opds_order_raw = to_save.get("opds_root_order", "").strip()
    if opds_order_raw:
        from .opds import normalize_opds_root_order
        opds_order_list = [item.strip() for item in opds_order_raw.split(',') if item.strip()]
        normalized_order = normalize_opds_root_order(opds_order_list)
        if content.view_settings is None:
            content.view_settings = {}
        content.view_settings.setdefault('opds', {})['root_order'] = normalized_order
        flag_modified(content, "view_settings")
    else:
        if content.view_settings and content.view_settings.get('opds', {}).get('root_order'):
            content.view_settings['opds'].pop('root_order', None)
            if not content.view_settings['opds']:
                content.view_settings.pop('opds', None)
            flag_modified(content, "view_settings")

    # OPDS hidden entries
    opds_hidden_raw = to_save.get("opds_hidden_entries", "").strip()
    if opds_hidden_raw:
        from .opds import OPDS_ROOT_ENTRY_DEFS
        hidden_entries = [item.strip() for item in opds_hidden_raw.split(',') if item.strip()]
        hidden_entries = [key for key in hidden_entries if key in OPDS_ROOT_ENTRY_DEFS]
        if content.view_settings is None:
            content.view_settings = {}
        content.view_settings.setdefault('opds', {})['hidden_entries'] = hidden_entries
        flag_modified(content, "view_settings")
    else:
        if content.view_settings and content.view_settings.get('opds', {}).get('hidden_entries'):
            content.view_settings['opds'].pop('hidden_entries', None)
            if not content.view_settings['opds']:
                content.view_settings.pop('opds', None)
            flag_modified(content, "view_settings")

    # Magic shelf order settings
    from . import magic_shelf
    magic_shelf_order_raw = to_save.get("magic_shelf_order", "").strip()
    magic_shelf_order_mode = to_save.get("magic_shelf_order_mode", magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE)
    if magic_shelf_order_mode not in magic_shelf.MAGIC_SHELF_ORDER_MODES:
        magic_shelf_order_mode = magic_shelf.DEFAULT_MAGIC_SHELF_ORDER_MODE

    accessible_shelves = ub.session.query(ub.MagicShelf).filter(
        or_(
            ub.MagicShelf.is_public == 1,
            ub.MagicShelf.user_id == content.id
        )
    ).all()
    accessible_ids = {s.id for s in accessible_shelves}
    magic_shelf_order_list = []
    if magic_shelf_order_raw:
        for item in [item.strip() for item in magic_shelf_order_raw.split(',') if item.strip()]:
            try:
                shelf_id = int(item)
            except ValueError:
                continue
            if shelf_id in accessible_ids and shelf_id not in magic_shelf_order_list:
                magic_shelf_order_list.append(shelf_id)

    if content.view_settings is None:
        content.view_settings = {}
    magic_shelf_settings = content.view_settings.setdefault('magic_shelves', {})
    magic_shelf_settings['order_mode'] = magic_shelf_order_mode
    if magic_shelf_order_list:
        magic_shelf_settings['order'] = magic_shelf_order_list
    else:
        magic_shelf_settings.pop('order', None)
    flag_modified(content, "view_settings")
    
    # Handle hidden magic shelf templates and custom shelves
    if not content.is_anonymous:
        # Get all system template keys
        all_template_keys = set(magic_shelf.SYSTEM_SHELF_TEMPLATES.keys())
        # Get currently hidden items for this user
        current_hidden = ub.session.query(ub.HiddenMagicShelfTemplate).filter(
            ub.HiddenMagicShelfTemplate.user_id == content.id
        ).all()
        current_hidden_template_keys = {h.template_key for h in current_hidden if h.template_key}
        current_hidden_shelf_ids = {h.shelf_id for h in current_hidden if h.shelf_id}
        
        # Handle system templates
        visible_template_keys = {key for key in all_template_keys if to_save.get(f"show_magic_shelf_{key}") == "on"}
        should_be_hidden_templates = all_template_keys - visible_template_keys
        
        # Add newly hidden templates
        for key in should_be_hidden_templates:
            if key not in current_hidden_template_keys:
                new_hidden = ub.HiddenMagicShelfTemplate(
                    user_id=content.id,
                    template_key=key
                )
                ub.session.add(new_hidden)
                log.info(f"User {content.id} hid system shelf template '{key}'")
        
        # Remove templates that should no longer be hidden
        for hidden in current_hidden:
            if hidden.template_key and hidden.template_key in visible_template_keys:
                ub.session.delete(hidden)
                log.info(f"User {content.id} unhid system shelf template '{hidden.template_key}'")
        
        # Handle custom public shelves - get all available ones
        all_public_shelves = ub.session.query(ub.MagicShelf).filter(
            ub.MagicShelf.is_public == 1,
            ub.MagicShelf.user_id != content.id,
            ub.MagicShelf.is_system.is_(False)
        ).all()
        
        # Check which ones should be visible (checked)
        visible_shelf_ids = {s.id for s in all_public_shelves if to_save.get(f"show_custom_shelf_{s.id}") == "on"}
        
        # Hide shelves that are unchecked but not currently hidden
        for shelf in all_public_shelves:
            if shelf.id not in visible_shelf_ids and shelf.id not in current_hidden_shelf_ids:
                new_hidden = ub.HiddenMagicShelfTemplate(
                    user_id=content.id,
                    shelf_id=shelf.id
                )
                ub.session.add(new_hidden)
                log.info(f"User {content.id} hid custom shelf {shelf.id}")
        
        # Unhide shelves that are checked but currently hidden
        for hidden in current_hidden:
            if hidden.shelf_id and hidden.shelf_id in visible_shelf_ids:
                ub.session.delete(hidden)
                log.info(f"User {content.id} unhid custom shelf {hidden.shelf_id}")
    
    if to_save.get("default_language"):
        content.default_language = to_save["default_language"]
    if to_save.get("locale"):
        # Same rule as the ajax field editor above: assign only when we ship it.
        validated_locale = sanitize_locale_for_write(to_save["locale"])
        if validated_locale:
            content.locale = validated_locale
    try:
        anonymous = content.is_anonymous
        # Book-source access is granted on the admin Book sources page, which
        # this form knows nothing about. Rebuilding the mask from the posted
        # checkboxes alone silently revoked it on any edit, even an email change.
        content.role = (constants.selected_roles(to_save)
                        | constants.preserved_roles(to_save, content.role))
        if "share_shelfs_present" in to_save:
            content.share_shelfs = to_save.get("share_shelfs") == "on"
        if anonymous:
            content.role |= constants.ROLE_ANONYMOUS
        else:
            content.role &= ~constants.ROLE_ANONYMOUS
            if to_save.get("password", ""):
                content.password = generate_password_hash(helper.valid_password(to_save.get("password", "")))
                sign_ins.end_others(content.id)
        new_email = valid_email(to_save.get("email", content.email))
        if not new_email:
            raise Exception(_("Email can't be empty and has to be a valid Email"))
        if new_email != content.email:
            content.email = check_email(new_email, content.id)
        # Query username, if not existing, change
        if to_save.get("name", content.name) != content.name:
            if to_save.get("name") == "Guest":
                raise Exception(_("Guest Name can't be changed"))
            content.name = check_username(to_save["name"], content.id)
        if "allow_additional_ereader_emails" in to_save:
            content.allow_additional_ereader_emails = to_save.get("allow_additional_ereader_emails") == "on"
        else:
            content.allow_additional_ereader_emails = False
        if to_save.get("kindle_mail") != content.kindle_mail:
            content.kindle_mail = valid_email(to_save["kindle_mail"]) if to_save["kindle_mail"] else ""
        if to_save.get("kindle_mail_subject") is not None:
            content.kindle_mail_subject = (to_save.get("kindle_mail_subject", "") or "").strip()
        save_cc_visibility(content, get_custom_column_visibility_options(content), to_save)

    except Exception as ex:
        log.error(ex)
        # Nothing from a rejected form is saved. Returning nothing lets
        # edit_user render the page with its full context; a second, partial
        # render here missed the shelf lists and turned the message into a 500.
        ub.session.rollback()
        flash(str(ex), category="error")
        return None
    try:
        user_library.set_library_mode(
            content,
            desired_library_mode,
            seed_rows_prepared=library_seed_prepared,
            commit=False,
            start_empty=library_start_empty,
        )
        # Taking the browse role away just turned the option off; the form still
        # carries the box as it was drawn, which is not a new choice.
        ended_with_role = auto_add_was_on and not user_library.auto_adds_new_books(content)
        if "library_auto_add_present" in to_save and not ended_with_role:
            user_library.set_auto_add(content, "library_auto_add" in to_save)
        ub.session.commit()
        flash(_("User '%(nick)s' updated", nick=content.name), category="success")
    except user_library.UserLibraryError as ex:
        ub.session.rollback()
        log.error(ex)
        flash(str(ex), category="error")
    except IntegrityError as ex:
        ub.session.rollback()
        log.error("An unknown error occurred while changing user: {}".format(str(ex)))
        flash(_("Oops! An unknown error occurred. Please try again later."), category="error")
    except OperationalError as e:
        ub.session.rollback()
        log.error_or_exception("Settings Database error: {}".format(e))
        flash(_("Oops! Database Error: %(error)s.", error=e.orig), category="error")
    return ""


def extract_user_data_from_field(user, field):
    match = re.search(field + r"=(.*?)($|(?<!\\),)", user, re.IGNORECASE | re.UNICODE)
    if match:
        return match.group(1)
    else:
        raise Exception("Could Not Parse LDAP User: {}".format(user))


def extract_dynamic_field_from_filter(user, filtr):
    match = re.search(r"([a-zA-Z0-9-]+)=%s", filtr, re.IGNORECASE | re.UNICODE)
    if match:
        return match.group(1)
    else:
        raise Exception("Could Not Parse LDAP Userfield: {}", user)


def extract_user_identifier(user, filtr):
    dynamic_field = extract_dynamic_field_from_filter(user, filtr)
    return extract_user_data_from_field(user, dynamic_field)


@admi.route("/admin/test_oidc", methods=["POST"])
@user_login_required
@admin_required
def test_oidc():
    url = request.get_json().get('url')
    if not url:
        return json.dumps({'success': False, 'message': 'URL is required.'}), 400

    if not url.startswith('http'):
        url = 'https://' + url

    discovery_url = url.rstrip('/') + '/.well-known/openid-configuration'

    try:
        response = requests.get(discovery_url, timeout=5, verify=constants.OAUTH_SSL_STRICT)
        response.raise_for_status()
        # Try to parse the JSON and extract useful information
        oidc_config = response.json()

        # Extract key endpoints for validation
        endpoints = []
        if 'authorization_endpoint' in oidc_config:
            endpoints.append('authorization')
        if 'token_endpoint' in oidc_config:
            endpoints.append('token')
        if 'userinfo_endpoint' in oidc_config:
            endpoints.append('userinfo')

        endpoint_info = " Found endpoints: " + ', '.join(endpoints) + "." if endpoints else ""

        return json.dumps({
            'success': True,
            'message': _('Connection successful! OIDC discovery endpoint is accessible.%(endpoints)s',
                        endpoints=endpoint_info)
        })
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            return json.dumps({'success': False, 'message': _('Connection failed: OIDC discovery endpoint not found (404). Check if the base URL is correct.')}), 200
        else:
            return json.dumps({'success': False, 'message': _('Connection failed: Server returned status code %(code)s', code=e.response.status_code)}), 200
    except requests.exceptions.ConnectionError:
        return json.dumps({'success': False, 'message': _('Connection failed: Could not connect to server. Check the URL and network connectivity.')}), 200
    except requests.exceptions.Timeout:
        return json.dumps({'success': False, 'message': _('Connection failed: Request timed out. The server may be slow or unreachable.')}), 200
    except ValueError:
        return json.dumps({'success': False, 'message': _('Connection failed: Server returned invalid JSON. This may not be an OIDC endpoint.')}), 200
    except Exception as e:
        log.error("OIDC test connection failed: %s", e)
        return json.dumps({'success': False, 'message': _('Connection failed: %(error)s', error=str(e))}), 200


@admi.route("/admin/test_metadata", methods=["POST"])
@user_login_required
@admin_required
def test_metadata():
    metadata_url = request.get_json().get('url')
    if not metadata_url:
        return json.dumps({'success': False, 'message': 'Metadata URL is required.'}), 400

    if not metadata_url.startswith('http'):
        metadata_url = 'https://' + metadata_url

    try:
        response = requests.get(metadata_url, timeout=5, verify=constants.OAUTH_SSL_STRICT)
        response.raise_for_status()
        data = response.json()

        # Validate that it contains required OIDC fields
        required_fields = ['issuer', 'authorization_endpoint', 'token_endpoint']
        missing_fields = [field for field in required_fields if not data.get(field)]

        if missing_fields:
            return json.dumps({
                'success': False,
                'message': _('Metadata is missing required OIDC fields: %(fields)s. This may not be a valid OIDC metadata endpoint.',
                            fields=', '.join(missing_fields))
            }), 200

        # Count available OAuth endpoints for user feedback
        oauth_endpoints = ['authorization_endpoint', 'token_endpoint', 'userinfo_endpoint',
                          'end_session_endpoint', 'introspection_endpoint', 'revocation_endpoint']
        found_endpoints = [ep for ep in oauth_endpoints if ep in data]
        endpoint_count = len(found_endpoints)
        has_userinfo = 'userinfo_endpoint' in data

        message = _('Metadata URL is valid! Found %(count)s OAuth endpoints.', count=endpoint_count)
        if has_userinfo:
            message += _(' User info endpoint is available.')
        else:
            message += _(' Note: User info endpoint not found - this may cause authentication issues.')

        return json.dumps({'success': True, 'message': message})
    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 404:
            return json.dumps({'success': False, 'message': _('Metadata URL not found (404). Please check the URL is correct.')}), 200
        else:
            return json.dumps({'success': False, 'message': _('Connection failed: Server returned status code %(code)s', code=e.response.status_code)}), 200
    except requests.exceptions.ConnectionError:
        return json.dumps({'success': False, 'message': _('Connection failed: Could not connect to metadata URL. Check the URL and network connectivity.')}), 200
    except requests.exceptions.Timeout:
        return json.dumps({'success': False, 'message': _('Connection failed: Request timed out.')}), 200
    except ValueError:
        return json.dumps({'success': False, 'message': _('Connection failed: Invalid JSON in response.')}), 200
    except Exception as e:
        log.error("Metadata test failed: %s", e)
        return json.dumps({'success': False, 'message': _('An unknown error occurred.')}), 200

def _acquire_restore_file_lock(lock_name):
    """Acquire a persistent, non-truncating lock file or return None if held."""
    lock_path = os.path.join(tempfile.gettempdir(), lock_name)
    lock_handle = open(lock_path, "a+", encoding="utf-8")
    try:
        if not file_lock.acquire(lock_handle.fileno(), blocking=False):
            lock_handle.close()
            return None
    except Exception:
        lock_handle.close()
        raise
    return lock_handle


def _release_restore_locks(lock_handles):
    for handle in lock_handles:
        try:
            file_lock.release(handle.fileno())
        except Exception:
            pass
        try:
            handle.close()
        except Exception:
            pass


def _acquire_restore_lock():
    return _acquire_restore_file_lock("restore_calibre_db.lock")


def _acquire_restore_service_locks():
    """Pause restore-sensitive services, returning the blocker if one is active."""
    lock_handles = []
    try:
        for lock_name, service_name in (
            ("ingest_processor.lock", "ingest"),
            ("cover_enforcer.lock", "cover_enforcer"),
        ):
            handle = _acquire_restore_file_lock(lock_name)
            if handle is None:
                _release_restore_locks(lock_handles)
                return [], service_name
            lock_handles.append(handle)
    except Exception:
        _release_restore_locks(lock_handles)
        raise
    return lock_handles, None


# --- Last Resort Calibre DB Restore ---
@admi.route("/admin/restore_calibre_db", methods=["POST"])
@user_login_required
@admin_required
def restore_calibre_db():
    """Restore Calibre metadata.db and clean app.db book-linked tables (last resort recovery)."""
    lock_handles = []
    content_server_hold = None
    try:
        restore_lock = _acquire_restore_lock()
        if restore_lock is None:
            flash(_("Restore already in progress."), category="error")
            return redirect(url_for("admin.db_configuration"))
        lock_handles.append(restore_lock)

        if not config.config_calibre_dir:
            flash(_("Restore failed: Calibre library path is not configured."), category="error")
            return redirect(url_for("admin.db_configuration"))

        metadata_path = os.path.join(config.config_calibre_dir, "metadata.db")
        if not os.path.exists(metadata_path):
            flash(_("Restore failed: metadata.db not found at %(path)s", path=metadata_path), category="error")
            return redirect(url_for("admin.db_configuration"))

        app_db_path = (
            ub.app_DB_path
            or cli_param.settings_path
            or constants.config_path("app.db")
        )
        if not os.path.exists(app_db_path):
            flash(_("Restore failed: app.db not found at %(path)s", path=app_db_path), category="error")
            return redirect(url_for("admin.db_configuration"))

        service_lock_handles, blocking_service = _acquire_restore_service_locks()
        if blocking_service == "ingest":
            flash(_("An ingest run is in progress; try again when it finishes."), category="error")
            return redirect(url_for("admin.db_configuration"))
        if blocking_service == "cover_enforcer":
            flash(_("Cover enforcement is in progress; try again when it finishes."), category="error")
            return redirect(url_for("admin.db_configuration"))
        lock_handles.extend(service_lock_handles)

        # calibredb's check_library/restore_database need the library path
        # itself, which a running content server holds open (#2210 review).
        content_server_hold = content_server.hold_library(exclusive=True)

        # 1. Backup both DBs
        backup_dir = constants.config_path(
            "backup", f"restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        )
        os.makedirs(backup_dir, exist_ok=True)
        copy_sqlite_database(metadata_path, os.path.join(backup_dir, "metadata.db.bak"))
        copy_sqlite_database(app_db_path, os.path.join(backup_dir, "app.db.bak"))

        log_path = os.path.join(backup_dir, "restore.log")
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write(f"Restore started at {datetime.now().isoformat()}\n")

        # Close active sessions to reduce lock contention
        try:
            calibre_db.dispose()
        except Exception as e:
            log.warning("Failed to dispose sessions before restore: %s", e)

        # 2. Run calibredb check_library (pre)
        calibredb_binary = get_calibre_binarypath("calibredb")
        check_cmd = [
            calibredb_binary, "check_library",
            "--with-library", config.config_calibre_dir
        ]
        check_result = subprocess.run(check_cmd, capture_output=True, text=True, timeout=300,
                                      **content_server_hold.child_ownership())
        log.info("calibredb check_library (pre) output: %s\n%s", check_result.stdout, check_result.stderr)
        if check_result.returncode != 0:
            log.warning("calibredb check_library (pre) returned code %s", check_result.returncode)
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write("\n[check_library pre]\n")
            log_file.write(check_result.stdout or "")
            log_file.write(check_result.stderr or "")

        # 3. Run calibredb restore_database
        restore_cmd = [
            calibredb_binary, "restore_database",
            "--with-library", config.config_calibre_dir,
            "--really-do-it"
        ]
        result = subprocess.run(restore_cmd, capture_output=True, text=True, timeout=1200,
                                **content_server_hold.child_ownership())
        log.info("calibredb restore_database output: %s\n%s", result.stdout, result.stderr)
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write("\n[restore_database]\n")
            log_file.write(result.stdout or "")
            log_file.write(result.stderr or "")
        if result.returncode != 0:
            flash(_("Restore failed: %(err)s", err=result.stderr), category="error")
            return redirect(url_for("admin.db_configuration"))

        # 4. Wipe all book-linked tables in app.db
        from sqlalchemy import text as sql_text
        # NOTE: annotation_sync_target MUST come before annotation in this list
        # because of the FK ON DELETE CASCADE direction.
        book_tables = [
            "book_shelf_link", "book_read_link", "bookmark", "archived_book", "kobo_synced_books",
            "kobo_reading_state", "kobo_bookmark", "kobo_statistics",
            "annotation_sync_target", "annotation",
            "hardcover_book_blacklist", "hardcover_match_queue", "downloads", "magic_shelf_cache"
        ]
        try:
            for table in book_tables:
                ub.session.execute(sql_text(f"DELETE FROM {table}"))
            ub.session.commit()
        except Exception as e:
            log.error("Failed to wipe book-linked tables: %s", e)
            ub.session.rollback()
            flash(_("Restore completed but app.db cleanup failed. See logs for details."), category="error")
            return redirect(url_for("admin.db_configuration"))

        # 5. Run calibredb check_library (post)
        check_result_post = subprocess.run(check_cmd, capture_output=True, text=True, timeout=300,
                                      **content_server_hold.child_ownership())
        log.info("calibredb check_library (post) output: %s\n%s", check_result_post.stdout, check_result_post.stderr)
        if check_result_post.returncode != 0:
            log.warning("calibredb check_library (post) returned code %s", check_result_post.returncode)
        with open(log_path, "a", encoding="utf-8") as log_file:
            log_file.write("\n[check_library post]\n")
            log_file.write(check_result_post.stdout or "")
            log_file.write(check_result_post.stderr or "")

        # 6. Reconnect CalibreDB to clear stale sessions
        try:
            if not calibre_db.reconnect_db(config, ub.app_DB_path):
                flash(_('The library is still in use, so it was not reconnected. Try again in a moment.'),
                      category="warning")
        except Exception as e:
            log.error("Failed to reconnect CalibreDB after restore: %s", e)

        flash(_("Restore complete. Backups and restore log saved to %(dir)s. All book-linked data was reset.", dir=backup_dir), category="success")
        return redirect(url_for("admin.db_configuration"))
    except Exception as e:
        log.error(f"Restore failed: {e}")
        flash(_("Restore failed: %(err)s", err=str(e)), category="error")
        return redirect(url_for("admin.db_configuration"))
    finally:
        _release_restore_locks(lock_handles)
        if content_server_hold is not None:
            content_server_hold.release()
