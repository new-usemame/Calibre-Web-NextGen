# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import filecmp
import os
from contextlib import contextmanager
from types import SimpleNamespace
import random
import io
import mimetypes
import tempfile
import threading
import time
import hashlib
import re
import regex
import shutil
import socket
import platform
from functools import partial
from datetime import datetime, timedelta, timezone
import requests
import unidecode
from uuid import uuid4

from PIL import Image as PILImage, ImageOps

from flask import send_from_directory, make_response, abort, url_for, Response, after_this_request, has_request_context, request
from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from flask_babel import get_locale
from .cw_login import current_user
from .cover_version import COVER_VERSION_ARG, cover_version_token
from sqlalchemy.sql.expression import true, false, and_, or_, text, func
from sqlalchemy.exc import InvalidRequestError, OperationalError, SQLAlchemyError
from werkzeug.datastructures import Headers
from werkzeug.http import parse_options_header
from werkzeug.security import generate_password_hash
from markupsafe import escape
from urllib.parse import quote, urlparse

from .utils.filename_sanitizer import build_content_disposition

try:
    from . import cw_advocate
    from .cw_advocate.exceptions import UnacceptableAddressException
    use_advocate = True
except ImportError:
    use_advocate = False
    advocate = requests
    UnacceptableAddressException = MissingSchema = BaseException

from . import calibre_db, cli_param, constants
from .string_helper import strip_whitespaces
from .tasks.convert import TaskConvert
from . import logger, config, db, ub, fs
from . import gdriveutils as gd
from .constants import (STATIC_DIR as _STATIC_DIR, CACHE_TYPE_THUMBNAILS, THUMBNAIL_TYPE_COVER, THUMBNAIL_TYPE_SERIES,
                        SUPPORTED_CALIBRE_BINARIES, EXTENSIONS_CONVERT_TO)
from .subproc_wrapper import process_wait
from .services.file_move import copy_with_metadata_fallback, move_path
from .services import parallel, sign_ins, small_screen_epub
from .services.cover_url_validator import cover_fetch_headers
from .services.conversion_capabilities import get_conversion_capabilities
from .services.opds_filename import render_filename as render_opds_filename

# Track books with pending thumbnail generation to prevent duplicate tasks
_pending_thumbnail_books = set()

from cps.cwa_db_loader import load_cwa_db  # noqa: E402
CWA_DB = load_cwa_db().CWA_DB
from .services.worker import WorkerThread, STAT_FINISH_SUCCESS  # noqa: E402
from .tasks.mail import TaskEmail  # noqa: E402
from .tasks.thumbnail import (  # noqa: E402
    TaskClearCoverThumbnailCache,
    TaskGenerateCoverThumbnails,
)
from .tasks.metadata_backup import TaskBackupMetadata  # noqa: E402
from .file_helper import get_temp_dir  # noqa: E402
from .epub_helper import (  # noqa: E402
    create_new_metadata_backup,
    get_content_opf,
    merge_kepub_metadata,
    updateEpub,
)
from .embed_helper import do_calibre_export  # noqa: E402

log = logger.create()

# Bound decoded work before Pillow allocates the raster. Encoded-byte limits
# alone do not protect against tiny, highly compressed decompression bombs.
MAX_COVER_PIXELS = 25_000_000
MAX_COVER_DIMENSION = 12_000


def validate_cover_dimensions(width, height):
    """Reject unreasonable cover geometry before any full image decode."""
    try:
        width = int(width)
        height = int(height)
    except (TypeError, ValueError):
        raise ValueError("cover dimensions are invalid")
    if (width < 1 or height < 1
            or width > MAX_COVER_DIMENSION
            or height > MAX_COVER_DIMENSION
            or width * height > MAX_COVER_PIXELS):
        raise ValueError(
            "cover dimensions exceed the {} pixel / {}px limits".format(
                MAX_COVER_PIXELS, MAX_COVER_DIMENSION,
            )
        )
    return width, height


def mark_book_modified(book, *, set_dirty=True, unsync=False, metadata_only=False):
    """Single source of truth for "this book changed".

    Stamps ``book.last_modified`` — the value that drives BOTH the web
    cover/metadata cache-buster (the jinjia ``last_modified`` filter feeding
    the ``c=`` param on every cover URL) AND Kobo native sync selection
    (``Books.last_modified > sync_token.books_last_modified``). Forgetting it
    is why a cover change could fail to propagate (fork #340).

    Optional steps mirror what the various edit paths need:
      * ``set_dirty``  → queue CWA metadata write-back (``set_metadata_dirty``).
      * ``unsync``     → drop Kobo synced-book records for all users so every
                         device re-pulls (``remove_synced_book(all=True)``).
      * ``metadata_only`` → the book's file stays as it is (title, tags, cover, ...):
                         recorded in the same library transaction, so a Kobo that
                         holds the book takes the change over without unloading it.

    The caller still owns the ``calibre_db.session.commit()``. ``kobo_sync_status``
    is imported lazily to keep this module's import graph unchanged.
    """
    # Strictly increasing per book. The wall clock has microsecond RESOLUTION
    # but no uniqueness guarantee — successive datetime.now() calls can return
    # the same value — and this column is now a cache key: two writes sharing a
    # timestamp would share a URL, so the first image would stay in a browser's
    # cache for a year while the file underneath had changed. Nudging past a
    # same-instant collision costs a microsecond and removes the class.
    #
    # Bounded to a one-second window on purpose: a stored timestamp far in the
    # future is bad data, and chaining +1us off it would keep the book in the
    # future forever (and it also feeds Kobo's `last_modified > sync_token`
    # selection). Beyond that window the clock wins.
    now = datetime.now(timezone.utc)
    previous = book.last_modified
    if previous is not None:
        if previous.tzinfo is None:
            previous = previous.replace(tzinfo=timezone.utc)
        if now <= previous < now + timedelta(seconds=1):
            now = previous + timedelta(microseconds=1)
    book.last_modified = now
    if metadata_only and previous is not None and getattr(calibre_db, "book_metadata_edits_available", False):
        db.record_book_metadata_edit(calibre_db.session, book, previous)
    if set_dirty:
        calibre_db.set_metadata_dirty(book.id)
    if unsync:
        from . import kobo_sync_status
        kobo_sync_status.remove_synced_book(book.id, all=True)


KOBO_DELIVERABLE_FORMATS = frozenset({"KEPUB", "EPUB", "EPUB3"})


def mark_book_format_materialised(book, new_format, *, set_dirty=False):
    """Single source of truth for "a converted/derived format row was added".

    Advances ``last_modified`` (through :func:`mark_book_modified`) ONLY when
    the new format makes the book Kobo-deliverable for the first time, e.g. a
    PDF-only book gaining its first EPUB: the sync selects books by
    ``Books.last_modified > sync_token``, so without a bump that book would
    never be offered.

    A KEPUB derived from an existing EPUB (or vice versa) leaves the clock
    alone. The entitlement Nickel holds still describes the same source
    bytes, and advancing the clock re-sent it on the next sync; Nickel answers
    a ChangedEntitlement by marking the book not-downloaded. OBSERVED
    2026-09-11 on a Libra Colour: the on-demand KEPUB minted by the reader's
    own re-download bumped the clock, and the second de-download came 25 s
    after she had re-found her place.

    Returns ``True`` when the clock was advanced.
    """
    new_format = (new_format or "").upper()
    if new_format not in KOBO_DELIVERABLE_FORMATS:
        return False
    for row in getattr(book, "data", None) or ():
        existing = (getattr(row, "format", None) or "").upper()
        if existing in KOBO_DELIVERABLE_FORMATS and existing != new_format:
            return False
    mark_book_modified(book, set_dirty=set_dirty)
    return True


def log_metadata_change(book, changed=None):
    """Queue a CWA metadata/cover *file-level* enforcement for ``book`` (#707).

    Writes a ``{YYYYmmddHHMMSS}-{book_id}.json`` entry the enforcer consumes; it
    then re-embeds ``cover.jpg`` and metadata into the actual book file(s) with
    ebook-polish. The enforcer keys the book off the filename, so the payload
    only needs to be valid JSON describing what changed.

    This is the single source of truth for triggering enforcement. It matters
    because ``mark_book_modified`` alone only stamps ``last_modified`` and the
    calibre ``metadata_dirtied`` bit — neither embeds anything into the file. So
    a cover changed via the cover picker updated the stored ``cover.jpg`` but the
    book file kept its old embedded cover: OPDS/Kobo downloads and the picker's
    "Currently embedded" preview stayed stale (fork #707). Cover- and
    metadata-edit paths must both call this so the two never diverge again.

    Best-effort: a logging failure must never fail the user's edit/cover change.
    """
    import json
    payload = dict(changed or {})
    payload.setdefault('title', getattr(book, 'title', '') or '')
    try:
        payload.setdefault('authors', ' & '.join(a.name for a in book.authors))
    except Exception:
        payload.setdefault('authors', '')
    payload['_cwa_meta'] = {
        'modify_date': True,
        'change_count': len([k for k in payload if not k.startswith('_')]),
        'has_content': any(v not in ('', None) for k, v in payload.items()
                           if not k.startswith('_')),
        'timestamp': datetime.now().isoformat(),
    }
    try:
        os.makedirs(constants.CWA_METADATA_CHANGE_LOGS_DIR, exist_ok=True)
        now = datetime.now()
        log_path = os.path.join(
            constants.CWA_METADATA_CHANGE_LOGS_DIR,
            f'{now.strftime("%Y%m%d%H%M%S")}-{book.id}.json')
        with open(log_path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=4, ensure_ascii=False)
        log.debug("Queued metadata/cover enforcement for book %s: %s",
                  book.id, [k for k in payload if not k.startswith('_')])
        return log_path
    except Exception as e:
        log.error_or_exception(
            f"Failed to write metadata change log for book {getattr(book, 'id', '?')}: {e}")
        return None


def _directory_contains_only_nfs_placeholders(path):
    try:
        entries = os.listdir(path)
    except OSError:
        return False
    return bool(entries) and all(entry.startswith(".nfs") for entry in entries)

try:
    from wand.image import Image
    from wand.exceptions import MissingDelegateError, BlobError
    use_IM = True
except (ImportError, RuntimeError) as e:
    log.debug('Cannot import Image, generating covers from non jpg files will not work: %s', e)
    use_IM = False
    MissingDelegateError = ()  # Without Wand, no exception is a missing image delegate.


def _resolve_email_body_text(custom_value, default_text):
    """Return the admin-set body when non-blank, otherwise the default.

    Fork #428 (@iroQuai). Whitespace-only is treated as unset so an admin
    can't accidentally reduce the message to an empty body. Pure function,
    no Flask/config access, so it can be unit-tested in isolation.
    """
    custom = (custom_value or "").strip()
    return custom if custom else default_text


def get_email_body_text():
    """Message body for the book-bearing mails the server sends.

    Returns the admin-configured ``mail_body_text`` when set (Edit Email
    Server Settings), otherwise the shipped translated default. Fork #428
    (@iroQuai). Used by the send-to-eReader and test-mail paths.
    """
    return _resolve_email_body_text(
        config.mail_body_text,
        _('This Email has been sent via Calibre-Web NextGen.'))


# ---------------------------------------------------------------------------
# Fork #225 (@froggybottomboys): admin email broadcast to users.
# ---------------------------------------------------------------------------

def html_to_text(html_body):
    """Derive a plain-text fallback from an admin-authored HTML body.

    Dependency-free (Hard Rule 6): turn block/line breaks into newlines,
    drop every remaining tag, unescape entities, and collapse runaway blank
    lines. This is the ``text/plain`` alternative shown by mail clients that
    don't render HTML — it doesn't need to be perfect, only readable.
    """
    import html as _html
    if not html_body:
        return ""
    text = html_body
    # <br> and end-of-block tags become newlines so paragraphs survive.
    text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
    text = re.sub(r"(?i)</\s*(p|div|li|tr|h[1-6]|ul|ol|table|blockquote)\s*>", "\n", text)
    # Strip every remaining tag, then unescape HTML entities.
    text = re.sub(r"(?s)<[^>]+>", "", text)
    text = _html.unescape(text)
    # Collapse 3+ newlines to a blank-line separator; trim trailing space.
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return strip_whitespaces(text)


def build_broadcast_html(body_html):
    """Wrap the admin's HTML body in a minimal, email-safe skeleton.

    The body is admin-authored and trusted (same model as the #323 custom-CSS
    injection); it is delivered to recipients' mail clients, never rendered
    inside CWNG, so there is no XSS surface against this app. The wrapper just
    gives clients a well-formed document with sane default styling.
    """
    body_html = body_html or ""
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"></head>"
        "<body style=\"margin:0;padding:16px;font-family:-apple-system,Segoe UI,Roboto,"
        "Helvetica,Arial,sans-serif;font-size:15px;line-height:1.5;color:#222;\">"
        "{}</body></html>".format(body_html)
    )


def valid_broadcast_addresses(raw_email):
    """Return the list of individual, validated addresses in ``raw_email``.

    A stored ``user.email`` can legitimately be a comma-separated list (the
    input validator :func:`valid_email` accepts and joins several), so one user
    may map to several real recipients. Return each as its own clean address
    (empty list if none parse). Unlike :func:`valid_email`, this never raises,
    so one bad value can't abort a broadcast. Used both to decide who is
    *selectable* and to expand the actual *send* list, so the recipient picker
    and the sender stay consistent (a whitespace-only or malformed stored email
    is neither offered nor silently dropped).
    """
    if not raw_email:
        return []
    try:
        cleaned = valid_email(raw_email)
    except Exception:
        return []
    return [a for a in (strip_whitespaces(p) for p in cleaned.split(',')) if a]


def send_broadcast_email(subject, body_html, recipients, sender_name):
    """Queue an HTML broadcast email to each recipient via the worker thread.

    ``recipients`` is an iterable of email strings already resolved from user
    ids server-side (never trusted from the request). Each valid recipient
    gets its own :class:`TaskEmail` (multipart/alternative: the wrapped HTML
    body + a derived text fallback), enqueued on :class:`WorkerThread` so the
    request returns immediately. Returns ``(queued, skipped)``.
    """
    settings = config.get_mail_settings()
    text_fallback = html_to_text(body_html) or strip_whitespaces(body_html or "")
    wrapped_html = build_broadcast_html(body_html)
    queued = 0
    skipped = 0
    seen = set()
    for raw in recipients:
        addresses = valid_broadcast_addresses(raw)
        if not addresses:
            skipped += 1  # this value yielded no usable address
            continue
        # A single stored field may hold a comma-separated list; enqueue one
        # mail per individual address so the queued count and per-address
        # de-duplication stay honest.
        for email in addresses:
            if email.lower() in seen:
                skipped += 1
                continue
            seen.add(email.lower())
            WorkerThread.add(sender_name, TaskEmail(
                subject=subject,
                filepath=None,
                attachment=None,
                settings=settings,
                recipient=email,
                task_message=N_("Announcement Email to %(email)s", email=escape(email)),
                text=text_fallback,
                html=wrapped_html,
            ))
            queued += 1
    return queued, skipped


def get_convert_options(book):
    """Return the allowed source and target conversion formats for a book.

    The configured Calibre installation's active plugin registry determines
    the formats that its converter can read and write. This keeps the SPA,
    legacy edit page and conversion API aligned, including explicitly enabled
    user-installed format plugins. If the bounded capability probe is
    unavailable, Calibre formats fail closed; independently configured
    kepubify remains available for EPUB books.
    """
    converter_path = getattr(config, "config_converterpath", "")
    kepubify_path = getattr(config, "config_kepubifypath", "")
    valid_source_formats = list()
    allowed_conversion_formats = list()
    kepub_possible = None
    if converter_path:
        input_formats, output_formats = get_conversion_capabilities(
            converter_path,
            getattr(config, "config_binariesdir", "") or "",
        )
        # OEB writes a directory tree, while conversion tasks store one file.
        # It is a real Calibre output plugin but not a supported library format.
        output_formats = output_formats.difference({"oeb"})
        for file in book.data:
            file_format = (file.format or "").lower().lstrip(".")
            if file_format in input_formats and file_format not in {"zip", "rar"}:
                valid_source_formats.append(file_format)
    if kepubify_path and 'epub' in [file.format.lower() for file in book.data]:
        kepub_possible = True
        if 'epub' not in valid_source_formats:
            valid_source_formats.append('epub')

    if converter_path:
        # Keep the familiar built-in order, then append custom plugin outputs
        # deterministically. The historical constants remain an ordering hint,
        # not an assertion that every Calibre build supports those formats.
        allowed_conversion_formats = [
            file_format
            for file_format in dict.fromkeys(EXTENSIONS_CONVERT_TO)
            if file_format in output_formats
        ]
        allowed_conversion_formats.extend(sorted(output_formats.difference(allowed_conversion_formats)))
        for file in book.data:
            file_format = (file.format or "").lower().lstrip(".")
            if file_format in allowed_conversion_formats:
                allowed_conversion_formats.remove(file_format)
    if kepub_possible and 'kepub' not in allowed_conversion_formats:
        allowed_conversion_formats.append('kepub')
    return valid_source_formats, allowed_conversion_formats


def _unfinished_conversion(book_id, old_book_format, new_book_format):
    for item in WorkerThread.get_instance().tasks:
        task = item.task
        if (isinstance(task, TaskConvert) and task.book_id == book_id
                and not task.ereader_mail
                and task.settings.get('old_book_format') == old_book_format
                and task.settings.get('new_book_format') == new_book_format
                and not task.done_event.is_set() and not task.dead):
            return task
    return None


# Convert existing book entry to new format
def convert_book_format(book_id, calibre_path, old_book_format, new_book_format, user_id,
                        ereader_mail=None, subject=None, blocking=False, timeout=120,
                        cover_user_id=None, queued_tasks=None):
    book = calibre_db.get_book(book_id)
    data = calibre_db.get_book_format(book.id, old_book_format)
    if not data:
        error_message = _("%(format)s format not found for book id: %(book)d", format=old_book_format, book=book_id)
        log.error("convert_book_format: %s", error_message)
        return error_message
    file_path = os.path.join(calibre_path, book.path, data.name)
    if config.config_use_google_drive:
        if not gd.getFileFromEbooksFolder(book.path, data.name + "." + old_book_format.lower()):
            error_message = _("%(format)s not found on Google Drive: %(fn)s",
                              format=old_book_format, fn=data.name + "." + old_book_format.lower())
            return error_message
    else:
        if not os.path.exists(file_path + "." + old_book_format.lower()):
            error_message = _("%(format)s not found: %(fn)s",
                              format=old_book_format, fn=data.name + "." + old_book_format.lower())
            return error_message
    # read settings and append converter task to queue
    if ereader_mail:
        settings = config.get_mail_settings()
        if not subject or not subject.strip():
            subject = _('Send to eReader')
        settings['subject'] = subject
        settings['body'] = get_email_body_text()
        settings['attachment_name'] = get_send_filename(book, new_book_format)
    else:
        settings = dict()
    link = '<a href="{}">{}</a>'.format(url_for('web.show_book', book_id=book.id), escape(book.title))  # prevent xss
    txt = "{} -> {}: {}".format(
           old_book_format.upper(),
           new_book_format.upper(),
           link)
    settings['old_book_format'] = old_book_format
    settings['new_book_format'] = new_book_format
    task = None
    if blocking and not ereader_mail:
        # Another request may already be waiting for this file; a second job
        # would only write the same file again after the first one.
        task = _unfinished_conversion(book.id, old_book_format, new_book_format)
    if task is None:
        task = TaskConvert(
            file_path, book.id, txt, settings, ereader_mail,
            user=user_id, cover_user_id=cover_user_id,
        )
        WorkerThread.add(user_id, task)
    if queued_tasks is not None:
        # The caller watches this task in the task list (#1110).
        queued_tasks.append(task)
    if blocking:
        # Only the context-free Event wait crosses onto the bounded native
        # thread pool. url_for(), translations, DB access, and task creation
        # above must remain on the request greenlet: Flask contextvars do not
        # propagate through gevent.threadpool.ThreadPool.
        from .services.parallel import run_blocking
        finished = run_blocking(lambda: task.done_event.wait(timeout=timeout))
        if not finished:
            return _("Conversion timed out for book id: %(book)d", book=book_id)
        if task.stat != STAT_FINISH_SUCCESS:
            return task.error or _("Conversion failed for book id: %(book)d", book=book_id)
    return None


def make_kepub_on_demand(book_id, timeout):
    """Make the library KEPUB from the EPUB now. False when there is none by ``timeout``."""
    if not (config.config_kepubifypath and config.config_kobo_prefer_kepub):
        return False
    # The worker is single-threaded, so an on-demand conversion cannot start
    # until the composite startup backfill has finished. Waiting would only
    # time out and enqueue a duplicate conversion behind it.
    from .tasks.kepub_backfill import is_kepub_backfill_pending
    if is_kepub_backfill_pending():
        log.info("KEPUB backfill is in flight for book %d; using EPUB for now", book_id)
        return False
    log.info("KEPUB not found for book %d; converting on demand", book_id)
    err = convert_book_format(book_id, config.get_book_path(), 'EPUB', 'KEPUB', None,
                              blocking=True, timeout=timeout)
    if err:
        log.error("On-demand KEPUB conversion failed for book %d: %s", book_id, err)
        return False
    return True


# Texts are not lazy translated as they are supposed to get send out as is
def send_test_mail(ereader_mail, user_name):
    for email in ereader_mail.split(','):
        email = strip_whitespaces(email)
        WorkerThread.add(user_name, TaskEmail(_('Calibre-Web NextGen Test Email'), None, None,
                         config.get_mail_settings(), email, N_("Test Email"),
                                              get_email_body_text()))
    return


# Send registration email or password reset email, depending on parameter resend (False means welcome email)
def send_registration_mail(e_mail, user_name, default_password, resend=False):
    txt = "Hi %s!\r\n" % user_name
    if not resend:
        txt += "Your account at Calibre-Web NextGen has been created.\r\n"
    txt += "Please log in using the following information:\r\n"
    txt += "Username: %s\r\n" % user_name
    txt += "Password: %s\r\n" % default_password
    txt += "Don't forget to change your password after your first login.\r\n"
    txt += "Regards,\r\n\r\n"
    txt += "Calibre-Web NextGen"
    WorkerThread.add(None, TaskEmail(
        subject=_('Get Started with Calibre-Web NextGen'),
        filepath=None,
        attachment=None,
        settings=config.get_mail_settings(),
        recipient=e_mail,
        task_message=N_("Registration Email for user: %(name)s", name=escape(user_name)),
        text=txt
    ))
    return


def check_send_to_ereader_with_converter(formats):
    book_formats = list()
    if 'MOBI' in formats and 'EPUB' not in formats:
        book_formats.append({'format': 'Epub',
                             'convert': 1,
                             'text': _('Convert %(orig)s to %(format)s and send to eReader',
                                       orig='Mobi',
                                       format='Epub')})
    if 'AZW3' in formats and 'EPUB' not in formats:
        book_formats.append({'format': 'Epub',
                             'convert': 2,
                             'text': _('Convert %(orig)s to %(format)s and send to eReader',
                                       orig='Azw3',
                                       format='Epub')})
    return book_formats


def check_send_to_ereader(entry):
    """
        returns all available book formats for sending to eReader
    """
    formats = list()
    book_formats = list()
    if len(entry.data):
        for ele in iter(entry.data):
            if ele.uncompressed_size < config.mail_size:
                formats.append(ele.format)
        if 'EPUB' in formats:
            book_formats.append({'format': 'Epub',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Epub')})
        if 'PDF' in formats:
            book_formats.append({'format': 'Pdf',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Pdf')})
        if 'AZW' in formats:
            book_formats.append({'format': 'Azw',
                                 'convert': 0,
                                 'text': _('Send %(format)s to eReader', format='Azw')})
        if config.config_converterpath:
            book_formats.extend(check_send_to_ereader_with_converter(formats))
        return book_formats
    else:
        log.error('Cannot find book entry %d', entry.id)
        return None


# The formats read_book() renders in the browser, most preferred first. Both read
# entry points open the first of these a book has: the detail page's "Read now"
# (entry.reader_list[0]) and caliBlur's grid read action (the reader_formats filter).
READER_FORMATS = ('epub', 'kepub', 'pdf', 'txt', 'cbz', 'cbr', 'cbt', 'djvu', 'djv')


# Check if a reader is existing for any of the book formats, if not, return empty list, otherwise return
# list with supported formats
def check_read_formats(entry):
    available = {ele.format.lower() for ele in entry.data}
    return [book_format for book_format in READER_FORMATS if book_format in available]


# Files are processed in the following order/priority:
# 1: If epub file is existing, it's directly send to eReader email,
# 2: If mobi file is existing, it's converted and send to eReader email,
# 3: If Pdf file is existing, it's directly send to eReader email
def get_sendable_book(book_id, user=None):
    """Return the book ``send_mail`` sends for ``user``, else ``None``.

    Sending follows the account's own library view, including its own hidden
    and archived books. A book reached only through a public shelf can be read
    and downloaded without membership, but it is not sent, so the book pages
    must not offer to send it.
    """
    return calibre_db.get_filtered_book(
        book_id, allow_show_archived=True, allow_show_hidden=True, user=user,
    )


def get_send_filename(book, book_format):
    """Snapshot the outgoing name independently of the stored source file."""
    template = getattr(config, "mail_filename_template", "") or ""
    try:
        if not template.strip():
            return None
        basename = render_opds_filename(
            template, book, calibre_db.session,
            unicode_filename=bool(config.config_unicode_filename),
            ordered_authors=calibre_db.order_authors([book]), sort_names=False,
            # An emailed attachment name never lands on our disk, so a colon
            # in the title can arrive intact (#2650).
            keep_colon=True,
        )
        return basename + "." + book_format.lower()
    except (ValueError, TypeError, AttributeError, SQLAlchemyError, OverflowError, RecursionError):
        # A stale or externally edited setting must not prevent book delivery.
        log.warning("Invalid eReader attachment filename template; retaining library name")
        return None


def send_mail(book_id, book_format, convert, ereader_mail, calibrepath, user_id,
              subject=None, user=None):
    """Send email with attachments"""
    # A direct send action is an access path, so it must use the same policy
    # funnel as web/OPDS listings. Conversion helpers remain deliberately
    # global because bulk-edit and rename workflows also call them.
    filter_user = user if user is not None else (
        current_user if has_request_context() else None
    )
    book = get_sendable_book(book_id, filter_user)
    if not book:
        return _("Book not found")

    cover_user_id = None
    try:
        if filter_user is not None and not getattr(filter_user, "is_anonymous", False):
            cover_user_id = int(filter_user.id)
    except (AttributeError, TypeError, ValueError):
        pass

    if convert == 1:
        # returns None if success, otherwise errormessage
        return convert_book_format(
            book_id, calibrepath, 'mobi', book_format.lower(), user_id,
            ereader_mail, subject, cover_user_id=cover_user_id,
        )
    if convert == 2:
        # returns None if success, otherwise errormessage
        return convert_book_format(
            book_id, calibrepath, 'azw3', book_format.lower(), user_id,
            ereader_mail, subject, cover_user_id=cover_user_id,
        )

    if not subject or not subject.strip():
        subject = _("Send to eReader")

    for entry in iter(book.data):
        if entry.format.upper() == book_format.upper():
            converted_file_name = entry.name + '.' + book_format.lower()
            link = '<a href="/book/{}">{}</a>'.format(book_id, escape(book.title))
            email_text = N_("%(book)s send to eReader", book=link)
            for email in ereader_mail.split(','):
                email = strip_whitespaces(email)
                WorkerThread.add(user_id, TaskEmail(subject, book.path, converted_file_name,
                                                    config.get_mail_settings(), email,
                                                    email_text, get_email_body_text(), book.id,
                                                    cover_user_id=cover_user_id,
                                                    attachment_name=get_send_filename(book, book_format)))
            return None
    return _("The requested file could not be read. Maybe wrong permissions?")


def get_valid_filename(value, replace_whitespace=True, chars=128):
    """
    Return a sanitized filename (max length chars) mirroring shared sanitizer.
    Uses cps.utils.filename_sanitizer if available; falls back to legacy logic if import fails.
    """
    get_valid_filename_shared = None
    try:
        from cps.utils.filename_sanitizer import get_valid_filename_shared  # type: ignore
    except ModuleNotFoundError:
        # Attempt path adjustment (similar to scripts/cover_enforcer)
        try:  # pragma: no cover
            import os as _os
            import sys as _sys
            project_root = _os.path.abspath(_os.path.join(_os.path.dirname(__file__), '..'))
            if project_root not in _sys.path:
                _sys.path.insert(0, project_root)
            from cps.utils.filename_sanitizer import get_valid_filename_shared  # type: ignore
        except Exception as ex:  # pragma: no cover
            log.debug('Shared filename sanitizer import failed (%s); using legacy implementation', ex)
            get_valid_filename_shared = None  # type: ignore
    except Exception as ex:  # pragma: no cover
        log.debug('Unexpected sanitizer import error (%s); using legacy implementation', ex)
        get_valid_filename_shared = None  # type: ignore

    if callable(get_valid_filename_shared):  # type: ignore
        try:
            return get_valid_filename_shared(
                value,
                replace_whitespace=replace_whitespace,
                chars=chars,
                unicode_filename=bool(config.config_unicode_filename)
            )
        except Exception as ex:  # pragma: no cover
            log.debug('Shared sanitizer execution failed (%s); falling back to legacy logic', ex)

    # Legacy local implementation (must mirror shared logic)
    if not isinstance(value, str):
        value = str(value) if value is not None else ""
    if value[-1:] == '.':
        value = value[:-1]+'_'
    value = value.replace("/", "_").replace(":", "_").strip('\0')
    if config.config_unicode_filename:
        try:
            value = (unidecode.unidecode(value))
        except Exception:  # pragma: no cover
            pass
    if replace_whitespace:
        value = re.sub(r'[*+:\\"/<>?]+', '_', value, flags=re.U)
        value = re.sub(r'[|]+', ',', value, flags=re.U)
    value = strip_whitespaces(value.encode('utf-8')[:chars].decode('utf-8', errors='ignore'))
    if value[-1:] == '.':
        value = value[:-1] + '_'
    if not value:
        raise ValueError("Filename cannot be empty")
    return value


def split_authors(values):
    authors_list = []
    for value in values:
        authors = re.split('[&;]', value)
        for author in authors:
            commas = author.count(',')
            if commas == 1:
                author_split = author.split(',')
                authors_list.append(strip_whitespaces(author_split[1]) + ' ' + strip_whitespaces(author_split[0]))
            elif commas > 1:
                authors_list.extend([strip_whitespaces(x) for x in author.split(',')])
            else:
                authors_list.append(strip_whitespaces(author))
    return authors_list


def get_sorted_author(value):
    if getattr(config, 'config_author_sort_as_written', False) is True:
        return value
    return invert_author_name(value)


def invert_author_name(value):
    value2 = None
    try:
        if ',' not in value:
            regexes = [r"^(JR|SR)\.?$", r"^I{1,3}\.?$", r"^IV\.?$"]
            combined = "(" + ")|(".join(regexes) + ")"
            value = value.split(" ")
            if re.match(combined, value[-1].upper()):
                if len(value) > 1:
                    value2 = value[-2] + ", " + " ".join(value[:-2]) + " " + value[-1]
                else:
                    value2 = value[0]
            elif len(value) == 1:
                value2 = value[0]
            else:
                value2 = value[-1] + ", " + " ".join(value[:-1])
        else:
            value2 = value
    except Exception as ex:
        log.error("Sorting author %s failed: %s", value, ex)
        if isinstance(list, value2):
            value2 = value[0]
        else:
            value2 = value
    return value2


# SQLite builds vary in their host-parameter ceiling. Keep IN clauses below the
# conservative historical limit while leaving ordinary list pages as one query.
SQLITE_IN_CHUNK_SIZE = 900


def hot_books_page(visibility_filter, order, offset, limit, ids_only=False):
    """One page of the downloaded books the viewer can see, and their count.

    Returns ``(entries, total)``: read-status rows (``generate_linked_query``)
    in ``order``, and how many books the viewer can page through.  Filtering
    before paging keeps pages full and the count true.

    Download records are each account's own history, and the Kobo upgrade
    audit reads them as proof that an account took delivery of a book, so a
    book the viewer cannot see keeps every account's records.  Only the
    records of a book the library deleted go: an id below the library's
    highest one that no book answers to.  A higher id is not a deletion; the
    library may be an older copy.
    """
    ranked = [row[0] for row in ub.session.query(ub.Downloads.book_id)
              .group_by(ub.Downloads.book_id).order_by(*order)]
    highest = calibre_db.session.query(func.max(db.Books.id)).scalar() or 0
    visible = []
    for start in range(0, len(ranked), SQLITE_IN_CHUNK_SIZE):
        chunk = ranked[start:start + SQLITE_IN_CHUNK_SIZE]
        present, shown = _present_and_visible_book_ids(chunk, visibility_filter)
        visible.extend(book_id for book_id in chunk if book_id in shown)
        for book_id in chunk:
            if book_id not in present and book_id < highest:
                ub.delete_download(book_id)
    page_ids = visible[offset:offset + limit]
    if ids_only:
        return page_ids, len(visible)
    entries = []
    if page_ids:
        rows = (calibre_db.generate_linked_query(config.config_read_column, db.Books)
                .filter(visibility_filter).filter(db.Books.id.in_(page_ids)).all())
        by_id = {row.Books.id: row for row in rows}
        entries = [by_id[book_id] for book_id in page_ids if book_id in by_id]
    return entries, len(visible)


def _present_and_visible_book_ids(book_ids, visibility_filter):
    present = {row[0] for row in calibre_db.session.query(db.Books.id)
               .filter(db.Books.id.in_(book_ids))}
    visible = {row[0] for row in calibre_db.session.query(db.Books.id)
               .filter(visibility_filter).filter(db.Books.id.in_(book_ids))}
    return present, visible


def book_in_progress_ids(book_read_statuses, read_column_configured, user):
    """Return the sync-driven "currently reading" ids from a batch of books.

    The single source of truth for the tri-state in-progress marker shown on the
    classic detail page and in the SPA (fork #509/#634/#1702). Mirrors
    ``web.show_book``'s
    ``read_status_raw == STATUS_IN_PROGRESS`` derivation so the classic detail
    page, SPA detail and SPA list never disagree — the exact class of read-state
    drift that fork #579/#637 fixed for the "read" badge.

    ``book_read_statuses`` is an iterable of ``(book_id, read_status_value)``.
    ``read_status_value`` is the third column returned by
    ``calibre_db.get_book_read_archived`` — the built-in ``ub.ReadBook.read_status``
    (0/1/2/None) when no custom read column is configured, or the custom column's
    boolean-ish value when one is. In-progress is a tri-state KOReader/Kobo sync
    writes only to ``ub.ReadBook``, so with a custom read column configured the
    flag must be read from ``ub.ReadBook`` regardless of which column is linked.

    The custom-column query is deliberately batch-shaped: one query resolves an
    ordinary SPA list page, while oversized caller-controlled pages are split
    into bounded IN clauses. The single-book helper below delegates to the same
    derivation. A truthy custom value is finished and is filtered out even if an
    old IN_PROGRESS ``ReadBook`` row remains underneath it.
    """
    statuses = {int(book_id): value for book_id, value in book_read_statuses}
    if not statuses:
        return set()
    try:
        authenticated = (user is not None and user.is_authenticated
                         and not getattr(user, "is_anonymous", False))
    except (AttributeError, RuntimeError):
        # Bare Flask unit contexts and startup/reconnect windows may leave the
        # LocalProxy unresolved. They have no authenticated per-user state.
        authenticated = False
    if not authenticated:
        return set()
    if read_column_configured:
        # A finished custom-column value is unambiguous — never in-progress,
        # including when a stale sync row still says otherwise.
        eligible_ids = sorted(
            book_id for book_id, value in statuses.items() if not value)
        if not eligible_ids:
            return set()
        in_progress_ids = set()
        for start in range(0, len(eligible_ids), SQLITE_IN_CHUNK_SIZE):
            chunk = eligible_ids[start:start + SQLITE_IN_CHUNK_SIZE]
            rows = ub.session.query(ub.ReadBook.book_id).filter(
                ub.ReadBook.user_id == int(user.id),
                ub.ReadBook.book_id.in_(chunk),
                ub.ReadBook.read_status == ub.ReadBook.STATUS_IN_PROGRESS).all()
            in_progress_ids.update(int(row[0]) for row in rows)
        return in_progress_ids
    return {
        book_id for book_id, value in statuses.items()
        if value == ub.ReadBook.STATUS_IN_PROGRESS
    }


def canonical_read_status(status):
    """Return the stable API/UI name for a stored status value."""
    return {
        ub.ReadBook.STATUS_UNREAD: "unread",
        ub.ReadBook.STATUS_FINISHED: "finished",
        ub.ReadBook.STATUS_IN_PROGRESS: "in_progress",
        ub.ReadBook.STATUS_DID_NOT_FINISH: "did_not_finish",
        ub.ReadBook.STATUS_ON_HOLD: "on_hold",
    }.get(status, "unread")


def read_status_code(status_name):
    """Parse a canonical reading-state string, or return None."""
    return {
        "unread": ub.ReadBook.STATUS_UNREAD,
        "finished": ub.ReadBook.STATUS_FINISHED,
        "in_progress": ub.ReadBook.STATUS_IN_PROGRESS,
        "did_not_finish": ub.ReadBook.STATUS_DID_NOT_FINISH,
        "on_hold": ub.ReadBook.STATUS_ON_HOLD,
    }.get(status_name)


def book_ids_with_read_status(user_id, *statuses):
    """Book ids whose exact reading state belongs to one app user."""
    if user_id is None or not statuses:
        return []
    return [int(book_id) for (book_id,) in ub.session.query(
        ub.ReadBook.book_id).filter(
            ub.ReadBook.user_id == int(user_id),
            ub.ReadBook.read_status.in_(statuses),
        ).all()]


def read_statuses_for_books(book_read_statuses, read_column_configured, user, *, session=None):
    """Resolve a batch of legacy read carriers to the exact per-user status.

    In custom-column mode DNF/on-hold rows are personal overlays on the
    library-wide boolean. They take precedence for their owner without changing
    what another user sees. Existing finished-column precedence over a stale
    in-progress row is retained.
    """
    carriers = {int(book_id): value for book_id, value in book_read_statuses}
    if not carriers:
        return {}

    personal_statuses = {}
    try:
        authenticated = (user is not None and user.is_authenticated
                         and not getattr(user, "is_anonymous", False))
    except (AttributeError, RuntimeError):
        authenticated = False
    if read_column_configured and authenticated:
        session = ub.session if session is None else session
        ids = sorted(carriers)
        for start in range(0, len(ids), SQLITE_IN_CHUNK_SIZE):
            chunk = ids[start:start + SQLITE_IN_CHUNK_SIZE]
            rows = session.query(ub.ReadBook.book_id, ub.ReadBook.read_status).filter(
                ub.ReadBook.user_id == int(user.id),
                ub.ReadBook.book_id.in_(chunk),
                ub.ReadBook.read_status.in_((
                    ub.ReadBook.STATUS_IN_PROGRESS,
                    ub.ReadBook.STATUS_DID_NOT_FINISH,
                    ub.ReadBook.STATUS_ON_HOLD,
                )),
            ).all()
            personal_statuses.update(
                (int(book_id), status) for book_id, status in rows)

    resolved = {}
    for book_id, carrier in carriers.items():
        exact = personal_statuses.get(book_id)
        if exact in (ub.ReadBook.STATUS_DID_NOT_FINISH,
                     ub.ReadBook.STATUS_ON_HOLD):
            status = exact
        elif read_column_configured:
            if carrier:
                status = ub.ReadBook.STATUS_FINISHED
            elif exact == ub.ReadBook.STATUS_IN_PROGRESS:
                status = ub.ReadBook.STATUS_IN_PROGRESS
            else:
                status = ub.ReadBook.STATUS_UNREAD
        else:
            status = carrier if carrier is not None else ub.ReadBook.STATUS_UNREAD
        resolved[book_id] = canonical_read_status(status)
    return resolved


def book_is_in_progress(book_id, read_status_value, read_column_configured, user):
    """Return True for one book using the shared batch read-state derivation."""
    return int(book_id) in book_in_progress_ids(
        ((book_id, read_status_value),), read_column_configured, user)


def set_explicit_book_read_status(book_id, status_name, sync_hardcover=True):
    """Set one of the five explicit user reading states without bool coercion.

    DNF and on-hold are personal states even when a library-wide Calibre bool
    read column is configured. They never write that shared marker and never
    reset or rewrite any position/history rows. The existing Read/Unread action
    remains the owner of the legacy reset and custom-column semantics.
    """
    statuses = {
        "unread": ub.ReadBook.STATUS_UNREAD,
        "finished": ub.ReadBook.STATUS_FINISHED,
        "in_progress": ub.ReadBook.STATUS_IN_PROGRESS,
        "did_not_finish": ub.ReadBook.STATUS_DID_NOT_FINISH,
        "on_hold": ub.ReadBook.STATUS_ON_HOLD,
    }
    if status_name not in statuses:
        return _("Invalid reading status")

    status = statuses[status_name]
    if status == ub.ReadBook.STATUS_UNREAD:
        return edit_book_read_status(book_id, False, sync_hardcover=sync_hardcover)
    if status == ub.ReadBook.STATUS_FINISHED:
        return edit_book_read_status(book_id, True, sync_hardcover=sync_hardcover)

    uid = int(current_user.id)
    if (status == ub.ReadBook.STATUS_IN_PROGRESS and config.config_read_column
            and not set_custom_read_column_value(
                book_id, False, source="explicit reading status")):
        return _("Read status could not be set")

    row = ub.session.query(ub.ReadBook).filter(
        ub.ReadBook.user_id == uid,
        ub.ReadBook.book_id == book_id,
    ).first()
    if row is None:
        row = ub.ReadBook(user_id=uid, book_id=book_id,
                          read_status=ub.ReadBook.STATUS_UNREAD,
                          times_started_reading=0)
        ub.session.add(row)

    now = datetime.now(timezone.utc)
    previous = row.read_status
    row.read_status_choice_at = now
    if previous != status:
        if status == ub.ReadBook.STATUS_IN_PROGRESS:
            row.times_started_reading = (row.times_started_reading or 0) + 1
            row.last_time_started_reading = now
        row.read_status = status
        row.last_modified = now

    # The reading-state graph carries status changes to Kobo without touching
    # any existing position. New rows get empty bookmark/statistics carriers.
    state = row.kobo_reading_state
    if state is None:
        state = ub.KoboReadingState(user_id=uid, book_id=book_id)
        row.kobo_reading_state = state
    if state.current_bookmark is None:
        state.current_bookmark = ub.KoboBookmark()
    if state.statistics is None:
        state.statistics = ub.KoboStatistics()

    if not ub.session_commit("Reading status updated for book {}".format(book_id)):
        return _("Read status could not be set")
    return ""


def reset_reading_position(session, user_id, book_id, *, keep_read_status=False):
    """Clear a user's stored reading position for one book so marking it
    'unread' is a genuine reset (#683).

    Four independent stores surface as the "% read" the user sees:
      * ``ub.KoboReadingState.current_bookmark`` — the KOReader/Kobo synced
        progress percentage shown on the classic detail page and the new-UI book
        page (fork #587);
      * ``ub.Bookmark`` — the web-reader (epub.js) resume point, keyed per
        format; left in place it re-derives the percentage on the next reader
        scroll, so the ghost would return.
      * ``KOSyncProgress`` — KOReader's server-side resume point, stored under
        either the Calibre book ID or any registered file checksum.
      * ``ub.DeviceReadingPosition`` — each of the user's devices' own last
        reported place (#2831). ``GET /kosync/syncs/progress`` serves an
        identified device its own row when there is no shared row, so leaving
        these behind handed a "reset" book straight back to the KOReader that
        had reported it.

    ``keep_read_status=True`` is the position-only clear (#2831): the
    "Currently reading" marker is left as it is, so a finished book can be
    reset for a re-read and stay marked read. "Mark as unread" keeps the
    default and folds the marker back to unread.

    Kobo/KOReader propagation is automatic: zeroing the KoboBookmark bumps its
    ``last_modified`` (onupdate) and the before_flush listener in ``ub.py`` lifts
    that onto the parent KoboReadingState, so the reset is emitted as the newest
    reading state on the device's next sync. A device that still holds a position
    legitimately re-establishes it on its next push — the device owns its own
    position, and device sync never routes through this function.

    Returns the number of position records cleared (web bookmarks, the Kobo
    bookmark, device journal rows, KOSync rows and, unless
    ``keep_read_status``, the folded "Currently reading" marker) so callers and
    tests can tell it acted.
    """
    uid = int(user_id)
    cleared = session.query(ub.Bookmark).filter(
        ub.Bookmark.user_id == uid,
        ub.Bookmark.book_id == book_id).delete(synchronize_session=False)
    kobo_state = session.query(ub.KoboReadingState).filter(
        ub.KoboReadingState.user_id == uid,
        ub.KoboReadingState.book_id == book_id).first()
    if kobo_state is not None and kobo_state.current_bookmark is not None:
        bookmark = kobo_state.current_bookmark
        # #627: this used to null only the two percentages, which left the rest
        # of the position behind. ``created_at`` renders as "Started reading",
        # and ``location_*`` is serialised straight back to the device by
        # ``kobo.get_current_bookmark_response`` as ``Location`` — so a Kobo
        # could restore the exact position the user had just cleared. Clear the
        # whole payload so "unread" means unread on every surface.
        #
        # ``last_modified`` is deliberately NOT cleared: its ``onupdate`` bump
        # is the mechanism by which this reset reaches the device as the newest
        # reading state on the next sync (see the note above).
        if any(value is not None for value in (
                bookmark.progress_percent,
                bookmark.content_source_progress_percent,
                bookmark.created_at,
                bookmark.location_value,
                bookmark.location_type,
                bookmark.location_source)):
            bookmark.progress_percent = None
            bookmark.content_source_progress_percent = None
            bookmark.created_at = None
            bookmark.location_value = None
            bookmark.location_type = None
            bookmark.location_source = None
            cleared += 1
        # ``KoboStatistics`` (spent/remaining reading minutes) is deliberately
        # NOT cleared here, and clearing it would be worse than leaving it.
        # ``kobo.get_statistics_response`` omits a counter whose value is None,
        # and the PUT handler reads each counter with ``.get()`` and only writes
        # it when it is not None — so on this protocol an absent field means
        # "unchanged", not "cleared". Nulling the columns would emit a
        # statistics object the device reads as a no-op, keep its own 212
        # minutes, and push them straight back on its next PUT. It is also out
        # of scope: those are historical reading-time totals, not position.
    # #683 follow-up: the "Currently reading" tri-state lives ONLY in
    # ub.ReadBook.read_status (STATUS_IN_PROGRESS) — KOReader/Kobo sync and the
    # web-reader open write it there regardless of a configured custom read
    # column (fork #634/#509). Clearing the percentage above is not enough: the
    # "Currently reading" badge/shelf reads that tri-state, so leaving it at
    # IN_PROGRESS keeps the marker on after "mark unread". This bit the reporter
    # on a custom-read-column install, where the unread toggle flipped only the
    # custom column. Fold the marker back to UNREAD here so "unread" is a
    # genuine reset everywhere, and a device that still holds a position
    # re-establishes it on its next sync — the device owns its state.
    #
    # FINISHED is deliberately left alone (only IN_PROGRESS is filtered): this
    # function resets a *position*, and both callers set the read status
    # themselves around it — the default branch before, the custom-column branch
    # after via ``mirror_read_status_to_readbook`` (#1343). Filtering FINISHED
    # here too would make a position reset silently un-read a book for any
    # future caller that only wanted the percentage cleared.
    if not keep_read_status:
        read_row = session.query(ub.ReadBook).filter(
            ub.ReadBook.user_id == uid,
            ub.ReadBook.book_id == book_id,
            ub.ReadBook.read_status == ub.ReadBook.STATUS_IN_PROGRESS).first()
        if read_row is not None:
            read_row.read_status = ub.ReadBook.STATUS_UNREAD
            cleared += 1
    # #2831: every device's own observation for this book (KOReader and Kobo),
    # scoped to this user's devices only. The journal's delivery bookkeeping
    # (rehydrate latch) lives on these rows, so a cleared book is not
    # re-delivered from a stale observation either. The echo guard holds an
    # earlier inexact delivery's place for the same device and book; left
    # behind, a report matching that old place would still be read as an echo
    # rather than a real move. ``purge_user_book_data`` clears the same pair.
    user_devices = session.query(ub.Device.id).filter(ub.Device.user_id == uid)
    cleared += session.query(ub.DeviceReadingPosition).filter(
        ub.DeviceReadingPosition.book_id == book_id,
        ub.DeviceReadingPosition.device_id.in_(user_devices),
    ).delete(synchronize_session=False)
    session.query(ub.KoboPlaceEchoGuard).filter(
        ub.KoboPlaceEchoGuard.book_id == book_id,
        ub.KoboPlaceEchoGuard.device_id.in_(user_devices),
    ).delete(synchronize_session=False)
    # KOSync may have accumulated a canonical book-id row plus legacy rows for
    # any checksum ever registered to this book. Delete every equivalent key;
    # otherwise the next GET can resurrect a finished 100% position. This uses
    # only database state and remains safe outside a Flask request context.
    from .progress_syncing.models import KOSyncProgress
    kosync_keys = {str(book_id)}
    kosync_keys.update(_get_kosync_checksums_for_book(book_id))
    cleared += session.query(KOSyncProgress).filter(
        KOSyncProgress.user_id == uid,
        KOSyncProgress.document.in_(tuple(kosync_keys))).delete(
            synchronize_session=False)
    return cleared


def get_kosync_progress_display(session, user_id, book_id):
    """Return ``(progress_percent, last_synced, started_reading)`` for one
    user's book, or ``(None, None, None)`` when there is no synced position.

    The three values are one unit. They all describe a synced reading position,
    so they appear and disappear together: without a percentage the two
    timestamps describe nothing. Rendering them independently is how a book the
    user had just marked unread kept showing "Started reading", next to a "Last
    synced" that ``KoboBookmark.last_modified``'s ``onupdate`` had just moved
    forward to the moment of the reset (#627).

    Gating on the percentage here, rather than only clearing the columns in
    ``reset_reading_position``, is also what repairs rows an older build already
    half-reset — no migration needed.

    Resolving this in one place keeps the classic detail page and the SPA book
    API from drifting apart; both previously inlined this same query, so a fix
    to one silently missed the other. Timestamps come back as stored (naive
    UTC); callers do their own formatting.
    """
    # The whole resolution stays inside one defensive boundary, not just the
    # parent query: ``current_bookmark`` is a lazily-loaded relationship, so it
    # can issue a second SELECT and raise (locked DB, invalidated connection)
    # after the first one already succeeded. Both call sites previously wrapped
    # this in their own broad try/except and degraded to "no progress"; a book
    # page must not 500 because the reading position could not be read.
    try:
        kobo_state = (session.query(ub.KoboReadingState)
                      .filter(ub.KoboReadingState.user_id == int(user_id),
                              ub.KoboReadingState.book_id == book_id)
                      .first())
        if kobo_state is None or kobo_state.current_bookmark is None:
            return None, None, None
        bookmark = kobo_state.current_bookmark
        percent = bookmark.progress_percent
        if percent is None:
            return None, None, None
        shared = _kobo_shared_percent(session, user_id, book_id, bookmark)
        if shared is not None:
            percent = shared
        return percent, bookmark.last_modified, bookmark.created_at
    except Exception:  # pragma: no cover - defensive around DB/session errors
        log.debug("Could not load KOReader progress for book %s", book_id, exc_info=True)
        return None, None, None


def _kobo_shared_percent(session, user_id, book_id, bookmark):
    """Return the KOSync percentage that the same Kobo report wrote, or None.

    A Kobo bookmark keeps the device's whole-number percentage. The share to
    KOSync can store the finer CrossPoint value of the same place
    (``kobo.share_kobo_progress_with_koreader``). That row has the device
    ``Kobo`` and the bookmark's receipt as its timestamp. Any other row is
    from another report, so the bookmark value applies.
    """
    try:
        from .progress_syncing.models import KOSyncProgress
        from .services.koreader_position import KOBO_DEVICE
        if bookmark.server_modified_at is None:
            return None
        row = (session.query(KOSyncProgress.percentage)
               .filter(KOSyncProgress.user_id == int(user_id),
                       KOSyncProgress.document == str(book_id),
                       KOSyncProgress.device == KOBO_DEVICE,
                       KOSyncProgress.timestamp == bookmark.server_modified_at)
               .first())
    except Exception:
        log.debug("Could not load the shared Kobo percentage for book %s", book_id, exc_info=True)
        return None
    return row[0] if row else None


def _get_kosync_checksums_for_book(book_id):
    """Return request-independent KOSync document keys for a Calibre book."""
    try:
        rows = calibre_db.session.query(db.BookFormatChecksum.checksum).filter(
            db.BookFormatChecksum.book == book_id).all()
        return [row[0] for row in rows if row[0]]
    except Exception as ex:  # pragma: no cover - defensive during DB startup
        log.warning("Could not resolve KOSync checksums for book %s: %s", book_id, ex)
        return []


def mirror_read_status_to_readbook(session, user_id, book_id, finished):
    """Mirror a custom-read-column toggle into ``ub.ReadBook.read_status`` (#1343).

    When an admin designates a Calibre custom column as the read marker, the
    detail page reads read-status from *that* column — but ``ub.ReadBook`` is
    not thereby unused. KOReader/Kobo sync and the web reader write the
    tri-state there unconditionally (``kosync.update_book_read_status``), the
    "Currently reading" marker reads it (``book_is_in_progress``), and since
    #1340 the web reader refuses to share a position for a book whose row says
    FINISHED. Leaving the column and the row to disagree therefore produced two
    bugs at once: "mark read" protected nothing because no FINISHED row existed,
    and "mark unread" could not clear a FINISHED row the browser had written —
    wedging every later reader save with no way back through the UI.

    So the column is the display carrier, and this keeps the sync carrier in
    step with it. Both directions matter: FINISHED on set is what makes the
    guard fire, UNREAD on clear is the escape hatch that keeps it temporary.

    ``kosync._mark_custom_read_column`` is the same mirror in the other
    direction (a device completion reaching the column). That one is
    deliberately sticky — a sync must not un-read a book — whereas this one
    follows the toggle both ways, because here the user is the one asking.

    Status and its explicit choice clock are touched. ``times_started_reading`` and the position
    rows belong to ``reset_reading_position``, which the caller runs on clear.

    Even an explicit Unread choice needs a row: its intent must survive a
    future merge with a paused duplicate. It adds no start or position.
    """
    uid = int(user_id)
    row = session.query(ub.ReadBook).filter(
        ub.ReadBook.user_id == uid,
        ub.ReadBook.book_id == book_id).first()
    if row is None:
        row = ub.ReadBook(user_id=uid, book_id=book_id)
        session.add(row)
    row.read_status = ub.ReadBook.STATUS_FINISHED if finished else ub.ReadBook.STATUS_UNREAD
    row.read_status_choice_at = datetime.now(timezone.utc)


def custom_read_column_value(book):
    """Return the configured Calibre boolean read marker for ``book``.

    The caller deliberately gets an exception for a missing/reflection-stale
    column so it can choose whether that is fatal for its own operation.
    Absence of a row is Calibre's ordinary false value.
    """
    values = getattr(
        book, "custom_column_{}".format(config.config_read_column),
    )
    return bool(values and values[0].value)


def set_custom_read_column_value(book_id, value, source="read-status"):
    """Write the configured Calibre read marker and report whether it landed.

    Calibre custom columns are book-level, so this intentionally has no user
    parameter.  Sync callers use the boolean result to avoid acknowledging a
    device status that the application's configured source of truth did not
    accept.
    """
    column_id = getattr(config, "config_read_column", 0)
    if not column_id:
        return True
    try:
        book = calibre_db.get_book(book_id)
        if book is None:
            log.error("%s: book %s not found in calibre database", source, book_id)
            return False
        read_status = getattr(book, "custom_column_{}".format(column_id))
        if read_status:
            read_status[0].value = bool(value)
        else:
            cc_class = db.cc_classes[column_id]
            calibre_db.session.add(
                cc_class(value=bool(value), book=book_id),
            )
        calibre_db.session.commit()
        return True
    except (KeyError, AttributeError, IndexError):
        log.error(
            "%s: custom column No.%s does not exist in calibre database",
            source, column_id,
        )
    except (OperationalError, InvalidRequestError) as ex:
        calibre_db.session.rollback()
        log.error("%s: custom column write failed: %s", source, ex)
    return False


def queue_hardcover_mark_read(book_ids):
    """Queue the background Hardcover "mark as read" for books the current user
    just marked read (#2289). Same gate as the Kobo and KOReader progress push:
    the server-wide Hardcover switch, the user's own token, and the per-book
    reading-progress blacklist. The token is captured here because the worker
    thread has no request context. Never raises: Hardcover is best-effort and
    must not fail the read-status change that already committed."""
    try:
        from .services import hardcover
        if not (book_ids and config.hardcover_sync_enabled() and bool(hardcover)):
            return
        token = getattr(current_user, "hardcover_token", None)
        if not token:
            log.info("User %s has no Hardcover token, not marking books read on Hardcover",
                     current_user.name)
            return
        blocked = {row.book_id for row in ub.session.query(ub.HardcoverBookBlacklist).filter(
            ub.HardcoverBookBlacklist.book_id.in_(book_ids),
            ub.HardcoverBookBlacklist.blacklist_reading_progress.is_(True))}
        wanted = [book_id for book_id in book_ids if book_id not in blocked]
        if not wanted:
            return
        from .tasks.hardcover_sync import TaskHardcoverMarkRead
        WorkerThread.add(current_user.name, TaskHardcoverMarkRead(token, wanted))
    except Exception as ex:
        log.warning("Could not queue Hardcover mark-read for books %s: %s", book_ids, ex)


def queue_hardcover_reading_progress(user, book_id, percentage):
    """Queue the web reader's accepted position for Hardcover (#2289), behind
    the same gate as ``queue_hardcover_mark_read``. The push is coalesced per
    book on the worker (``queue_reading_progress``), so page turns never wait
    on Hardcover. Never raises: the bookmark save must not fail over it."""
    try:
        from .services import hardcover
        if not (config.hardcover_sync_enabled() and bool(hardcover)):
            return
        token = getattr(user, "hardcover_token", None)
        if not token:
            return
        blocked = ub.session.query(ub.HardcoverBookBlacklist).filter(
            ub.HardcoverBookBlacklist.book_id == book_id,
            ub.HardcoverBookBlacklist.blacklist_reading_progress.is_(True)).first()
        if blocked:
            return
        from .tasks.hardcover_sync import queue_reading_progress
        queue_reading_progress(user.name, token, user.id, book_id, percentage)
    except Exception as ex:
        log.warning("Could not queue Hardcover progress for book %s: %s", book_id, ex)


def edit_book_read_status(book_id, read_status=None, sync_hardcover=True):
    """Set or toggle the current user's read status for one book.

    ``sync_hardcover=False`` lets a bulk caller queue one Hardcover task for the
    whole selection instead of one per book (see ``queue_hardcover_mark_read``).
    """
    if not config.config_read_column:
        book = ub.session.query(ub.ReadBook).filter(and_(ub.ReadBook.user_id == int(current_user.id),
                                                         ub.ReadBook.book_id == book_id)).first()
        if book:
            if read_status is None:
                if book.read_status == ub.ReadBook.STATUS_FINISHED:
                    book.read_status = ub.ReadBook.STATUS_UNREAD
                else:
                    book.read_status = ub.ReadBook.STATUS_FINISHED
            else:
                book.read_status = ub.ReadBook.STATUS_FINISHED if read_status else ub.ReadBook.STATUS_UNREAD
        else:
            # The same inversion the custom-column branch had: this used to set
            # FINISHED unconditionally, so an explicit "mark unread" for a book
            # with no row yet marked it READ. Reachable from the API
            # (`cps/api/books.py`), bulk edit (`cps/editbooks.py`) and anywhere
            # else that passes read_status=False. A bare toggle (None) on an
            # absent row still means "mark read".
            read_book = ub.ReadBook(user_id=current_user.id, book_id=book_id)
            read_book.read_status = (ub.ReadBook.STATUS_FINISHED
                                     if read_status is None or read_status
                                     else ub.ReadBook.STATUS_UNREAD)
            book = read_book
        now_unread = book.read_status == ub.ReadBook.STATUS_UNREAD
        book.read_status_choice_at = datetime.now(timezone.utc)
        if not book.kobo_reading_state:
            kobo_reading_state = ub.KoboReadingState(user_id=current_user.id, book_id=book_id)
            kobo_reading_state.current_bookmark = ub.KoboBookmark()
            kobo_reading_state.statistics = ub.KoboStatistics()
            book.kobo_reading_state = kobo_reading_state
        # #683: marking a book unread resets its reading progress so the ghost
        # "% read" the user can't otherwise clear goes away.
        if now_unread:
            reset_reading_position(ub.session, current_user.id, book_id)
        ub.session.merge(book)
        ub.session_commit("Book {} readbit toggled".format(book_id))
    else:
        now_unread = False
        try:
            book = calibre_db.get_filtered_book(book_id, True)
            book_read_status = getattr(book, 'custom_column_' + str(config.config_read_column))
            if len(book_read_status):
                if read_status is None:
                    book_read_status[0].value = not book_read_status[0].value
                else:
                    book_read_status[0].value = read_status is True
                calibre_db.session.commit()
                now_unread = not book_read_status[0].value
            else:
                # ``value=read_status or 1`` marked the book READ for an
                # explicit ``read_status=False`` — asking to un-read a book that
                # had no column row yet did the opposite of what was asked, and
                # would now push that same inversion into ub.ReadBook below.
                # Absent means unread, so an explicit request is honoured and a
                # bare toggle (None) still means "mark read".
                new_value = True if read_status is None else bool(read_status)
                cc_class = db.cc_classes[config.config_read_column]
                new_cc = cc_class(value=new_value, book=book_id)
                calibre_db.session.add(new_cc)
                calibre_db.session.commit()
                now_unread = not new_value
        except (KeyError, AttributeError, IndexError):
            log.error(
                "Custom Column No.{} does not exist in calibre database".format(config.config_read_column))
            return "Custom Column No.{} does not exist in calibre database".format(config.config_read_column)
        except (OperationalError, InvalidRequestError) as ex:
            calibre_db.session.rollback()
            log.error("Read status could not set: {}".format(ex))
            return _("Read status could not set: {}".format(ex.orig))
        # #683: keep the reading progress in step with a custom read column too —
        # marking unread there also clears the ghost "% read".
        if now_unread:
            reset_reading_position(ub.session, current_user.id, book_id)
        # #1343: the custom column is the *display* carrier; ub.ReadBook is the
        # *sync* carrier that KOReader/Kobo and the web reader write regardless
        # of it. Left unmirrored the two disagree, and since #1340 that
        # disagreement is user-visible in both directions — see
        # mirror_read_status_to_readbook. Runs after the reset above so that
        # keeps owning the position rows and its own accounting.
        mirror_read_status_to_readbook(ub.session, current_user.id, book_id, not now_unread)
        ub.session_commit("Read status updated for book {}".format(book_id))
    if sync_hardcover and not now_unread:
        queue_hardcover_mark_read([book_id])
    return ""


# Deletes a book from the local filestorage, returns True if deleting is successful, otherwise false
def delete_book_file(book, calibrepath, book_format=None):
    # check that path is 2 elements deep, check that target path has no sub folders
    if book.path.count('/') == 1:
        path = os.path.join(calibrepath, book.path)
        if book_format:
            for file in os.listdir(path):
                if file.upper().endswith("."+book_format):
                    os.remove(os.path.join(path, file))
            return True, None
        else:
            if os.path.isdir(path):
                try:
                    for root, folders, files in os.walk(path):
                        for f in files:
                            os.unlink(os.path.join(root, f))
                        if len(folders):
                            log.warning("Deleting book {} failed, path {} has subfolders: {}".format(book.id,
                                        book.path, folders))
                            return True, _("Deleting bookfolder for book %(id)s failed, path has subfolders: %(path)s",
                                           id=book.id,
                                           path=book.path)
                    shutil.rmtree(path)
                except (IOError, OSError) as ex:
                    if _directory_contains_only_nfs_placeholders(path):
                        log.warning(
                            "Deleting book %s left NFS placeholder files in %s; continuing database cleanup",
                            book.id, path,
                        )
                        return True, None
                    log.error("Deleting book %s failed: %s", book.id, ex)
                    return False, _("Deleting book %(id)s failed: %(message)s", id=book.id, message=ex)
                authorpath = os.path.join(calibrepath, os.path.split(book.path)[0])
                if not os.listdir(authorpath):
                    try:
                        os.rmdir(authorpath)
                    except (IOError, OSError) as ex:
                        log.error("Deleting authorpath for book %s failed: %s", book.id, ex)
                return True, None

    log.error("Deleting book %s from database only, book path in database not valid: %s",
              book.id, book.path)
    return True, _("Deleting book %(id)s from database only, book path in database not valid: %(path)s",
                   id=book.id,
                   path=book.path)

def _same_filesystem_entry(first, second):
    """True when two path spellings name one file or folder, e.g. a case-only
    rename on a case-insensitive filesystem (APFS, NTFS, exFAT, SMB)."""
    try:
        if os.path.samefile(first, second):
            return True
    except OSError:
        return False
    # Some mounts give each spelling of a name its own inode number (a CIFS
    # share mounted with noserverino, some FUSE filesystems), so samefile
    # calls two spellings of one file different (#3249). When the paths differ
    # only in case, they are two entries only if the folder lists both names.
    if os.path.normpath(first).casefold() != os.path.normpath(second).casefold():
        return False
    return not (_listed_as_spelled(first) and _listed_as_spelled(second))


def _listed_as_spelled(path):
    """Whether the folder holding path lists its name with exactly this spelling."""
    parent, name = os.path.split(os.path.normpath(path))
    try:
        return name in os.listdir(parent or os.curdir)
    except OSError:
        # Unknown counts as one entry, so nothing is removed as a duplicate.
        return False


def _keep_file_in_the_way(path):
    """Rename a different file that a move is about to overwrite.

    A folder left by an interrupted move can hold another version of the book.
    It stays beside the book instead of being replaced by it.
    """
    stem, extension = os.path.splitext(path)
    kept, number = f"{stem} (kept){extension}", 2
    while os.path.exists(kept):
        kept, number = f"{stem} (kept {number}){extension}", number + 1
    os.rename(path, kept)
    log.warning("%s was in the way of a move; kept it as %s", path, kept)


def _is_another_file(existing, incoming):
    return (os.path.isfile(existing) and not _same_filesystem_entry(existing, incoming)
            and not filecmp.cmp(existing, incoming, shallow=False))


def rename_all_files_on_change(one_book, new_path, old_path, all_new_name, gdrive=False):
    for file_format in one_book.data:
        if not gdrive:
            if not os.path.exists(new_path):
                os.makedirs(new_path)
            
            old_file = os.path.join(old_path, file_format.name + '.' + file_format.format.lower())
            new_file = os.path.join(new_path, all_new_name + '.' + file_format.format.lower())
            
            # Skip if source and destination are the same
            if old_file == new_file:
                log.debug("Skipping file rename - source and destination are identical: %s", old_file)
                continue
            
            # Check if source file exists
            if not os.path.exists(old_file):
                log.warning("Source file not found for rename: %s", old_file)
                # Check if the file already has the new name (perhaps from a previous partial operation)
                if os.path.exists(new_file):
                    log.info("File already exists at destination: %s", new_file)
                    file_format.name = all_new_name
                    continue
                else:
                    log.error("Neither old nor new file exists - cannot rename %s to %s", old_file, new_file)
                    continue
            
            # Check if destination already exists. On a case-insensitive filesystem a
            # case-only rename "finds" the source itself there; removing it would
            # delete the only copy of the book (#2559).
            same_entry = _same_filesystem_entry(old_file, new_file)
            if os.path.exists(new_file) and not same_entry:
                try:
                    if _is_another_file(new_file, old_file):
                        _keep_file_in_the_way(new_file)
                    else:
                        # An identical copy is replaced by the move itself, never
                        # removed first: if it is the source under another
                        # spelling, removing it would delete the book (#3249).
                        os.replace(old_file, new_file)
                        file_format.name = all_new_name
                        continue
                except OSError as ex:
                    # Keep both files and the name the catalog has.
                    log.error("Could not clear the way for %s: %s", new_file, ex)
                    continue
            
            # Attempt to rename the file
            try:
                shutil.move(old_file, new_file)
                log.debug("Successfully renamed %s to %s", old_file, new_file)
            except OSError as ex:
                log.error("Failed to rename file from %s to %s: %s", old_file, new_file, ex)
                if same_entry:
                    # The file is still in place under its old name; a copy onto
                    # itself would gain nothing, so keep the old name in the database.
                    continue
                # Try copy+delete as fallback for permission issues (e.g., network shares,
                # cross-ownership bind mounts — janeczku/calibre-web#3437).
                try:
                    log.info("Attempting copy+delete fallback for %s", old_file)
                    copy_with_metadata_fallback(old_file, new_file)
                    os.remove(old_file)
                    log.info("Successfully copied and removed old file: %s", old_file)
                except (OSError, IOError) as fallback_ex:
                    log.error("Copy+delete fallback also failed for %s: %s", old_file, fallback_ex)
                    # Don't update the database name if we failed to rename the file
                    continue
        else:
            g_file = gd.getFileFromEbooksFolder(old_path,
                                                file_format.name + '.' + file_format.format.lower())
            if g_file:
                gd.moveGdriveFileRemote(g_file, all_new_name + '.' + file_format.format.lower())
                gd.updateDatabaseOnEdit(g_file['id'], all_new_name + '.' + file_format.format.lower())
            elif gd.getFileFromEbooksFolder(new_path, all_new_name + '.' + file_format.format.lower()):
                log.info("File already renamed on gdrive: %s", all_new_name)
            else:
                # Nothing was renamed, so the catalog keeps the name the file has.
                log.error(
                    "File %s not found on gdrive path %s",
                    file_format.name + '.' + file_format.format.lower(),
                    old_path,
                )
                continue

        # change name in Database
        file_format.name = all_new_name


# Moves files in file storage during author/title rename, or from temp dir to file storage
def update_dir_structure_file(book_id, calibre_path, original_filepath, new_author, db_filename):
    # get book database entry from id, if original path overwrite source with original_filepath
    local_book = calibre_db.get_book(book_id)
    if original_filepath:
        path = original_filepath
    else:
        path = os.path.join(calibre_path, local_book.path)

    # Create (current) author_dir and title_dir from database
    author_dir = local_book.path.split('/')[0]
    title_dir = local_book.path.split('/')[1]

    new_title_dir = get_valid_filename(local_book.title, chars=96) + " (" + str(book_id) + ")"
    if new_author:
        new_author_dir = get_valid_filename(new_author, chars=96)
    else:
        new_author = new_author_dir = author_dir

    if title_dir != new_title_dir or author_dir != new_author_dir or original_filepath:
        error = move_files_on_change(calibre_path,
                                     new_author_dir,
                                     new_title_dir,
                                     local_book,
                                     db_filename,
                                     original_filepath,
                                     path)
        if error:
            return error
        new_path = os.path.join(calibre_path, new_author_dir, new_title_dir).replace('\\', '/')
        all_new_name = get_valid_filename(local_book.title, chars=42) + ' - ' \
                       + get_valid_filename(new_author, chars=42)
        # Book folder already moved, only files need to be renamed
        rename_all_files_on_change(local_book, new_path, new_path, all_new_name)
    return False


def upload_new_file_gdrive(book_id, first_author, title, title_dir, original_filepath, filename_ext):
    book = calibre_db.get_book(book_id)
    file_name = get_valid_filename(title, chars=42) + ' - ' + \
        get_valid_filename(first_author, chars=42) + filename_ext
    gdrive_path = os.path.join(get_valid_filename(first_author, chars=96),
                               title_dir + " (" + str(book_id) + ")")
    book.path = gdrive_path.replace("\\", "/")
    gd.uploadFileToEbooksFolder(os.path.join(gdrive_path, file_name).replace("\\", "/"), original_filepath)
    return False


def update_dir_structure_gdrive(book_id, first_author):
    book = calibre_db.get_book(book_id)

    authordir = book.path.split('/')[0]
    titledir = book.path.split('/')[1]
    new_authordir = get_valid_filename(first_author, chars=96)
    new_titledir = get_valid_filename(book.title, chars=96) + " (" + str(book_id) + ")"

    if titledir != new_titledir:
        g_file = gd.getFileFromEbooksFolder(authordir, titledir)
        if g_file:
            gd.moveGdriveFileRemote(g_file, new_titledir)
            book.path = book.path.split('/')[0] + '/' + new_titledir
            gd.updateDatabaseOnEdit(g_file['id'], book.path)     # only child folder affected
        else:
            return _('File %(file)s not found on Google Drive', file=book.path)  # file not found

    if authordir != new_authordir:
        g_file = gd.getFileFromEbooksFolder(authordir, new_titledir)
        if g_file:
            new_authordir = gd.moveGdriveFolderRemote(g_file, new_authordir, single_book=True)
            book.path = new_authordir + '/' + book.path.split('/')[1]
            gd.updateDatabaseOnEdit(g_file['id'], book.path)
        else:
            return _('File %(file)s not found on Google Drive', file=authordir)  # file not found'''
    if titledir != new_titledir or authordir != new_authordir :
        all_new_name = get_valid_filename(book.title, chars=42) + ' - ' \
                       + get_valid_filename(new_authordir, chars=42)
        rename_all_files_on_change(book, book.path, book.path, all_new_name, gdrive=True)  # todo: Move filenames on gdrive
    return False


def _move_back(moved):
    for src_file, dest_file in reversed(moved):
        try:
            shutil.move(dest_file, src_file)
        except OSError as ex:
            log.error("Could not move %s back to %s: %s", dest_file, src_file, ex)


def restore_book_files(calibre_path, book, moved_path, moved_names):
    """Move a book's files back to the folder and names the catalog holds.

    Called after a move succeeded but saving it failed and was rolled back:
    the catalog names the old place while the files sit at moved_path under
    moved_names ({data id: file name}). Nothing is overwritten: a file already
    at the old place stays and is reported. Returns an error message or False.
    """
    if config.config_use_google_drive:
        return False
    source = os.path.join(calibre_path, moved_path)
    target = os.path.join(calibre_path, book.path)
    problems = []
    try:
        if moved_path != book.path and os.path.isdir(source):
            if not os.path.exists(target):
                move_path(source, target)
            elif _same_filesystem_entry(source, target):
                # Case-only change on a case-insensitive filesystem (#2559).
                os.rename(source, target)
            else:
                # The folder name carries this book's id, so anything already
                # in it is this book's, left by an earlier interrupted move.
                for dir_name, __, file_list in os.walk(source):
                    dest_dir = target + dir_name[len(source):]
                    os.makedirs(dest_dir, exist_ok=True)
                    for file in file_list:
                        dest_file = os.path.join(dest_dir, file)
                        if os.path.exists(dest_file):
                            problems.append(dest_file)
                        else:
                            shutil.move(os.path.join(dir_name, file), dest_file)
            for leftover in (source, os.path.dirname(source)):
                try:
                    os.rmdir(leftover)
                except OSError:
                    pass
    except OSError as ex:
        return str(ex)
    for data in book.data:
        extension = '.' + data.format.lower()
        wanted = os.path.join(target, data.name + extension)
        current = os.path.join(target, moved_names.get(data.id, data.name) + extension)
        try:
            if current != wanted and os.path.exists(current):
                if os.path.exists(wanted) and not _same_filesystem_entry(current, wanted):
                    problems.append(wanted)
                    continue
                os.rename(current, wanted)
        except OSError as ex:
            problems.append("{} ({})".format(wanted, ex))
            continue
        if not os.path.exists(wanted):
            problems.append(wanted)
    if problems:
        return "files not back in place: " + ", ".join(problems)
    return False


@contextmanager
def files_follow_rollback(book):
    """Keep a book's files where the catalog says they are if saving fails.

    Wrap the commit that follows a move of the book's files. If it raises,
    the session is rolled back, which restores the old folder and file names
    in the catalog, and the files are moved back to match. The exception is
    re-raised with ``files_restored`` set to whether that worked.
    """
    files = book_files_place(book)
    try:
        yield
    except Exception as ex:
        ex.files_restored = return_files_to_catalog_place(files)
        raise


def book_files_place(book):
    """Where a book's files are now, for return_files_to_catalog_place."""
    return book.id, book.path, {data.id: data.name for data in book.data}


def return_files_to_catalog_place(files):
    """Roll the session back and move a book's files to where the catalog then has them.

    ``files`` is the book_files_place taken after the move. Does nothing when
    the move was already saved. Returns whether files and catalog agree.
    """
    book_id, moved_path, moved_names = files
    try:
        calibre_db.session.rollback()
        restored = calibre_db.get_book(book_id)
        error = False
        if restored is not None and (
                restored.path != moved_path
                or any(moved_names.get(data.id, data.name) != data.name for data in restored.data)):
            error = restore_book_files(config.get_book_path(), restored, moved_path, moved_names)
        if error:
            log.error("Could not move book %s back after a failed save: %s", book_id, error)
        return not error
    except Exception as restore_ex:
        log.error_or_exception("Could not move book %s back after a failed save: %s", book_id, restore_ex)
        return False


def move_files_on_change(calibre_path, new_author_dir, new_titledir, localbook, db_filename, original_filepath, path):
    new_path = os.path.join(calibre_path, new_author_dir, new_titledir)
    try:
        if original_filepath:
            if not os.path.isdir(new_path):
                os.makedirs(new_path)
            try:
                shutil.move(original_filepath, os.path.join(new_path, db_filename))
            except OSError as ex:
                log.error("Rename title from %s to %s failed with error: %s, trying copy+delete fallback",
                         path, new_path, ex)
                dest_filepath = os.path.join(new_path, db_filename)
                try:
                    # copy_with_metadata_fallback handles the EPERM-on-chmod case that
                    # affects cross-ownership bind mounts (janeczku/calibre-web#3437):
                    # copy2's copystat() raises EPERM on restricted filesystems even
                    # though copyfile() succeeded — the helper retries with a data-only
                    # copy in that case, so the upload completes instead of surfacing
                    # the confusing permission error to the user.
                    copy_with_metadata_fallback(original_filepath, dest_filepath)
                except (OSError, IOError) as fallback_ex:
                    log.error("Copy+delete fallback also failed: %s", fallback_ex)
                    raise
                try:
                    os.remove(original_filepath)
                except (OSError, IOError) as rm_ex:
                    log.warning("Failed to remove staging file after copy: %s", rm_ex)
            log.debug("Moving title: %s to %s", original_filepath, new_path)
        else:
            # Check new path is not valid path
            if not os.path.exists(new_path):
                # move original path to new path
                log.debug("Moving title: %s to %s", path, new_path)
                # move_path renames (creating a new author folder first) and only
                # copies across filesystems, skipping metadata the destination
                # refuses, such as an NFSv4 ACL (#2921).
                move_path(path, new_path)
            elif _same_filesystem_entry(path, new_path):
                # Case-only rename on a case-insensitive filesystem: the "existing"
                # folder is this book's own folder, so rename it in place (#2559).
                # A rename through a temporary name is unsafe here: Docker Desktop's
                # bind mount can report the second step as done without doing it.
                log.debug("Renaming title folder in place: %s to %s", path, new_path)
                os.rename(path, new_path)
            else:  # path is valid copy only files to new location (merge)
                log.info("Moving title: %s into existing: %s", path, new_path)
                # Every file moves or none does: a book split across two folders
                # can't be read from the one the catalog names.
                moved = []
                for dir_name, __, file_list in os.walk(path):
                    for file in file_list:
                        src_file = os.path.join(dir_name, file)
                        dest_dir = new_path + dir_name[len(path):]
                        dest_file = os.path.join(dest_dir, file)
                        
                        try:
                            os.makedirs(dest_dir, exist_ok=True)
                            if _is_another_file(dest_file, src_file):
                                _keep_file_in_the_way(dest_file)
                        except OSError:
                            _move_back(moved)
                            raise
                        try:
                            shutil.move(src_file, dest_file)
                        except OSError as ex:
                            log.error("Failed to move file %s to %s: %s, trying copy+delete", src_file, dest_file, ex)
                            try:
                                # copy_with_metadata_fallback handles the EPERM-on-chmod case
                                # that affects cross-ownership bind mounts (janeczku/calibre-web#3437).
                                copy_with_metadata_fallback(src_file, dest_file)
                                os.remove(src_file)
                            except (OSError, IOError) as fallback_ex:
                                log.error("Copy+delete fallback failed for %s: %s", src_file, fallback_ex)
                                _move_back(moved)
                                raise
                        moved.append((src_file, dest_file))
            
            # Try to remove old author directory if empty
            if os.path.exists(os.path.split(path)[0]) and not os.listdir(os.path.split(path)[0]):
                try:
                    os.rmdir(os.path.split(path)[0])
                except (IOError, OSError) as ex:
                    log.error("Deleting authorpath for book %s failed: %s", localbook.id, ex)
        
        # change location in database to new author/title path
        localbook.path = os.path.join(new_author_dir, new_titledir).replace('\\', '/')
    except OSError as ex:
        log.error_or_exception("Rename title from {} to {} failed with error: {}".format(path, new_path, ex))
        return _("Rename title from: '%(src)s' to '%(dest)s' failed with error: %(error)s",
                 src=path, dest=new_path, error=str(ex))
    return False


def rename_files_on_change(first_author,
                           renamed_author,
                           local_book,
                           original_filepath="",
                           path="",
                           calibre_path="",
                           gdrive=False):
    # Rename all files from old names to new names
    #try:
        #clean_author_database(renamed_author, calibre_path, gdrive=gdrive)
        #if first_author and first_author not in renamed_author:
        #    clean_author_database([first_author], calibre_path, local_book, gdrive)
        #if not gdrive and not renamed_author and not original_filepath and len(os.listdir(os.path.dirname(path))) == 0:
        #    shutil.rmtree(os.path.dirname(path))
    #except (OSError, FileNotFoundError) as ex:
    #    log.error_or_exception("Error in rename file in path {}".format(ex))
    #    return _("Error in rename file in path: {}".format(str(ex)))
    return False


def delete_book_gdrive(book, book_format):
    error = None
    if book_format:
        name = ''
        for entry in book.data:
            if entry.format.upper() == book_format:
                name = entry.name + '.' + book_format
        g_file = gd.getFileFromEbooksFolder(book.path, name, nocase=True)
    else:
        g_file = gd.getFileFromEbooksFolder(os.path.dirname(book.path), book.path.split('/')[1])
    if g_file:
        gd.deleteDatabaseEntry(g_file['id'])
        g_file.Trash()
    else:
        error = _('Book path %(path)s not found on Google Drive', path=book.path)  # file not found

    return error is None, error


class _LocalFormatDelete:
    """A reversible, same-filesystem format deletion staged for a DB commit."""

    def __init__(self, renamed_files):
        self.renamed_files = renamed_files

    def restore(self):
        errors = []
        for original, quarantine in reversed(self.renamed_files):
            if not os.path.exists(quarantine):
                continue
            if os.path.exists(original):
                errors.append(
                    "{} already exists; quarantined copy retained at {}".format(
                        original, quarantine
                    )
                )
                continue
            try:
                os.replace(quarantine, original)
            except OSError as ex:
                errors.append("{}: {}".format(original, ex))
        if errors:
            return False, "; ".join(errors)
        return True, None

    def finalize(self):
        failed = False
        for _original, quarantine in self.renamed_files:
            try:
                os.remove(quarantine)
            except OSError as ex:
                failed = True
                log.error(
                    "Removing quarantined format file %s failed: %s",
                    quarantine,
                    ex,
                )
        if failed:
            return False, "One or more quarantined format files could not be removed"
        return True, None


class _GDriveFormatDelete:
    """A reversible remote rename, finalized by trashing only after DB commit."""

    def __init__(self, g_file, original_title):
        self.g_file = g_file
        self.original_title = original_title

    def restore(self):
        try:
            gd.moveGdriveFileRemote(self.g_file, self.original_title)
            gd.updateDatabaseOnEditStrict(self.g_file["id"], self.original_title)
            return True, None
        except Exception as ex:
            return False, str(ex)

    def finalize(self):
        try:
            self.g_file.Trash()
            gd.deleteDatabaseEntryStrict(self.g_file["id"])
            return True, None
        except Exception as ex:
            return False, str(ex)


def _format_quarantine_name(filename):
    return ".{}.cwng-delete-{}.quarantine".format(filename, uuid4().hex)


def _restore_gdrive_after_staging_failure(g_file, original_title):
    """Reconcile an ambiguous Drive rename by ID, then restore cache state."""
    try:
        remote_file = gd.getGdriveFileById(g_file["id"])
    except Exception as ex:
        log.warning(
            "Refreshing Google Drive file %s after a staging failure failed; "
            "attempting compensation with the existing handle: %s",
            g_file["id"],
            ex,
        )
        remote_file = g_file

    if remote_file.get("title") != original_title:
        gd.moveGdriveFileRemote(remote_file, original_title)
    gd.updateDatabaseOnEditStrict(g_file["id"], original_title)


def stage_book_format_delete(book, calibrepath, book_format):
    """Hide one format reversibly until its ``Data`` deletion commits.

    Local files are atomically renamed within their current directory, which
    keeps the operation on the same filesystem. Google Drive files receive an
    equivalent reversible remote rename. Callers must invoke ``restore`` when
    their database transaction fails and ``finalize`` only after it commits.
    """
    normalized_format = book_format.upper()
    if config.config_use_google_drive:
        name = next(
            (
                entry.name + "." + entry.format.lower()
                for entry in book.data
                if entry.format.upper() == normalized_format
            ),
            "",
        )
        g_file = (
            gd.getFileFromEbooksFolder(book.path, name, nocase=True) if name else None
        )
        if not g_file:
            return None, _(
                "Book path %(path)s not found on Google Drive", path=book.path
            )
        original_title = g_file["title"]
        quarantine_title = _format_quarantine_name(original_title)
        try:
            gd.moveGdriveFileRemote(g_file, quarantine_title)
            gd.updateDatabaseOnEditStrict(g_file["id"], quarantine_title)
        except Exception as ex:
            try:
                _restore_gdrive_after_staging_failure(g_file, original_title)
            except Exception as restore_ex:
                log.error(
                    "Restoring Google Drive format for book %s after staging "
                    "failed; remote bytes may remain quarantined: %s",
                    book.id,
                    restore_ex,
                )
            return None, _(
                "Deleting book %(id)s failed: %(message)s", id=book.id, message=ex
            )
        return _GDriveFormatDelete(g_file, original_title), None

    if book.path.count("/") != 1:
        log.error(
            "Deleting format from database only, book path in database not valid: %s",
            book.path,
        )
        return _LocalFormatDelete([]), _(
            "Deleting book %(id)s from database only, book path in database not valid: %(path)s",
            id=book.id,
            path=book.path,
        )

    path = os.path.join(calibrepath, book.path)
    renamed_files = []
    try:
        filenames = os.listdir(path)
        for filename in filenames:
            if not filename.upper().endswith("." + normalized_format):
                continue
            original = os.path.join(path, filename)
            quarantine = os.path.join(path, _format_quarantine_name(filename))
            os.replace(original, quarantine)
            renamed_files.append((original, quarantine))
    except (IOError, OSError) as ex:
        restored, restore_error = _LocalFormatDelete(renamed_files).restore()
        if not restored:
            log.error(
                "Restoring staged format files for book %s also failed: %s",
                book.id,
                restore_error,
            )
        log.error("Deleting book %s failed: %s", book.id, ex)
        return None, _(
            "Deleting book %(id)s failed: %(message)s", id=book.id, message=ex
        )
    return _LocalFormatDelete(renamed_files), None


def reset_password(user_id):
    existing_user = ub.session.query(ub.User).filter(ub.User.id == user_id).first()
    if not existing_user:
        return 0, None
    if not config.get_mail_server_configured():
        return 2, None
    try:
        password = generate_random_password(config.config_password_min_length)
        existing_user.password = generate_password_hash(password)
        sign_ins.end_others(existing_user.id)
        ub.session.flush()
        send_registration_mail(existing_user.email, existing_user.name, password, True)
        ub.session.commit()
        return 1, existing_user.name
    except Exception:
        ub.session.rollback()
        return 0, None


def generate_random_password(min_length):
    min_length = max(8, min_length) - 4
    random_source = "abcdefghijklmnopqrstuvwxyz01234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%&*()?"
    # select 1 lowercase
    s = "abcdefghijklmnopqrstuvwxyz"
    password = [s[c % len(s)] for c in os.urandom(1)]
    # select 1 uppercase
    s = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    password.extend([s[c % len(s)] for c in os.urandom(1)])
    # select 1 digit
    s = "01234567890"
    password.extend([s[c % len(s)] for c in os.urandom(1)])
    # select 1 special symbol
    s = "!@#$%&*()?"
    password.extend([s[c % len(s)] for c in os.urandom(1)])

    # generate other characters
    password.extend([random_source[c % len(random_source)] for c in os.urandom(min_length)])

    # password_list = list(password)
    # shuffle all characters
    random.SystemRandom().shuffle(password)
    return ''.join(password)


def uniq(inpt):
    output = []
    inpt = [" ".join(inp.split()) for inp in inpt]
    for x in inpt:
        if x not in output:
            output.append(x)
    return output


def _taken_by_another_user(column, value, user_id):
    # Uniqueness is case-insensitive, so the account being edited must not count
    # as a clash with itself: renaming "myname" to "MyName" is not a collision.
    query = ub.session.query(ub.User.id).filter(func.lower(column) == value.lower())
    if user_id is not None:
        query = query.filter(ub.User.id != user_id)
    return query.first() is not None


def check_email(email, user_id=None):
    """Return the normalized address, or raise if another account already uses it.

    Pass ``user_id`` when changing an existing account's address."""
    email = valid_email(email)
    # A blank address is "no email", not a value to collide on (#2153).
    if email and _taken_by_another_user(ub.User.email, email, user_id):
        log.error("Found an existing account for this Email address")
        raise Exception(_("Found an existing account for this Email address"))
    return email


def check_username(username, user_id=None):
    """Return the stripped name, or raise if another account already uses it.

    Pass ``user_id`` when renaming an existing account."""
    username = strip_whitespaces(username)
    if _taken_by_another_user(ub.User.name, username, user_id):
        log.error("This username is already taken")
        raise Exception(_("This username is already taken"))
    return username


def valid_email(emails):
    valid_emails = []
    for email in emails.split(','):
        email = strip_whitespaces(email)
        # if email is not deleted
        if email:
            # Regex according to https://developer.mozilla.org/en-US/docs/Web/HTML/Element/input/email#validation
            if not re.search(r"^[\w.!#$%&'*+\\/=?^_`{|}~-]+@[\w](?:[\w-]{0,61}[\w])?(?:\.[\w](?:[\w-]{0,61}[\w])?)*$",
                             email):
                log.error("Invalid Email address format for {}".format(email))
                raise Exception(_("Invalid Email address format"))
            valid_emails.append(email)
    return ",".join(valid_emails)


def valid_password(check_password):
    if config.config_password_policy:
        verify = ""
        if config.config_password_min_length > 0:
            verify += r"^(?=.{" + str(config.config_password_min_length) + ",}$)"
        if config.config_password_number:
            verify += r"(?=.*?\d)"
        if config.config_password_lower:
            verify += r"(?=.*?[\p{Ll}])"
        if config.config_password_upper:
            verify += r"(?=.*?[\p{Lu}])"
        if config.config_password_character:
            verify += r"(?=.*?[\p{Letter}])"
        if config.config_password_special:
            verify += r"(?=.*?[^\p{Letter}\s0-9])"
        match = regex.match(verify, check_password)
        if not match:
            raise Exception(_("Password doesn't comply with password validation rules"))
    return check_password
# ################################# External interface #################################


def update_dir_structure(book_id,
                         calibre_path,
                         first_author=None,     # change author of book to this author
                         original_filepath=None,
                         db_filename=None):
    if config.config_use_google_drive:
        return update_dir_structure_gdrive(book_id, first_author)
    else:
        return update_dir_structure_file(book_id,
                                         calibre_path,
                                         original_filepath,
                                         first_author,
                                         db_filename)


def delete_book(book, calibrepath, book_format):
    if not book_format:
        clear_cover_thumbnail_cache(book.id)  # here it breaks
        calibre_db.delete_dirty_metadata(book.id)
    if config.config_use_google_drive:
        return delete_book_gdrive(book, book_format)
    else:
        return delete_book_file(book, calibrepath, book_format)


# ############################### Cover cache policy ##################################################################
#
# A cover response may be cached for a year. What makes that safe is that the
# URL changes when the cover changes — the stored copy is never invalidated.
# Two conditions must BOTH hold before the long lifetime is granted, and they
# are the whole policy:
#
#   1. The URL carries a ``c=`` token that MATCHES this book's current cover
#      version (``cover_version.cover_version_token`` — microsecond-resolution
#      ``Books.last_modified``, the column ``mark_book_modified`` stamps). A
#      token is not taken on trust: an arbitrary or stale ``c=`` value names a
#      version we are not serving, so it gets the ordinary revalidating answer.
#      This is also what stops a *series* cover URL — whose ``c=`` is a rolling
#      calendar stamp, not a book version — from pinning a book cover it fell
#      through to.
#   2. The bytes being sent are the ones that URL will ALWAYS name. A request
#      for ``sm``/``md``/``lg`` whose thumbnail does not exist yet is answered
#      from the original ``cover.jpg`` while generation is queued in the
#      background; that response is a *stand-in*, and the same URL will serve
#      the real thumbnail minutes later. Marking it immutable would pin the
#      full-size original for a year and defeat the resizing entirely, so a
#      fallback stays revalidating. ``og`` and the bare ``/cover/<id>`` ask for
#      the original, so for those the original IS canonical.
#
# Anything that fails either condition keeps the framework default —
# ``Cache-Control: no-cache``, i.e. revalidate against the ETag ``send_file``
# already emits. That is the behaviour on main for every cover URL, so nothing
# regresses; caching is added only where it can be proven correct.
#
# ``private``, never ``public``, plus an explicit ``Vary: Cookie``:
# ``get_book_cover`` resolves the book through ``get_filtered_book``, which
# applies the CURRENT USER's visibility (hidden and archived books included).
# ``private`` keeps shared caches out; ``Vary: Cookie`` keeps one browser
# profile from reusing user A's cover for user B after a re-login. Flask
# already adds that ``Vary`` as a side effect of touching the session — it is
# restated here so the guarantee is the code's, not a side effect's.
#
# What this does NOT cover, stated so nobody reads more into it than is there:
#   * A cover replaced OUTSIDE the app (editing ``cover.jpg`` on disk, or in
#     Google Drive, without touching the database) does not move
#     ``last_modified``. Versioning is only as good as the timestamp, and
#     out-of-band file edits are not supported by it.
#   * The token comes from a wall clock. ``mark_book_modified`` guarantees it
#     strictly increases for SEQUENTIAL writes to one book, which is what a
#     clock's lack of uniqueness would otherwise break; two genuinely CONCURRENT
#     writes to the same book read the same previous value and can still land on
#     one token. That race already decides which cover.jpg survives by
#     last-write-wins, so both clients end up naming the file that won — but it
#     is a wall clock, not an atomic revision, and this is where that shows.
#   * An already-open page keeps the URL it rendered with until it re-renders.
#     Versioning invalidates on the next fetch, it does not push.
COVER_VERSIONED_CACHE_CONTROL = "private, max-age=31536000, immutable"


def cover_cache_control(book, canonical):
    """The Cache-Control value for this cover response, or None to leave the
    framework default (``no-cache``) in place.

    ``canonical`` is the caller's answer to condition 2 above: whether the
    bytes about to be sent are the ones this URL permanently names.
    """
    try:
        if not canonical:
            return None
        from flask import has_request_context, request
        if not has_request_context():
            return None
        token = (request.args.get(COVER_VERSION_ARG) or "").strip()
        if not token:
            return None
        expected = cover_version_token(book)
        if not expected or token != expected:
            return None
        return COVER_VERSIONED_CACHE_CONTROL
    except Exception:  # pragma: no cover - defensive; never fail a cover request
        return None


def apply_cover_cache_headers(response, book, canonical):
    """Stamp the immutable policy on a cover response when it is earned, and
    the revalidating default when it is not.

    The default is set EXPLICITLY rather than relied upon. ``send_file`` emits
    ``no-cache`` on its own, but the Google Drive branch builds a plain
    ``Response`` with no cache directives at all — which a browser is free to
    treat as heuristically fresh. "Everything that does not earn the long
    lifetime revalidates" is a claim this policy makes, so it has to be written
    down rather than inherited from whichever helper produced the response.
    """
    try:
        cache_control = cover_cache_control(book, canonical)
        if cache_control:
            response.headers["Cache-Control"] = cache_control
            # Explicit rather than inherited: the cover a user may see depends
            # on their session, so the browser's cache key must include it.
            response.vary.add("Cookie")
        elif not response.headers.get("Cache-Control"):
            response.headers["Cache-Control"] = "no-cache"
    except Exception:  # pragma: no cover - defensive; never fail a cover request
        pass
    return response


def send_cover_from_directory(directory, filename, book, canonical):
    """``send_from_directory`` for cover bytes, with the cache policy applied.

    ETag / Last-Modified / conditional-304 / Range handling is left to
    ``send_file`` untouched; this only decides how long the client may reuse the
    answer without asking again.
    """
    return apply_cover_cache_headers(send_from_directory(directory, filename),
                                     book, canonical)


def get_cover_on_failure():
    try:
        return send_from_directory(_STATIC_DIR, "generic_cover.svg")
    except PermissionError:
        log.error("No permission to access generic_cover.svg file.")
        abort(403)


def get_book_cover(book_id, resolution=None):
    # allow_show_hidden=True: covers must render for the current user's
    # OWN hidden books — they're shown in the /hidden/stored listing and
    # on the hidden book's detail page (#319 pushback @droM4X). Hidden
    # is a per-user listing exclusion, not an access revocation.
    #
    # A Global Library card is also allowed to render the book's GLOBAL cover
    # before the viewer adds that book to My Library.  The list serializer has
    # always emitted the global ``has_cover`` URL, but this resource lookup used
    # the membership-scoped default filter and quietly served generic_cover.svg
    # for non-members.  Keep the bypass tied to the same browse-global role as
    # the list/detail APIs; knowing a cover URL does not grant archive access.
    try:
        allow_show_global = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        allow_show_global = False
    book = calibre_db.get_filtered_book(
        book_id,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=allow_show_global,
        allow_public_shelf_books=True,
    )
    return get_book_cover_internal(book, resolution=resolution)


def get_book_cover_with_uuid(book_uuid, resolution=None):
    # Kobo cover delivery is part of the scoped sync set. Device-trailing
    # ownership/state endpoints use enforce_policy=False elsewhere.
    book = calibre_db.get_book_by_uuid_for_kobo(book_uuid, enforce_policy=True)
    if not book:
        return  # allows kobo.HandleCoverImageRequest to proxy request
    return get_book_cover_internal(book, resolution=resolution)


def get_book_cover_internal(book, resolution=None):
    """Serve book cover with improved thumbnail generation fallback.

    When a thumbnail is requested but missing, generate it synchronously
    instead of falling back to the original cover.jpg.
    """
    if book and book.has_cover:

        # Send the book cover thumbnail if it exists in cache
        if resolution:
            cache = fs.FileSystem()
            # Check for both webp and jpg thumbnails, generate missing ones
            thumbnails = get_book_cover_thumbnails_by_formats(
                book, resolution, ('webp', 'jpg')
            )
            webp_thumb = thumbnails.get('webp')
            jpg_thumb = thumbnails.get('jpg')

            # CWA #1339 (@Altycoder): treat content-stale thumbnails as
            # missing. The Thumbnail table keys on `entity_id = book.id`,
            # so when a library is wiped and re-ingested, the new books
            # collide with thumbnails from the previous content. Old
            # files exist on disk → the file-exists check passes → the
            # stale image is served. The numbered book detail page
            # uses the `og` resolution which has no Thumbnail rows and
            # falls through to disk cover.jpg, which is why "click into
            # a book" shows the right cover while the home grid (which
            # uses sm/md/lg srcset) shows the wrong one. By nulling
            # stale entries here we trigger the existing background
            # regenerate branch AND fall through to cover.jpg for the
            # current request — the user sees the right cover at once.
            def _stale(thumb, b):
                if not thumb or thumb.generated_at is None or b.last_modified is None:
                    return False
                try:
                    book_lm = b.last_modified
                    if book_lm.tzinfo is not None:
                        book_lm = book_lm.replace(tzinfo=None)
                    thumb_at = thumb.generated_at
                    if thumb_at.tzinfo is not None:
                        thumb_at = thumb_at.replace(tzinfo=None)
                    return book_lm > thumb_at
                except Exception:
                    return False

            if _stale(webp_thumb, book):
                webp_thumb = None
            if _stale(jpg_thumb, book):
                jpg_thumb = None

            # Check if files actually exist on disk
            webp_exists = webp_thumb and cache.get_cache_file_exists(webp_thumb.filename, CACHE_TYPE_THUMBNAILS)
            jpg_exists = jpg_thumb and cache.get_cache_file_exists(jpg_thumb.filename, CACHE_TYPE_THUMBNAILS)

            # Generate missing thumbnails on-demand (skip for Kobo requests to avoid delays)
            if not webp_exists or not jpg_exists:
                try:
                    from flask import has_request_context, request
                    is_kobo_request = (has_request_context() and
                                     request.path and
                                     '/kobo/' in request.path)

                    if not is_kobo_request and use_IM:
                        from .tasks.thumbnail import TaskGenerateCoverThumbnails
                        from .services.worker import WorkerThread
                        
                        # Queue thumbnail generation task if not already pending (prevents duplicate tasks)
                        if book.id not in _pending_thumbnail_books:
                            thumbnail_task = TaskGenerateCoverThumbnails(book_id=book.id)
                            try:
                                WorkerThread.add(None, thumbnail_task, hidden=True)
                                # CRITICAL: Only add to pending set AFTER successful queue
                                _pending_thumbnail_books.add(book.id)
                                log.debug(f'Queued background thumbnail generation for book {book.id}')
                            except Exception as queue_ex:
                                # If queueing fails, don't add to pending set
                                log.error(f'Failed to queue thumbnail task for book {book.id}: {queue_ex}')
                        
                        # Note: Thumbnails will be generated in background
                        # Current request will fall back to serving original cover.jpg
                except Exception as ex:
                    log.debug(f'Failed to prepare thumbnail generation for book {book.id}: {ex}')

            # Determine which thumbnail format to serve based on request context
            try:
                from flask import has_request_context, request
                # Kobo devices and OPDS clients get JPEG: the OPDS feed
                # declares image/jpeg, and e-reader OPDS clients cannot all
                # decode WebP (#2845).
                wants_jpeg = (has_request_context() and
                              request.path and
                              ('/kobo/' in request.path
                               or request.path.startswith('/opds/')))

                # Prefer jpg for Kobo and OPDS requests, webp for web requests
                if wants_jpeg:
                    thumbnail_to_serve = jpg_thumb if jpg_exists else (webp_thumb if webp_exists else None)
                else:
                    thumbnail_to_serve = webp_thumb if webp_exists else (jpg_thumb if jpg_exists else None)
            except Exception:
                # Fallback if we can't determine request context
                thumbnail_to_serve = webp_thumb if webp_exists else (jpg_thumb if jpg_exists else None)
            if thumbnail_to_serve:
                # Canonical only when BOTH formats are already on disk and both
                # carry a generation time.
                #
                # Both formats: when one is missing, generation was queued above
                # and the *other* format is being served as a stand-in — a web
                # request falls back to JPEG, a Kobo one to WebP. Minutes later
                # the same URL selects the preferred format instead, so pinning
                # the stand-in would freeze the wrong representation for a year.
                #
                # Both generated_at: a row with no generation time cannot be
                # compared against book.last_modified, so the staleness check
                # above cannot prove it belongs to the current cover (that is
                # exactly the CWA #1339 shape — a thumbnail left behind by a
                # previous book at the same id). Unprovable is not cacheable.
                canonical_thumbnail = bool(
                    webp_exists and jpg_exists
                    and getattr(webp_thumb, "generated_at", None) is not None
                    and getattr(jpg_thumb, "generated_at", None) is not None)
                return send_cover_from_directory(
                    cache.get_cache_file_dir(thumbnail_to_serve.filename, CACHE_TYPE_THUMBNAILS),
                    thumbnail_to_serve.filename, book, canonical=canonical_thumbnail)

        # Everything below serves the ORIGINAL cover.jpg. That is canonical only
        # when the URL asked for the original (``og`` -> COVER_THUMBNAIL_ORIGINAL
        # == 0, or no resolution at all). Reaching here WITH a resolution means
        # the thumbnail was missing or stale and generation was queued above —
        # the same URL will serve the real thumbnail shortly, so this response
        # must stay revalidating or the full-size stand-in gets pinned for a year.
        canonical = not resolution

        # Send the book cover from Google Drive if configured
        if config.config_use_google_drive:
            try:
                if not gd.is_gdrive_ready():
                    return get_cover_on_failure()
                cover_file = gd.get_cover_via_gdrive(book.path)
                if cover_file:
                    return apply_cover_cache_headers(
                        Response(cover_file, mimetype='image/jpeg'), book, canonical)
                else:
                    log.error('{}/cover.jpg not found on Google Drive'.format(book.path))
                    return get_cover_on_failure()
            except Exception as ex:
                log.error_or_exception(ex)
                return get_cover_on_failure()

        # Send the book cover from the Calibre directory
        else:
            cover_file_path = os.path.join(config.get_book_path(), book.path)
            if os.path.isfile(os.path.join(cover_file_path, "cover.jpg")):
                return send_cover_from_directory(cover_file_path, "cover.jpg", book, canonical)
            else:
                return get_cover_on_failure()
    else:
        return get_cover_on_failure()


def get_kobo_cover_source_path(book_uuid, resolution):
    """Resolve the on-disk JPEG path that would be served to Kobo for this
    book at the requested resolution — returned as (directory, filename,
    full_path) so callers can mtime it, read it, or send_from_directory it.

    Returns None when no usable JPEG exists yet (e.g. thumbnails not
    generated, cover.jpg missing, or Google Drive-backed library where
    we'd need to fetch via the GD API). Callers should fall back to
    helper.get_book_cover_with_uuid in that case.

    Used by the Kobo cover-padding wrapper so it can read source bytes
    directly without going through the Response wrapper that
    get_book_cover_internal returns.
    """
    # This is the zero-copy version of get_book_cover_with_uuid and therefore
    # has the same sync-set policy boundary.
    book = calibre_db.get_book_by_uuid_for_kobo(book_uuid, enforce_policy=True)
    if not book or not book.has_cover:
        return None
    if config.config_use_google_drive:
        # GD-backed libraries fetch via the API, which is opaque to the
        # padding service. Fall back to the unpadded path.
        return None

    cache = fs.FileSystem()
    if resolution:
        jpg_thumb = get_book_cover_thumbnail_by_format(book, resolution, 'jpg')
        if jpg_thumb and cache.get_cache_file_exists(jpg_thumb.filename, CACHE_TYPE_THUMBNAILS):
            directory = cache.get_cache_file_dir(jpg_thumb.filename, CACHE_TYPE_THUMBNAILS)
            full = os.path.join(directory, jpg_thumb.filename)
            return directory, jpg_thumb.filename, full

    cover_dir = os.path.join(config.get_book_path(), book.path)
    cover_full = os.path.join(cover_dir, "cover.jpg")
    if os.path.isfile(cover_full):
        return cover_dir, "cover.jpg", cover_full
    return None


def get_book_cover_thumbnail(book, resolution):
    if book and book.has_cover:
        return (ub.session
                .query(ub.Thumbnail)
                .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_COVER)
                .filter(ub.Thumbnail.entity_id == book.id)
                .filter(ub.Thumbnail.resolution == resolution)
                .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
                .first())


def get_book_cover_thumbnail_by_format(book, resolution, format):
    """Get thumbnail for specific book, resolution, and format (webp/jpg)"""
    if book and book.has_cover:
        return (ub.session
                .query(ub.Thumbnail)
                .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_COVER)
                .filter(ub.Thumbnail.entity_id == book.id)
                .filter(ub.Thumbnail.resolution == resolution)
                .filter(ub.Thumbnail.format == format)
                .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
                .first())


def get_book_cover_thumbnails_by_formats(book, resolution, formats):
    """Get the first non-expired cover thumbnail for each requested format."""
    if not book or not book.has_cover:
        return {}

    thumbnails = (ub.session
                  .query(ub.Thumbnail)
                  .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_COVER)
                  .filter(ub.Thumbnail.entity_id == book.id)
                  .filter(ub.Thumbnail.resolution == resolution)
                  .filter(ub.Thumbnail.format.in_(formats))
                  .filter(or_(ub.Thumbnail.expiration.is_(None),
                              ub.Thumbnail.expiration > datetime.now(timezone.utc)))
                  .order_by(ub.Thumbnail.format.asc(), ub.Thumbnail.id.asc())
                  .all())
    first_by_format = {}
    for thumbnail in thumbnails:
        first_by_format.setdefault(thumbnail.format, thumbnail)
    return first_by_format


def get_series_thumbnail_on_failure(series_id, resolution):
    book = (calibre_db.session
        .query(db.Books)
        .join(db.books_series_link)
        .join(db.Series)
        .filter(db.Series.id == series_id)
        .filter(db.Books.has_cover == 1)
        .filter(calibre_db.common_filters(allow_show_archived=True,
                                          allow_show_hidden=True))
        .first())
    return get_book_cover_internal(book, resolution=resolution)


def get_series_cover_thumbnail(series_id, resolution=None):
    return get_series_cover_internal(series_id, resolution)


def get_series_cover_internal(series_id, resolution=None):
    # Send the series thumbnail if it exists in cache
    if resolution:
        thumbnail = get_series_thumbnail(series_id, resolution)
        if thumbnail:
            cache = fs.FileSystem()
            if cache.get_cache_file_exists(thumbnail.filename, CACHE_TYPE_THUMBNAILS):
                return send_from_directory(cache.get_cache_file_dir(thumbnail.filename, CACHE_TYPE_THUMBNAILS),
                                           thumbnail.filename)

    return get_series_thumbnail_on_failure(series_id, resolution)


def get_series_thumbnail(series_id, resolution):
    return (ub.session
        .query(ub.Thumbnail)
        .filter(ub.Thumbnail.type == THUMBNAIL_TYPE_SERIES)
        .filter(ub.Thumbnail.entity_id == series_id)
        .filter(ub.Thumbnail.resolution == resolution)
        .filter(or_(ub.Thumbnail.expiration.is_(None), ub.Thumbnail.expiration > datetime.now(timezone.utc)))
        .first())


# saves book cover from url
def _get_cover_download_limit():
    default_mb = 15
    max_mb = default_mb
    try:
        cwa_db = CWA_DB()
        max_mb = int(cwa_db.cwa_settings.get("cover_download_max_mb", default_mb))
    except Exception:
        max_mb = default_mb

    env_override = os.getenv("CWA_COVER_DOWNLOAD_MAX_BYTES")
    if env_override and env_override.isdigit():
        max_bytes = int(env_override)
        return max_bytes, round(max_bytes / (1024 * 1024), 1)

    max_mb = max(1, min(200, max_mb))
    return max_mb * 1024 * 1024, max_mb


def _sniff_image_bytes(content) -> bool:
    """True when ``content`` starts with the magic bytes of a supported cover
    format (JPEG/PNG/WebP/BMP). Cheap guard for downloaded covers whose
    content-type header lies (fork #404)."""
    if not content or len(content) < 12:
        return False
    if content[:3] == b"\xff\xd8\xff":                      # JPEG
        return True
    if content[:8] == b"\x89PNG\r\n\x1a\n":                 # PNG
        return True
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":  # WebP
        return True
    if content[:2] == b"BM":                                 # BMP
        return True
    return False


def book_cover_is_locked(book_id) -> bool:
    """Honor the per-book BookCoverLock flag set from the focused
    cover-picker page (resolves janeczku/calibre-web#2165): when locked, any
    automated cover-write path — the metadata-fetch save in the editor and
    the ingest auto-metadata fetch (fork #404) — must skip the cover instead
    of silently overwriting a deliberately-chosen one."""
    try:
        record = ub.session.query(ub.BookCoverLock).filter_by(book_id=book_id).first()
    except Exception:  # pragma: no cover - defensive; missing migrations etc.
        return False
    return bool(record and record.locked)


def _addresses_of(host, port):
    try:
        return ", ".join(sorted({str(row[4][0]) for row in socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)}))
    except OSError:
        return "no address"


def save_cover_from_url(url, book_path, *, fetched=True):
    max_cover_bytes, max_cover_mb = _get_cover_download_limit()
    img = None
    download_start = time.monotonic()
    log.debug("Cover fetch start: url=%s", url)
    try:
        # Redirects are followed: cover CDNs redirect as a matter of course
        # (covers.openlibrary.org 302s every image to archive.org). The
        # advocate path stays SSRF-safe under redirects because validation
        # happens per-connection in ValidatingPoolManager — every hop's
        # target is re-validated, not just the first URL (fork #404).
        # Identify the software on the download too: hosts like Wikimedia
        # answer 403 to the bare python-requests agent, and the validator
        # probe already sends these — the two must agree or a link that
        # previewed fine fails on apply.
        headers = cover_fetch_headers()
        if cli_param.allow_localhost:
            img = requests.get(url, timeout=(10, 30), allow_redirects=True, stream=True, headers=headers)
        elif use_advocate:
            img = cw_advocate.get(url, timeout=(10, 30), allow_redirects=True, stream=True, headers=headers)
        else:
            log.error("python module advocate is not installed but is needed")
            return False, _("Python module 'advocate' is not installed but is needed for cover uploads")
        img.raise_for_status()
        if img.status_code != 200:
            # raise_for_status passes 3xx: a redirect that wasn't followed
            # (e.g. redirect loop cut off) must not have its stub body saved
            # as the cover — that destroys the existing one. Fork #404.
            log.error("Cover download refused: HTTP %s url=%s location=%s",
                      img.status_code, url, img.headers.get("location"))
            return False, _("Error Downloading Cover")

        content_length = img.headers.get("content-length")
        if content_length and content_length.isdigit() and int(content_length) > max_cover_bytes:
            return False, _("Cover image exceeds maximum size of %(size)s MB", size=max_cover_mb)

        content = bytearray()
        for chunk in img.iter_content(chunk_size=8192):
            if not chunk:
                continue
            content.extend(chunk)
            if len(content) > max_cover_bytes:
                return False, _("Cover image exceeds maximum size of %(size)s MB", size=max_cover_mb)
        img._content = bytes(content)
        if not _sniff_image_bytes(img._content):
            # A correct content-type header is no guarantee of an image body
            # (error pages and stubs are served as image/jpeg in the wild),
            # and the JPEG fast path below save_cover skips ImageMagick — a
            # junk body would overwrite a real cover. Fork #404.
            log.error("Cover download refused: body is not an image (url=%s, content-type=%s, bytes=%s)",
                      url, img.headers.get("content-type"), len(img._content))
            return False, _("Cover-file is not a valid image file, or could not be stored")
        log.info("Cover download ok: url=%s status=%s content-type=%s bytes=%s elapsed=%.3fs",
                 url, getattr(img, "status_code", "?"),
                 img.headers.get("content-type"), len(img._content),
                 time.monotonic() - download_start)
        return save_cover(img, book_path, fetched=fetched)
    except (socket.gaierror,
            requests.exceptions.HTTPError,
            requests.exceptions.InvalidURL,
            requests.exceptions.ConnectionError,
            requests.exceptions.Timeout,
            requests.exceptions.TooManyRedirects) as ex:
        # "Invalid host" can be the result of a redirect response
        log.error(u'Cover Download Error %s', ex)
        return False, _("Error Downloading Cover")
    except MissingDelegateError as ex:
        log.info(u'File Format Error %s', ex)
        return False, _("Cover Format Error")
    except UnacceptableAddressException as ex:
        # The connection that was refused, which after a redirect isn't the link's own site.
        refused = ex.args[0] if ex.args and isinstance(ex.args[0], tuple) else (urlparse(url).hostname, 443)
        host = str(refused[0])
        log.error("Cover not fetched: this server finds %s at %s. Only public IPv4 addresses are allowed. "
                  "A DNS filter that blocks the site, or a network with only IPv6, looks like this too.",
                  host, _addresses_of(*refused[:2]))
        return False, _("The cover was not saved: this server finds %(host)s at an address it may not fetch from, "
                        "such as one on your local network. A DNS filter can cause this. The log has the address.",
                        host=host)
    finally:
        try:
            if img is not None:
                img.close()
        except Exception:
            pass


class StagedCoverWrite:
    """A validated sibling file that does not touch the live cover until publish.

    The metadata owner calls :meth:`publish` only after its transaction commits
    and attempts :meth:`discard` on ordinary rollback/error paths. Local stages
    are siblings so ``os.replace`` is an atomic same-filesystem rename and the
    previous cover remains intact until it succeeds. Startup scavenging logs
    and removes stages left by process death; it never guesses whether to
    publish them because the metadata commit may or may not have landed.
    """

    def __init__(self, staged_path, target_path):
        self.staged_path = staged_path
        self.target_path = target_path
        self._published = False

    def publish(self):
        if self._published:
            return True, None
        try:
            os.replace(self.staged_path, self.target_path)
            self._published = True
            _forget_cover_stage(self.staged_path)
        except (IOError, OSError) as ex:
            log.error(
                "Publishing staged cover failed target=%s: %s: %s",
                self.target_path,
                type(ex).__name__,
                ex,
            )
            return False, str(ex)

        # The rename is already complete.  Directory fsync is best-effort on
        # filesystems that support it; network shares commonly reject it even
        # though their atomic rename succeeded.
        try:
            directory_fd = os.open(os.path.dirname(self.target_path), os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as ex:
            log.warning("Could not fsync published cover directory: %s", ex)
        return True, None

    def discard(self):
        if self._published:
            return True, None
        if not os.path.exists(self.staged_path):
            _forget_cover_stage(self.staged_path)
            return True, None
        try:
            os.remove(self.staged_path)
            _forget_cover_stage(self.staged_path)
            return True, None
        except OSError as ex:
            log.error("Removing staged cover %s failed: %s", self.staged_path, ex)
            return False, str(ex)


class InPlaceStagedCoverWrite(StagedCoverWrite):
    """A validated stage elsewhere, published by rewriting the live cover in place.

    Used only when the book folder refuses new entries (a folder owned by
    another uid on a network share is the measured case) but the existing
    ``cover.jpg`` itself is writable. Overwriting an existing file needs no
    directory permission, which is exactly what the pre-#2127 store relied on.
    The rewrite is not an atomic rename: a crash between truncate and fsync
    leaves a torn cover, which the next successful save repairs. That is the
    trade for not refusing the user's cover outright; the honest alternative
    (a permission error) is still what they get when no writable cover exists.
    """

    def publish(self):
        if self._published:
            return True, None
        try:
            with open(self.staged_path, "rb") as staged_file:
                content = staged_file.read()
            # No O_CREAT: creating the file would need the directory permission
            # this path exists to do without, and it must fail loudly instead.
            fd = os.open(
                self.target_path,
                os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
            )
            try:
                _write_all(fd, content)
                os.fsync(fd)
            finally:
                os.close(fd)
            self._published = True
        except (IOError, OSError) as ex:
            log.error(
                "Publishing cover in place failed target=%s: %s: %s",
                self.target_path,
                type(ex).__name__,
                ex,
            )
            return False, str(ex)
        try:
            os.remove(self.staged_path)
            _forget_cover_stage(self.staged_path)
        except OSError as ex:
            log.warning("Could not remove published cover stage %s: %s", self.staged_path, ex)
        return True, None


class GDriveStagedCoverWrite(StagedCoverWrite):
    """Locally validated cover bytes awaiting a post-commit Drive upload."""

    def __init__(self, staged_path, drive, parent_id, existing_file=None):
        super().__init__(staged_path, "Google Drive cover.jpg")
        self.drive = drive
        self.parent_id = parent_id
        self.existing_file = existing_file

    def publish(self):
        if self._published:
            return True, None
        drive_file = self.existing_file
        try:
            if drive_file is None:
                drive_file = self.drive.CreateFile({
                    "title": "cover.jpg",
                    "parents": [{"kind": "drive#fileLink", "id": self.parent_id}],
                })
            drive_file.SetContentFile(self.staged_path)
            drive_file.Upload()
            self._published = True
            self.existing_file = drive_file
        except Exception as ex:
            log.error(
                "Publishing staged Google Drive cover failed: %s: %s",
                type(ex).__name__,
                ex,
            )
            return False, str(ex)

        try:
            os.remove(self.staged_path)
            _forget_cover_stage(self.staged_path)
        except OSError as ex:
            # Remote publication has committed. Local cleanup cannot roll it
            # back and is left to the startup scavenger.
            log.warning("Could not remove published Google Drive cover stage %s: %s",
                        self.staged_path, ex)
        return True, None


def _write_all(fd, content):
    """Write every byte or raise; ``os.write`` is allowed to short-write."""
    remaining = memoryview(content)
    while remaining:
        written = os.write(fd, remaining)
        if not written:
            raise OSError("short write while staging cover")
        remaining = remaining[written:]


def _write_stream(fd, stream):
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            break
        _write_all(fd, chunk)


class CoverTooSmall(str):
    """A width refusal lets import try the next provider's cover."""


def _validate_and_normalize_staged_cover(staged_path, fetched):
    """Decode accepted image bytes and normalize non-JPEG stages to JPEG."""
    with PILImage.open(staged_path) as decoded:
        image_format = decoded.format
        width, height = decoded.size
        validate_cover_dimensions(width, height)
        decoded.load()
        if image_format not in {"JPEG", "PNG", "WEBP", "BMP"} or width < 1 or height < 1:
            raise ValueError("staged cover is not a supported decodable image")
        stretch = getattr(config, "config_cover_stretch", False)
        minimum = getattr(config, "config_cover_min_width", 0) if fetched else 0
        if (stretch or minimum) and decoded.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
        if width < minimum:
            return CoverTooSmall(_("Cover must be at least %(width)s pixels wide.", width=minimum))
        if stretch and abs(3 * width - 2 * height) * 100 <= 2 * height:
            return
        if not stretch and image_format == "JPEG":
            return
        if stretch:
            decoded = ImageOps.exif_transpose(decoded)
        # Work from the decoded pixels, not the declared MIME type. Flatten
        # transparency onto white because JPEG has no alpha channel.
        if decoded.mode in ("RGBA", "LA") or "transparency" in decoded.info:
            rgba = decoded.convert("RGBA")
            normalized = PILImage.new("RGB", rgba.size, "white")
            normalized.paste(rgba, mask=rgba.getchannel("A"))
        elif stretch and decoded.mode in ("RGB", "L", "CMYK"):
            normalized = decoded
        else:
            normalized = decoded.convert("RGB")
        options = {}
        if stretch:
            width = min(width, 1000)
            normalized = normalized.resize((width, round(width * 1.5)), PILImage.Resampling.LANCZOS)
            options = dict(quality=95, icc_profile=decoded.info.get("icc_profile"))

    with open(staged_path, "wb") as staged_file:
        normalized.save(staged_file, format="JPEG", **options)
        staged_file.flush()
        os.fsync(staged_file.fileno())
    with PILImage.open(staged_path) as verified:
        if verified.format != "JPEG":
            raise ValueError("normalized cover is not JPEG")
        verified.load()


class _CoverNotDecodable(Exception):
    """The staged bytes are not an image we accept (wraps the decoder error)."""


def _describe_owner(path):
    try:
        return os.stat(path).st_uid
    except OSError:
        return "?"


def _server_uid():
    return os.geteuid() if hasattr(os, "geteuid") else "?"


def _cover_stage_registry_dir():
    return os.path.join(constants.CONFIG_DIR, "cover-stages")


def _cover_stage_marker(staged_path):
    digest = hashlib.sha256(
        os.path.abspath(staged_path).encode("utf-8", "surrogateescape")).hexdigest()
    return os.path.join(_cover_stage_registry_dir(), digest + ".pending")


def _is_cover_stage_name(filename):
    global_stage = filename.startswith(".cover.jpg.cwng-") and filename.endswith(".stage")
    personal_stage = re.fullmatch(r"\.\d+(?:-\d+)?\.jpg\.cwng-.+\.stage", filename) is not None
    return global_stage or personal_stage


def _create_cover_stage(directory, prefix):
    """Create a stage file whose path is registered before the file exists.

    The registry under CONFIG_DIR is what lets startup find the stages a dead
    process left without walking the whole library (#2509: a 36-minute walk of
    a 129,000-book library before the web server could listen). The marker is
    written first, so a crash between the two steps leaves a marker naming a
    file that does not exist, which the scavenger simply drops.
    """
    staged_path = os.path.join(directory, "{}{}.stage".format(prefix, uuid4().hex))
    marker = _cover_stage_marker(staged_path)
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8", errors="surrogateescape") as marker_file:
            marker_file.write(staged_path)
            marker_file.flush()
            os.fsync(marker_file.fileno())
    except OSError as ex:
        # An unwritable registry must not cost the user their cover; the
        # stage is then only found by a full sweep.
        log.error("Could not register cover stage %s: %s", staged_path, ex)
    flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(staged_path, flags, 0o600)
    except BaseException:
        _forget_cover_stage(staged_path)
        raise
    return fd, staged_path


def _forget_cover_stage(staged_path):
    """Drop the registry marker once the stage has been published or removed."""
    try:
        os.remove(_cover_stage_marker(staged_path))
    except FileNotFoundError:
        pass
    except OSError as ex:
        log.warning("Could not drop cover stage marker for %s: %s", staged_path, ex)


def _open_cover_stage(filepath, saved_filename):
    """Create the stage file, beside the target when the folder allows it.

    Returns ``(fd, staged_path, in_place)``. ``in_place`` is True when the book
    folder refused a new entry and the existing target is writable, in which
    case the stage lives in the temp directory (where the startup scavenger
    already looks) and publication rewrites the target in place. A folder that
    refuses new entries with no writable target is a real permission failure
    and the PermissionError is re-raised for the caller to report as such.
    """
    prefix = ".{}.cwng-".format(saved_filename)
    target = os.path.join(filepath, saved_filename)
    try:
        fd, staged_path = _create_cover_stage(filepath, prefix)
        return fd, staged_path, False
    except PermissionError as ex:
        # A symlinked target is never rewritten in place: the rename path
        # replaced the link itself, and following it here would write through
        # to wherever the link points.
        if os.path.islink(target) or not (os.path.isfile(target) and os.access(target, os.W_OK)):
            raise
        log.warning(
            "Book folder %s refuses new entries (owner uid %s, server uid %s): %s. "
            "Replacing the existing cover in place instead of by atomic rename. "
            "Give the folder the server's uid to restore the atomic path.",
            filepath, _describe_owner(filepath), _server_uid(), ex,
        )
    fd, staged_path = _create_cover_stage(get_temp_dir(), prefix)
    return fd, staged_path, True


def save_cover_from_filestorage(filepath, saved_filename, img, handle_factory=None, *, fetched=False):
    """Write and validate a temporary sibling, returning a publish handle.

    Despite the historical name, this function deliberately does not replace
    ``saved_filename``.  It is the single storage primitive used by every cover
    surface; callers own the surrounding metadata transaction.

    The failure message distinguishes bytes that are not an image from bytes
    that could not be stored: a permission problem on the book folder is
    reported as one, with the folder and the uids involved, never as a bad
    image (measured on a household library, 2026-09-10).
    """
    if not os.path.exists(filepath):
        try:
            os.makedirs(filepath)
        except OSError as e:
            log.error("Failed to create cover path %s: %s", filepath, e)
            return False, _("Failed to create path for cover")
    target = os.path.join(filepath, saved_filename)
    staged_path = None
    fd = None
    in_place = False
    try:
        fd, staged_path, in_place = _open_cover_stage(filepath, saved_filename)
        if hasattr(os, "fchmod"):
            try:
                staged_mode = os.stat(target).st_mode & 0o777
            except OSError:
                staged_mode = 0o644
            os.fchmod(fd, staged_mode)
        if isinstance(img, requests.Response):
            content_len = len(img.content) if img.content is not None else 0
            ct = img.headers.get("content-type") if hasattr(img, "headers") else None
            if content_len == 0:
                log.error("Cover save aborted: empty response body (url=%s, content-type=%s, http=%s)",
                          getattr(getattr(img, "request", None), "url", "?"), ct,
                          getattr(img, "status_code", "?"))
                raise _CoverNotDecodable("empty response body")
            _write_all(fd, img.content)
            os.fsync(fd)
        else:
            if hasattr(img, "metadata"):
                os.close(fd)
                fd = None
                img.save(filename=staged_path)
                img.close()
            elif hasattr(img, "stream"):
                _write_stream(fd, img.stream)
                os.fsync(fd)
            else:
                os.close(fd)
                fd = None
                img.save(staged_path)

        if fd is not None:
            os.close(fd)
            fd = None
        else:
            # Windows needs a writable descriptor to flush, and a text-mode
            # open can strip a trailing EOF byte from the image.
            sync_mode = os.O_RDWR | os.O_BINARY if os.name == "nt" else os.O_RDONLY
            sync_fd = os.open(staged_path, sync_mode)
            try:
                os.fsync(sync_fd)
            finally:
                os.close(sync_fd)
        try:
            message = _validate_and_normalize_staged_cover(staged_path, fetched)
        except (ValueError, OSError) as decode_error:
            # PIL raises OSError subclasses (UnidentifiedImageError, truncated
            # data) for bad bytes; that is an image problem, not a storage one.
            raise _CoverNotDecodable(decode_error)
        if not message:
            if handle_factory is not None:
                return handle_factory(staged_path), None
            if in_place:
                return InPlaceStagedCoverWrite(staged_path, target), None
            return StagedCoverWrite(staged_path, target), None
    except _CoverNotDecodable as e:
        log.error("Cover rejected target=%s: not a decodable image: %s", target, e)
        message = _("Cover-file is not a valid image file, or could not be stored")
    except PermissionError as e:
        log.error(
            "Cover storage refused target=%s: %s (folder %s owner uid %s, server uid %s). "
            "The server cannot create files in this book folder; give the folder the "
            "server's uid or make it group-writable.",
            target, e, filepath, _describe_owner(filepath), _server_uid(),
        )
        message = _(
            "Cover could not be stored: the server has no permission to write into "
            "the book folder %(folder)s (folder owner uid %(owner)s, server uid %(uid)s).",
            folder=filepath, owner=_describe_owner(filepath), uid=_server_uid(),
        )
    except (IOError, OSError) as e:
        log.error("Cover staging failed target=%s: %s: %s", target, type(e).__name__, e)
        message = _("Cover could not be stored: %(reason)s", reason=str(e))
    except Exception as e:
        log.error("Cover staging failed (unexpected) target=%s: %s: %s", target, type(e).__name__, e)
        message = _("Cover-file is not a valid image file, or could not be stored")
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    if staged_path:
        try:
            os.remove(staged_path)
        except FileNotFoundError:
            _forget_cover_stage(staged_path)
        except OSError:
            pass
        else:
            _forget_cover_stage(staged_path)
    return None, message


# saves book cover to gdrive or locally
def save_cover(img, book_path, *, fetched=False):
    if config.config_use_google_drive:
        def create_drive_handle(staged_path):
            drive, parent_id, existing_file = gd.prepareCoverUpload(book_path)
            return GDriveStagedCoverWrite(staged_path, drive, parent_id, existing_file)

        return save_cover_from_filestorage(
            get_temp_dir(),
            "cover.jpg",
            img,
            handle_factory=create_drive_handle, fetched=fetched,
        )

    return save_cover_from_filestorage(
        os.path.join(config.get_book_path(), book_path), "cover.jpg", img, fetched=fetched
    )


def scavenge_staged_cover_files():
    """Log and remove orphan cover stages without attempting publication.

    Only registered stages are visited (see ``_create_cover_stage``), so the
    cost is the number of interrupted writes, not the size of the library.
    This runs before the web server listens; it must never walk the library.
    """
    registry = _cover_stage_registry_dir()
    try:
        names = os.listdir(registry)
    except FileNotFoundError:
        return 0
    except OSError as ex:
        log.error("Could not read cover stage registry %s: %s", registry, ex)
        return 0

    removed = 0
    for name in names:
        if not name.endswith(".pending"):
            continue
        marker = os.path.join(registry, name)
        try:
            with open(marker, encoding="utf-8", errors="surrogateescape") as marker_file:
                staged_path = marker_file.read()
        except OSError as ex:
            log.error("Could not read cover stage marker %s: %s", marker, ex)
            continue
        # A torn or foreign marker never names anything but a cover stage.
        if (staged_path and _is_cover_stage_name(os.path.basename(staged_path))
                and os.path.lexists(staged_path)):
            log.warning(
                "Removing orphan cover stage after interrupted update; metadata may "
                "already reference an unpublished cover: %s",
                staged_path,
            )
            try:
                os.remove(staged_path)
                removed += 1
            except OSError as ex:
                log.error("Could not remove orphan cover stage %s: %s", staged_path, ex)
                continue
        try:
            os.remove(marker)
        except OSError as ex:
            log.warning("Could not drop cover stage marker %s: %s", marker, ex)
    return removed


_LEGACY_STAGE_SWEEP_FLAG = ".legacy-sweep-done"


def sweep_unregistered_cover_stages(started_before):
    """Remove stages written before the registry existed; runs once per install.

    Earlier versions found orphan stages by walking the library at every
    startup. Stages such a version left behind have no marker, so one full walk
    is still owed -- in the background, never before the server listens. A
    stage that is registered, or newer than ``started_before``, may belong to a
    live write and is left alone.
    """
    registry = _cover_stage_registry_dir()
    flag = os.path.join(registry, _LEGACY_STAGE_SWEEP_FLAG)
    if os.path.exists(flag):
        return 0
    roots = []
    personal_cover_root = os.path.join(constants.CONFIG_DIR, "user-covers")
    for root in (config.get_book_path(), get_temp_dir(), personal_cover_root):
        if root and os.path.isdir(root) and root not in roots:
            roots.append(root)

    began = time.monotonic()
    log.info("Sweeping %s for cover stages left by an earlier version", ", ".join(roots))
    removed = 0
    for root in roots:
        for directory, _subdirs, filenames in os.walk(root):
            for filename in filenames:
                if not _is_cover_stage_name(filename):
                    continue
                staged_path = os.path.join(directory, filename)
                try:
                    if os.path.exists(_cover_stage_marker(staged_path)):
                        continue
                    if os.lstat(staged_path).st_mtime >= started_before:
                        continue
                    os.remove(staged_path)
                except FileNotFoundError:
                    continue
                except OSError as ex:
                    log.error("Could not remove orphan cover stage %s: %s", staged_path, ex)
                    continue
                removed += 1
                log.warning(
                    "Removing orphan cover stage after interrupted update; metadata may "
                    "already reference an unpublished cover: %s",
                    staged_path,
                )
    try:
        os.makedirs(registry, exist_ok=True)
        with open(flag, "w", encoding="utf-8") as flag_file:
            flag_file.write(datetime.now(timezone.utc).isoformat())
    except OSError as ex:
        log.error("Could not record the cover stage sweep: %s", ex)
    log.info("Cover stage sweep finished in %.1fs; removed %d", time.monotonic() - began, removed)
    return removed


def start_legacy_cover_stage_sweep():
    """Run the one-time legacy sweep on a daemon thread, off the startup path."""
    if os.path.exists(os.path.join(_cover_stage_registry_dir(), _LEGACY_STAGE_SWEEP_FLAG)):
        return None
    started_before = time.time()

    def run():
        try:
            sweep_unregistered_cover_stages(started_before)
        except Exception as ex:
            log.error("Cover stage sweep failed: %s", ex)

    worker = threading.Thread(target=run, name="cover-stage-sweep", daemon=True)
    worker.start()
    return worker


def trigger_thumbnail_generation_for_book(book_id):
    """Trigger thumbnail generation for a book after cover changes."""
    try:
        from .tasks.thumbnail import TaskGenerateCoverThumbnails

        if use_IM:
            # Skip if already pending (prevents duplicate tasks)
            if book_id not in _pending_thumbnail_books:
                # Queue thumbnail generation task
                thumbnail_task = TaskGenerateCoverThumbnails(book_id=book_id, task_message="Generating thumbnails after cover update")
                try:
                    WorkerThread.add(current_user.name, thumbnail_task, hidden=True)
                    # CRITICAL: Only add to pending set AFTER successful queue
                    # Task's finally block will discard when complete
                    _pending_thumbnail_books.add(book_id)
                    log.debug(f'Queued thumbnail generation for book {book_id}')
                except Exception as queue_ex:
                    log.error(f'Failed to queue thumbnail task for book {book_id}: {queue_ex}')
                    # If queueing fails, don't add to pending set
    except Exception as ex:
        log.error(f'Failed to prepare thumbnail generation for book {book_id}: {ex}')


def save_cover_with_thumbnail_update(img, book_path, book_id=None):
    """Compatibility wrapper: stage only; transaction owners publish/cache."""
    return save_cover(img, book_path)


def _stage_kobo_download(source_path, expected_identity, stage):
    """Carry proof through a metadata or cover rewrite of the same open source."""
    if not expected_identity:
        return stage(source_path), None

    from .services.kobo_place_gate import _readable_kepub_identity, opened_kepub_identity
    with open(source_path, "rb") as source:
        before = opened_kepub_identity(source)
        result = stage(source)
        if result is None:
            return None, expected_identity
        if before != expected_identity or before != opened_kepub_identity(source):
            return result, None

    directory, stem = result
    return result, _readable_kepub_identity(os.path.join(directory, stem + ".kepub"))


def _crosspoint_copy_identity(book, data, personal_override):
    """Everything that changes the EPUB a CrossPoint reader is sent, or None
    where the library file is not on this machine to look at."""
    from .services import user_cover
    if config.config_use_google_drive:
        return None
    try:
        info = os.stat(os.path.join(config.get_book_path(), book.path, data.name + ".epub"))
    except OSError:
        return None
    return (book.id, info.st_mtime_ns, info.st_size, str(book.last_modified),
            bool(config.config_binariesdir and config.config_embed_metadata),
            user_cover.version_token(personal_override) if personal_override is not None else None)


def do_download_file(book, book_format, client, data, headers, cover_user_id=None, *,
                     kobo_delivery_identity=None):
    # Fork issue #103 / mirrors janeczku/calibre-web#3274. Validate inputs so a
    # malformed call (None book_format, or a Data row with a NULL `name` because
    # the calibre.db is anomalous) surfaces as a clean 400 with a diagnostic log
    # line instead of a 500 from `None + "."` deeper inside this function.
    # Both `data.name` (book_name) and `book_format` are concatenated into a
    # filename in five places below; one None propagates everywhere.
    if not data or not getattr(data, 'name', None):
        log.error(
            "do_download_file: Data row has no usable name "
            "(book_id=%s, format=%s) — calibre.db `data` row is missing "
            "the `name` column. Aborting 400.",
            getattr(book, 'id', '?'), book_format,
        )
        abort(400)
    if not isinstance(book_format, str) or not book_format:
        log.error(
            "do_download_file: book_format is not a non-empty string "
            "(book_id=%s, got=%r). Aborting 400.",
            getattr(book, 'id', '?'), book_format,
        )
        abort(400)

    book_name = data.name
    download_name = filename = None
    metadata_was_embedded = False
    personal_override = None
    if cover_user_id is None and has_request_context():
        try:
            if current_user.is_authenticated and not current_user.is_anonymous:
                cover_user_id = int(current_user.id)
        except (AttributeError, TypeError, ValueError):
            cover_user_id = None
    if cover_user_id is not None and book_format.lower() in ("epub", "kepub"):
        try:
            from .services import user_cover
            personal_override = user_cover.override_for_user(cover_user_id, book.id)
        except Exception as ex:
            log.warning("Could not resolve personal cover for download: %s", ex)

    small_copy = small_identity = None
    if client == "crosspoint" and book_format.lower() == "epub":
        small_identity = _crosspoint_copy_identity(book, data, personal_override)
        small_copy = small_screen_epub.cached_copy(small_identity) if small_identity else None

    if small_copy is not None:
        filename, download_name = small_copy
    elif config.config_use_google_drive:
        # startTime = time.time()
        df = gd.getFileFromEbooksFolder(book.path, data.name + "." + book_format)
        # log.debug('%s', time.time() - startTime)
        if df:
            if config.config_embed_metadata and (
                 (book_format == "kepub" and config.config_kepubifypath) or
                 (book_format != "kepub" and config.config_binariesdir)):
                output_path = os.path.join(config.config_calibre_dir, book.path)
                if not os.path.exists(output_path):
                    os.makedirs(output_path)
                output = os.path.join(config.config_calibre_dir, book.path, book_name + "." + book_format)
                gd.downloadFile(book.path, book_name + "." + book_format, output)
                if book_format == "kepub" and config.config_kepubifypath:
                    try:
                        filename, download_name = do_kepubify_metadata_replace(book, output)
                        metadata_was_embedded = True
                    except Exception as e:
                        log.error_or_exception(f"Failed to kepubify metadata for book {book.id}: {e}")
                        filename = os.path.dirname(output)
                        download_name = os.path.splitext(os.path.basename(output))[0]
                elif book_format != "kepub" and config.config_binariesdir:
                    filename, download_name = do_calibre_export(book.id, book_format)
                    metadata_was_embedded = True
                    if not filename or not download_name:
                        # Embed failed or timed out — serve the staged original instead of a 500
                        filename = os.path.dirname(output)
                        download_name = os.path.splitext(os.path.basename(output))[0]
                        metadata_was_embedded = False
            elif personal_override is not None:
                filename = get_temp_dir()
                os.makedirs(filename, exist_ok=True)
                download_name = str(uuid4())
                gd.downloadFile(
                    book.path,
                    book_name + "." + book_format,
                    os.path.join(filename, download_name + "." + book_format),
                )
            else:
                return gd.do_gdrive_download(df, headers)
        else:
            abort(404)
    else:
        filename = os.path.join(config.get_book_path(), book.path)
        if not os.path.isfile(os.path.join(filename, book_name + "." + book_format)):
            # ToDo: improve error handling
            log.error('File not found: %s', os.path.join(filename, book_name + "." + book_format))

        if client == "kobo" and book_format == "kepub":
            headers["Content-Disposition"] = headers["Content-Disposition"].replace(".kepub", ".kepub.epub")

        if book_format == "kepub" and config.config_kepubifypath and config.config_embed_metadata:
            try:
                (filename, download_name), kobo_delivery_identity = _stage_kobo_download(
                    os.path.join(filename, book_name + ".kepub"), kobo_delivery_identity,
                    partial(do_kepubify_metadata_replace, book),
                )
                metadata_was_embedded = True
            except Exception as e:
                log.error_or_exception(f"Failed to kepubify metadata for book {book.id}: {e}")
                filename = os.path.join(config.get_book_path(), book.path)
                download_name = book_name
        elif book_format != "kepub" and config.config_binariesdir and config.config_embed_metadata:
            filename, download_name = do_calibre_export(book.id, book_format)
            metadata_was_embedded = True
            if not filename or not download_name:
                # Embed failed or timed out — serve the original library file instead of a 500
                filename = os.path.join(config.get_book_path(), book.path)
                download_name = book_name
                metadata_was_embedded = False

            # Keep Calibre's unique staging name. Renaming every export to
            # the shared library basename lets concurrent downloads overwrite
            # and unlink one another. Checksum registration receives the client
            # filename separately below.
        else:
            download_name = book_name

    if personal_override is not None and small_copy is None and filename and download_name:
        source_path = os.path.join(filename, download_name + "." + book_format)
        try:
            from .services import user_cover
            personal_copy, kobo_delivery_identity = _stage_kobo_download(
                source_path, kobo_delivery_identity,
                partial(user_cover.materialize_delivery_copy, cover_user_id, book.id,
                        book_format=book_format),
            )
            if personal_copy is not None:
                if filename == get_temp_dir():
                    try:
                        os.remove(source_path)
                    except OSError as ex:
                        log.warning("Could not remove intermediate delivery copy %s: %s",
                                    source_path, ex)
                filename, download_name = personal_copy
        except Exception as ex:
            log.warning("Could not prepare personal-cover download: %s", ex)

    # Without a finished copy, a request for the rest of a file continues a
    # download that began with the original, so it gets the original's rest.
    if (small_identity and small_copy is None and filename and download_name
            and not (has_request_context() and request.headers.get("Range"))):
        source_path = os.path.join(filename, download_name + "." + book_format)
        small_copy = small_screen_epub.prepare_copy(source_path, small_identity)
        if small_copy is not None:
            if filename == get_temp_dir():
                try:
                    os.remove(source_path)
                except OSError as ex:
                    log.warning("Could not remove intermediate delivery copy %s: %s", source_path, ex)
            filename, download_name = small_copy

    # Calculate and store the checksum of the file we actually serve, so
    # KOReader progress sync can map this device's file back to the book.
    #
    # This runs for EVERY served file — whether or not metadata was embedded.
    # Registering only metadata-embedded exports orphaned any device that
    # downloaded a raw copy (embedding disabled, format without an embed
    # step, or an export that failed and fell back to the original): its
    # file checksum never mapped to a book_id, so its reading position never
    # converged with other devices' (#633). The served file — embedded or
    # raw — is exactly what KOReader hashes, so hashing it here is correct
    # either way.
    #
    # Still gated on is_koreader_sync_enabled(): without sync the
    # book_format_checksums table is never created, and writes raise
    # "no such table" errors on every save (upstream CWA #1183).
    if filename and download_name:
        try:
            from .progress_syncing import calculate_and_store_checksum
            from .progress_syncing.settings import is_koreader_sync_enabled

            if is_koreader_sync_enabled():
                # The exact file handed to the client (send_from_directory
                # below serves filename/download_name.book_format).
                exported_file = os.path.join(filename, download_name + "." + book_format)

                if os.path.exists(exported_file):
                    calculate_and_store_checksum(
                        book_id=book.id,
                        book_format=book_format,
                        file_path=exported_file,
                        filename_for_matching=parse_options_header(
                            headers.get("Content-Disposition", "")
                        )[1].get("filename", book_name + "." + book_format),
                    )
        except Exception as e:
            checksum_source = "embedded" if metadata_was_embedded else "original"
            log.error(
                "Failed to calculate/store checksum for book %s from %s file: %s",
                book.id,
                checksum_source,
                e,
            )
            # Don't fail the download if checksum calculation fails

    # Clean up staged copies in /tmp/calibre_web after the response is sent
    # (kepubify / calibre-export branches) so the temp dir does not grow unbounded.
    # A bulk OPDS or Kobo sync can otherwise fill the host filesystem in minutes;
    # comic formats (CBZ/CBR) amplify the effect since each staged file can run
    # to hundreds of MB or several GB. Once full, downloads silently 404 and a
    # container restart does not recover the space.
    if filename == get_temp_dir():
        _tmp_path = os.path.join(filename, download_name + "." + book_format)
        @after_this_request
        def _cleanup_staged_download(resp):
            try:
                os.remove(_tmp_path)
            except OSError as ex:
                log.warning('Failed to remove staged download %s: %s', _tmp_path, ex)
            return resp
    response = make_response(send_from_directory(filename, download_name + "." + book_format))
    response.kobo_delivery_identity = kobo_delivery_identity
    # ToDo Check headers parameter
    for element in headers:
        response.headers[element[0]] = element[1]
    return response


def do_kepubify_metadata_replace(book, source_file):
    custom_columns = (calibre_db.session.query(db.CustomColumns)
                      .filter(db.CustomColumns.mark_for_delete == 0)
                      .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions))
                      .order_by(db.CustomColumns.label).all())

    tree, cf_name = get_content_opf(source_file)
    package = create_new_metadata_backup(book, custom_columns, current_user.locale, _("Cover"), lang_type=2)
    content = merge_kepub_metadata(tree, package)
    tmp_dir = get_temp_dir()
    temp_file_name = str(uuid4())
    # open zipfile and replace metadata block in content.opf
    parallel.run_blocking(partial(
        updateEpub,
        source_file,
        os.path.join(tmp_dir, temp_file_name + ".kepub"),
        cf_name,
        content,
    ))
    return tmp_dir, temp_file_name


##################################


def check_unrar(unrar_location):
    if not unrar_location:
        return

    if not os.path.exists(unrar_location):
        return _('UnRar binary file not found')

    try:
        unrar_location = [unrar_location]
        value = process_wait(unrar_location, pattern='UNRAR (.*) freeware')
        if value:
            version = value.group(1)
            log.debug("UnRar version %s", version)

    except (OSError, UnicodeDecodeError) as err:
        log.error_or_exception(err)
        return _('Error executing UnRar')


def check_architecture():
    arch = platform.machine()
    if arch.lower() not in ['x86_64', 'aarch64', 'amd64', 'arm64']:
        return _("Unsupported architecture detected: %(arch)s. Calibre-Web NextGen is optimized for x86_64 and aarch64.", arch=arch)
    return None


def check_calibre(calibre_location):
    if not calibre_location:
        return

    if not os.path.exists(calibre_location):
        return _('Could not find the specified directory')

    if not os.path.isdir(calibre_location):
        return _('Please specify a directory, not a file')

    try:
        supported_binary_paths = [os.path.join(calibre_location, binary)
                                  for binary in SUPPORTED_CALIBRE_BINARIES.values()]
        binaries_available = [os.path.isfile(binary_path) for binary_path in supported_binary_paths]
        binaries_executable = [os.access(binary_path, os.X_OK) for binary_path in supported_binary_paths]
        if all(binaries_available) and all(binaries_executable):
            values = [process_wait([binary_path, "--version"], pattern=r'\(calibre (.*)\)')
                      for binary_path in supported_binary_paths]
            if all(values):
                version = values[0].group(1)
                log.debug("calibre version %s", version)
            else:
                return _('Calibre binaries not viable')
        else:
            ret_val = []
            missing_binaries = [path for path, available in
                               zip(SUPPORTED_CALIBRE_BINARIES.values(), binaries_available) if not available]

            missing_perms = [path for path, available in
                            zip(SUPPORTED_CALIBRE_BINARIES.values(), binaries_executable) if not available]
            if missing_binaries:
                ret_val.append(_('Missing calibre binaries: %(missing)s', missing=", ".join(missing_binaries)))
            if missing_perms:
                ret_val.append(_('Missing executable permissions: %(missing)s', missing=", ".join(missing_perms)))
            return ", ".join(ret_val)

    except (OSError, UnicodeDecodeError) as err:
        log.error_or_exception(err)
        return _('Error executing Calibre')


def json_serial(obj):
    """JSON serializer for objects not serializable by default json code"""

    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, timedelta):
        return {
            '__type__': 'timedelta',
            'days': obj.days,
            'seconds': obj.seconds,
            'microseconds': obj.microseconds,
        }
    raise TypeError("Type %s not serializable" % type(obj))


def tags_filters():
    negtags_list = current_user.list_denied_tags()
    postags_list = current_user.list_allowed_tags()
    neg_content_tags_filter = false() if negtags_list == [''] else db.Tags.name.in_(negtags_list)
    pos_content_tags_filter = true() if postags_list == [''] else db.Tags.name.in_(postags_list)
    return and_(pos_content_tags_filter, ~neg_content_tags_filter)


# checks if domain is in database (including wildcards)
# example SELECT * FROM @TABLE WHERE 'abcdefg' LIKE Name;
# from https://code.luasoftware.com/tutorials/flask/execute-raw-sql-in-flask-sqlalchemy/
# in all calls the email address is checked for validity
def check_valid_domain(domain_text):
    sql = "SELECT * FROM registration WHERE (:domain LIKE domain and allow = 1);"
    if not len(ub.session.query(ub.Registration).from_statement(text(sql)).params(domain=domain_text).all()):
        return False
    sql = "SELECT * FROM registration WHERE (:domain LIKE domain and allow = 0);"
    return not len(ub.session.query(ub.Registration).from_statement(text(sql)).params(domain=domain_text).all())


def get_download_file_name(book, filename_template=None):
    """The name (without extension) a downloaded copy of ``book`` is given:
    "Title - First author" or the OPDS filename template, made filesystem-safe."""
    file_name = book.title
    first_author = next((author for author in book.authors if author is not None), None)
    if first_author is not None:
        file_name = file_name + ' - ' + (first_author.name or '')
    if isinstance(filename_template, str):
        filename_template = strip_whitespaces(filename_template)
    if filename_template:
        try:
            file_name = render_opds_filename(
                filename_template, book, calibre_db.session,
                title_regex=config.config_title_regex,
                unicode_filename=config.config_unicode_filename,
                ordered_authors=calibre_db.order_authors([book]),
            )
        except (ValueError, TypeError, AttributeError, SQLAlchemyError, OverflowError, RecursionError):
            # A corrupt or manually changed setting must not prevent downloads.
            log.warning("Invalid OPDS filename template; using the default filename")
    return get_valid_filename(file_name, replace_whitespace=False)


def set_inline_filename(headers, book, book_format):
    """Serve a book inline (in-browser reader) but still name it after the book.

    pdf.js names its Save button's file from the response's Content-Disposition,
    else from the URL, which for /show/<id>/pdf ends in no ".pdf" and so became
    "document.pdf" (#2729). Leaves the plain "inline" header if naming fails.
    """
    try:
        headers['Content-Disposition'] = build_content_disposition(
            'inline', "%s.%s" % (get_download_file_name(book), book_format.lower()))
    except Exception as ex:
        log.warning("Could not name inline %s for book %s: %s", book_format, getattr(book, 'id', '?'), ex)


def get_download_link(book_id, book_format, client, *, allow_public_shelf_books=False,
                      filename_template=None):
    book_format = book_format.split(".")[0]
    # Try filtered view first to respect user restrictions.
    # allow_show_hidden=True: a user's own hidden book is still downloadable
    # through Send-to-eReader and OPDS — hidden hides from listings, not from
    # the user's own access (#319 pushback).
    book = calibre_db.get_filtered_book(
        book_id, allow_show_archived=True, allow_show_hidden=True,
        allow_public_shelf_books=allow_public_shelf_books,
    )

    # If not found but user is admin, fall back to unfiltered direct lookup
    if not book and getattr(current_user, 'role_admin', lambda: False)():
        log.debug(f"Admin fallback: get_book used for download of id={book_id}")
        book = calibre_db.get_book(book_id)

    if not book:
        log.error("Book id {} not found for downloading".format(book_id))
        abort(404)

    data1 = calibre_db.get_book_format(book.id, book_format.upper())
    if (not data1 and book_format == "kepub" and config.config_kepubifypath
            and config.config_kobo_prefer_kepub):
        data1 = calibre_db.get_book_format(book.id, "EPUB")
        if data1:
            if make_kepub_on_demand(book.id, timeout=25):
                data1 = calibre_db.get_book_format(book.id, "KEPUB")
            else:
                book_format = "epub"
    if not data1:
        log.error("Requested format %s for book id %s not found in database", book_format.upper(), book_id)
        abort(404)

    download_proof = None
    kepub_path = None
    if client == "kobo":
        # The device is about to replace its local copy; remember that so the
        # annotation GET that follows is answered from CWNG's own rows.
        try:
            from flask import g
            from .services.kobo_post_download_restore import (
                DOWNLOAD_DEVICE_PARAM, record_download, completed_download_body,
                tagged_download_device,
            )
            device_id = getattr(g, "annotation_origin_device_id", None)
            if device_id is None:
                # No device header (Nickel never sends one on a file GET): the
                # Kobo named in the URL its own sync handed it is the fetcher.
                device_id = tagged_download_device(
                    getattr(current_user, "id", None),
                    request.args.get(DOWNLOAD_DEVICE_PARAM))
            # The conversion worker can add KEPUB after this request loaded
            # book.data. Use the format row this response will actually serve.
            if book_format == "kepub" and data1.name and not getattr(config, "config_use_google_drive", False):
                try:
                    candidate = os.path.join(config.get_book_path(), book.path, data1.name + ".kepub")
                    if os.path.isfile(candidate):
                        kepub_path = candidate
                except (OSError, TypeError, AttributeError):
                    # Missing file proof must not block annotation restoration.
                    log.debug("Could not resolve Kobo download file for book %s", book_id, exc_info=True)
            download = record_download(
                device_id=device_id,
                book_id=book.id, book_format=book_format, log=log,
                user_id=getattr(current_user, "id", None),
                completed=False, kepub_path=kepub_path,
            )
            # A row already completed is proof kept from an earlier download,
            # not an attempt this response can confirm.
            if (isinstance(download, ub.KoboDeviceBookDownload)
                    and download.completed_at is None):
                download_proof = (download.id, download.downloaded_at,
                                  download.kepub_file_identity)
        except Exception:
            log.warning("Kobo download ledger update failed for book %s",
                        book.id, exc_info=True)

    # collect downloaded books only for registered user and not for anonymous user
    if current_user.is_authenticated:
        ub.update_download(book_id, int(current_user.id))
        # CWA Stats Logging
        try:
            import json

            # Detect source of download
            source = request.args.get('from', 'direct')
            referer = request.headers.get('Referer', '')
            if not source or source == 'direct':
                if '/search' in referer:
                    source = 'search'
                elif '/series' in referer:
                    source = 'series'
                elif '/author' in referer:
                    source = 'author'
                elif '/category' in referer:
                    source = 'category'
                elif '/book/' in referer:
                    source = 'book_detail'
                elif '/shelf' in referer:
                    source = 'shelf'
            
            cwa_db = CWA_DB()
            cwa_db.log_activity(
                user_id=current_user.id,
                user_name=current_user.name,
                event_type="DOWNLOAD",
                item_id=book_id,
                item_title=book.title,
                extra_data=json.dumps({'format': book_format, 'source': source})
            )
        except Exception as e:
            log.error(f"Failed to log download stats: {e}")

    file_name = get_download_file_name(book, filename_template)
    headers = Headers()
    headers["Content-Type"] = mimetypes.types_map.get('.' + book_format, "application/octet-stream")
    headers["Content-Disposition"] = "attachment; filename=%s.%s; filename*=UTF-8''%s.%s" % (
        quote(file_name), book_format, quote(file_name), book_format)
    cover_user_id = None
    try:
        if current_user.is_authenticated and not current_user.is_anonymous:
            cover_user_id = int(current_user.id)
    except (AttributeError, TypeError, ValueError):
        pass
    from flask import current_app
    eligible_transfer = (download_proof and request.method == "GET" and "Range" not in request.headers
                         # Only gevent writes each chunk before iterating the next one.
                         and request.environ.get("SERVER_SOFTWARE", "").startswith("gevent/"))
    response = do_download_file(
        book, book_format, client, data1, headers,
        cover_user_id=cover_user_id,
        kobo_delivery_identity=download_proof[2] if eligible_transfer else None,
    )
    if eligible_transfer and response.status_code == 200:
        try:
            from .services.kobo_place_gate import opened_kepub_identity
            if download_proof[2]:
                expected = getattr(response, "kobo_delivery_identity", download_proof[2])
                opened = opened_kepub_identity(getattr(response.response, "file", None))
                if not expected or opened != expected:
                    log.debug("Kobo download of book %s: completion not recorded: "
                              "the opened file was not verified against the library KEPUB", book.id)
                    return response
            # Streaming runs after Flask has popped the request context. Keep
            # only scalar proof inputs, the app, and the thread-safe DB bind.
            response.response = completed_download_body(
                response.response, application=current_app._get_current_object(),
                bind=ub.session.get_bind(), download_id=download_proof[0],
                downloaded_at=download_proof[1], file_identity=download_proof[2],
                kepub_path=kepub_path, headers=response.headers, log=log,
                book_id=book.id,
            )
        except Exception:
            log.warning("Could not track Kobo download completion for book %s",
                        book.id, exc_info=True)
    elif download_proof:
        # #2804: a download that cannot count as proof says why, so a held
        # place in a later sync can be traced back to this request.
        if request.method != "GET":
            why = "a %s request carries no file" % request.method
        elif "Range" in request.headers:
            why = "a Range request (%s) is only part of the file" % request.headers["Range"]
        elif response.status_code != 200:
            why = "the response status was %s" % response.status_code
        else:
            why = ("the server is %s; only the gevent server can tell that a transfer finished"
                   % (request.environ.get("SERVER_SOFTWARE") or "unknown"))
        log.debug("Kobo download of book %s: completion not recorded: %s", book.id, why)
    return response


def clear_cover_thumbnail_cache(book_id):
    # Always allow clearing thumbnail cache
    # Remove from pending set when clearing cache (e.g., during book deletion)
    _pending_thumbnail_books.discard(book_id)
    WorkerThread.add(None, TaskClearCoverThumbnailCache(book_id), hidden=True)


def replace_cover_thumbnail_cache(book_id, book_path=None, last_modified=None):
    # Always allow replacing thumbnail cache
    # Remove from pending set to allow regeneration
    _pending_thumbnail_books.discard(book_id)
    # Try to queue clear task (not critical if it fails)
    try:
        WorkerThread.add(None, TaskClearCoverThumbnailCache(book_id), hidden=True)
    except Exception as e:
        log.error(f'Failed to queue thumbnail clear for book {book_id}: {e}')
    # Queue generation task and add to pending set only if successful
    try:
        WorkerThread.add(
            None,
            TaskGenerateCoverThumbnails(
                book_id,
                book_path=book_path,
                last_modified=last_modified,
            ),
            hidden=True,
        )
        _pending_thumbnail_books.add(book_id)
    except Exception as e:
        log.error(f'Failed to queue thumbnail generation for book {book_id}: {e}')


def delete_thumbnail_cache():
    WorkerThread.add(None, TaskClearCoverThumbnailCache(-1))


def add_book_to_thumbnail_cache(book_id):
    # Always generate thumbnails for new books
    # Ensure not in pending set (shouldn't be for new books, but defensive)
    _pending_thumbnail_books.discard(book_id)
    # Queue generation task and add to pending set only if successful
    try:
        WorkerThread.add(None, TaskGenerateCoverThumbnails(book_id), hidden=True)
        _pending_thumbnail_books.add(book_id)
    except Exception as e:
        log.error(f'Failed to queue thumbnail generation for book {book_id}: {e}')


def update_thumbnail_cache():
    # Always allow manual thumbnail cache updates
    task = TaskGenerateCoverThumbnails()
    WorkerThread.add(None, task)
    # Return task ID for tracking
    return task.id


def set_all_metadata_dirty():
    WorkerThread.add(None, TaskBackupMetadata(export_language=get_locale(),
                                              translated_title=_("Cover"),
                                              set_dirty=True,
                                              task_message=N_("Queue all books for metadata backup")),
                     hidden=False)

def get_internal_api_url(path):
    port = os.getenv('CWA_PORT_OVERRIDE', '8083').strip()
    if not port.isdigit():
        port = '8083'
    
    protocol = "http"
    certfile = config.get_config_certfile()
    keyfile = config.get_config_keyfile()
    if certfile and keyfile and os.path.isfile(certfile) and os.path.isfile(keyfile):
        protocol = "https"
        
    if not path.startswith("/"):
        path = "/" + path
        
    return f"{protocol}://127.0.0.1:{port}{path}"
