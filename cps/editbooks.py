# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import time
from datetime import datetime, timezone
import json
from shutil import copyfile

from markupsafe import escape, Markup  # dependency of flask
from functools import partial, wraps

from flask import Blueprint, request, flash, redirect, url_for, abort, Response, jsonify, copy_current_request_context
from flask_babel import gettext as _
from flask_babel import lazy_gettext as N_
from flask_babel import get_locale
from .cw_login import current_user
from sqlalchemy.exc import OperationalError, IntegrityError, InterfaceError, InvalidRequestError
from sqlalchemy.orm import with_parent
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.sql.expression import func

from . import constants, logger, isoLanguages, gdriveutils, uploader, helper, kobo_sync_status
from . import user_book_data
from . import hierarchy
from .clean_html import clean_string
from . import config, ub, db, calibre_db
from .config_sql import uploads_enabled
from .services.worker import WorkerThread
from .services import hardcover_exclusions, page_counts, parallel
from .tasks.upload import TaskUpload
from .render_template import render_title_template
from .kobo_sync_status import change_archived_books
from .redirect import get_redirect_location
from .file_helper import validate_mime_type
from .cwa_functions import get_ingest_dir
from .services.calibre_db_lock import metadata_db_write_lock
from .services.kepub_package_normalizer import normalize_kepub_package
from .services.pubdate_parse import parse_partial_pubdate
from .services.value_map import map_incoming
from .sqlite_utils import network_share_mode_enabled
from .usermanagement import user_login_required, login_required_if_no_ano
from .string_helper import has_same_words, replace_author_sort, strip_whitespaces
from werkzeug.utils import secure_filename
import uuid

editbook = Blueprint('edit-book', __name__)
log = logger.create()


def upload_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        # The "Enable Uploads" switch was consulted only by layout.html, which
        # hid the navbar button while this route kept serving the POST (#1288).
        if current_user.role_upload() and uploads_enabled(config):
            return f(*args, **kwargs)
        abort(403)

    return inner


def edit_required(f):
    @wraps(f)
    def inner(*args, **kwargs):
        if current_user.role_edit() or current_user.role_admin():
            return f(*args, **kwargs)
        abort(403)

    return inner


def _book_cover_is_locked(book_id) -> bool:
    """Single implementation lives in helper.book_cover_is_locked — shared
    with the ingest auto-metadata cover path (fork #404)."""
    return helper.book_cover_is_locked(book_id)


@editbook.route("/ajax/delete/<int:book_id>", methods=["POST"])
@user_login_required
def delete_book_from_details(book_id):
    return Response(delete_book_from_table(book_id, "", True), mimetype='application/json')


@editbook.route("/delete/<int:book_id>", defaults={'book_format': ""}, methods=["POST"])
@editbook.route("/delete/<int:book_id>/<string:book_format>", methods=["POST"])
@user_login_required
def delete_book_ajax(book_id, book_format):
    return delete_book_from_table(book_id, book_format, False, request.form.to_dict().get('location', ""))


@editbook.route("/ajax/get_cc_tree/<int:c_id>")
@user_login_required
@edit_required
def get_cc_tree(c_id):
    """Choices for the custom-column picker on the book-edit page.

    Serves BOTH modes: a hierarchical column gets an indented tree, a flat
    one a plain list. The response carries the mode explicitly so the client
    never has to re-detect it.
    """
    return jsonify(cc_picker_values(c_id))


@editbook.route("/admin/book/<int:book_id>", methods=['GET'])
@login_required_if_no_ano
@edit_required
def show_edit_book(book_id):
    return render_edit_book(book_id)


@editbook.route("/admin/book/<int:book_id>", methods=['POST'])
@login_required_if_no_ano
@edit_required
def edit_book(book_id):
    return do_edit_book(book_id)


def _upload_answer(location):
    """Send the uploader on to ``location``.

    The upload widget reads the address from JSON, and so may scripts. A
    browser that submits the plain form would show that JSON as the page, so
    it is redirected instead (#3020).
    """
    from_widget = request.headers.get("X-Requested-With", "").lower() == "xmlhttprequest"
    if not from_widget and "text/html" in request.headers.get("Accept", ""):
        return redirect(location, code=303)
    return jsonify({"location": location})


@editbook.route("/upload", methods=["POST"])
@login_required_if_no_ano
@upload_required
def upload():
    try:
        log.info(
            "Upload request received: user_agent=%s content_length=%s file_fields=%s",
            request.headers.get("User-Agent", ""),
            request.content_length,
            list(request.files.keys())
        )
    except Exception as e:
        log.debug("Failed to log upload request details: %s", e)
    # Upload a new format to an existing book via ingest sidecar manifest
    if len(request.files.getlist("btn-upload-format")):
        try:
            _ensure_ingest_dir_writable(allow_create=True, check_write=False)
        except PermissionError as e:
            log.error_or_exception("Ingest directory not writable: %s", e)
            flash(_("Ingest folder is not writable. Check your /cwa-book-ingest volume permissions."),
                  category="error")
            return _upload_answer(url_for("web.index"))
        raw_book_id = request.form.get('book_id', -1)
        try:
            book_id = int(raw_book_id)
        except Exception:
            book_id = -1
        if book_id == -1:
            flash(_("Missing or invalid book id for format upload"), category="error")
            return _upload_answer(url_for("web.index"))

        # Validate that the book exists before creating manifest
        book = calibre_db.get_book(book_id)
        if not book:
            flash(_("Cannot upload format: Book no longer exists in library"), category="error")
            return _upload_answer(url_for("web.index"))

        for requested_file in request.files.getlist("btn-upload-format"):
            if not _validate_uploaded_file(requested_file):
                return _upload_answer(url_for('edit-book.show_edit_book', book_id=book_id))

            try:
                final_path = _get_ingest_path(requested_file, prefix_parts=["format", book_id])
                tmp_path, final_path = _save_to_ingest_atomic_rename(requested_file, final_path)

                # Write sidecar manifest instructing ingest to add this file as a new format
                manifest = {
                    "action": "add_format",
                    "book_id": book_id,
                    "original_filename": requested_file.filename,
                }
                manifest_path = final_path + ".cwa.json"
                with open(manifest_path, 'w', encoding='utf-8') as mf:
                    json.dump(manifest, mf, ensure_ascii=False)

                # Now that manifest is written, perform the atomic rename to trigger ingest
                os.replace(tmp_path, final_path)

                # Queue a task entry for UX feedback
                upload_text = N_("Upload done, processing, please wait...")
                WorkerThread.add(current_user.name, TaskUpload(upload_text, escape(requested_file.filename)))

            except Exception as e:
                log.error_or_exception("Failed to queue format upload for ingest: {}".format(e))
                flash(_("Failed to queue upload for processing"), category="error")
                return _upload_answer(url_for('edit-book.show_edit_book', book_id=book_id))

        # Redirect back to the book edit page
        return _upload_answer(url_for('edit-book.show_edit_book', book_id=book_id))

    # New book uploads: queue files to ingest atomically
    elif len(request.files.getlist("btn-upload")):
        try:
            _ensure_ingest_dir_writable(allow_create=True, check_write=False)
        except PermissionError as e:
            log.error_or_exception("Ingest directory not writable: %s", e)
            flash(_("Ingest folder is not writable. Check your /cwa-book-ingest volume permissions."),
                  category="error")
            return _upload_answer(url_for("web.index"))
        for requested_file in request.files.getlist("btn-upload"):
            if not _validate_uploaded_file(requested_file):
                return _upload_answer(url_for('web.index'))
            try:
                final_path = _get_ingest_path(requested_file, prefix_parts=["new", current_user.id])
                tmp_path, final_path = _save_to_ingest_atomic_rename(requested_file, final_path)
                with open(final_path + ".cwa.json", 'w', encoding='utf-8') as mf:
                    json.dump(_import_manifest(requested_file.filename), mf, ensure_ascii=False)
                os.replace(tmp_path, final_path)
                upload_text = N_("Upload done, processing, please wait...")
                WorkerThread.add(current_user.name, TaskUpload(upload_text, escape(requested_file.filename)))
            except Exception as e:
                log.error_or_exception("Failed to queue upload for ingest: {}".format(e))
                flash(_("Failed to queue upload for processing"), category="error")
                return _upload_answer(url_for('tasks.get_tasks_status'))

        return _upload_answer(url_for('tasks.get_tasks_status'))
    abort(400)


@editbook.route("/admin/book/convert/<int:book_id>", methods=['POST'])
@login_required_if_no_ano
@edit_required
def convert_bookformat(book_id):
    # check to see if we have form fields to work with -  if not send user back
    book_format_from = request.form.get('book_format_from', None)
    book_format_to = request.form.get('book_format_to', None)

    if (book_format_from is None) or (book_format_to is None):
        flash(_("Source or destination format for conversion missing"), category="error")
        return redirect(url_for('edit-book.show_edit_book', book_id=book_id))

    # A form's select options are not an authorization or capability check.
    # Validate again against the same installed-Calibre registry used to
    # render the classic editor and the SPA conversion API, so an unsupported
    # format cannot be queued by a crafted POST.
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True, allow_show_hidden=True)
    if not book:
        flash(_("Book is unavailable for conversion"), category="error")
        return redirect(url_for('edit-book.show_edit_book', book_id=book_id))
    allowed_sources, allowed_targets = helper.get_convert_options(book)
    source = book_format_from.strip().lower().lstrip('.')
    target = book_format_to.strip().lower().lstrip('.')
    if source not in allowed_sources or target not in allowed_targets or source == target:
        flash(_("The selected conversion formats are not supported for this book"), category="error")
        return redirect(url_for('edit-book.show_edit_book', book_id=book_id))

    log.info('converting: book id: %s from: %s to: %s', book_id, book_format_from, book_format_to)
    rtn = helper.convert_book_format(book_id, config.get_book_path(), source.upper(),
                                     target.upper(), current_user.name)

    if rtn is None:
        flash(_("Book successfully queued for converting to %(book_format)s",
                book_format=book_format_to),
              category="success")
    else:
        flash(_("There was an error converting this book: %(res)s", res=rtn), category="error")
    return redirect(url_for('edit-book.show_edit_book', book_id=book_id))


def cc_picker_values(c_id):
    """Choices from books this editor may access, independent of browse toggles.

    Keep raw stored spellings for selection. Canonical paths determine only
    indentation and virtual parents, otherwise Apply would rename old values.
    """
    cc = next((column for column in calibre_db.get_cc_columns(
        config, filter_config_custom_read=False) if column.id == c_id
        and column.datatype == 'text' and not column.mark_for_delete), None)
    cc_class = db.cc_classes.get(c_id)
    if cc is None or cc_class is None:
        abort(404)
    rel = getattr(db.Books, 'custom_column_' + str(c_id))
    try:
        rows = (calibre_db.session.query(cc_class.value)
                .select_from(db.Books).join(rel)
                .filter(calibre_db.common_filters(allow_show_archived=True,
                                                 allow_show_hidden=True,
                                                 allow_show_global=True))
                .distinct().all())
    except OperationalError:
        log.error("Failed to read custom column %s values for the edit picker", c_id)
        abort(503)
    values = {value for (value,) in rows if value is not None and value.strip()}
    hierarchical = not calibre_db.is_flat_cc_column(c_id)
    entries = []
    if hierarchical:
        def flatten(nodes, depth):
            for node in nodes:
                for value in sorted(node['raw_values'] or {node['path']}, key=str.lower):
                    entries.append({'value': value, 'depth': depth})
                flatten(node['children'], depth + 1)
        flatten(hierarchy.parse_tag_hierarchy(values), 0)
    else:
        entries = [{'value': value, 'depth': 0} for value in sorted(values, key=str.lower)]
    return {'hierarchical': hierarchical, 'is_multiple': bool(cc.is_multiple), 'entries': entries}


@editbook.route("/ajax/getcustomenum/<int:c_id>")
@user_login_required
def table_get_custom_enum(c_id):
    ret = list()
    cc = (calibre_db.session.query(db.CustomColumns)
          .filter(db.CustomColumns.id == c_id)
          .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).one_or_none())
    ret.append({'value': "", 'text': ""})
    for idx, en in enumerate(cc.get_display_dict()['enum_values']):
        ret.append({'value': en, 'text': en})
    return json.dumps(ret)


@editbook.route("/ajax/editbooks/<param>", methods=['POST'])
@login_required_if_no_ano
@edit_required
def edit_list_book(param):
    vals = request.form.to_dict()
    return edit_book_param(param, vals)

@editbook.route("/ajax/editselectedbooks", methods=['POST'])
@login_required_if_no_ano
@edit_required
def edit_selected_books():
    d = request.get_json()
    selections = d.get('selections')
    checkA = d.get('checkA')

    if len(selections) != 0:
        successful_books = []
        failed_books = []
        renamed_in_batch = set()
        for book_id in selections:
            vals = {
                "pk": book_id,
                "value": None,
                "checkA": checkA,
            }
            book = calibre_db.get_book(book_id)
            if not book:
                failed_books.append({
                    'book_id': book_id,
                    'stage': 'lookup',
                    'files_may_be_inconsistent': False,
                })
                continue
            resolved_book_id = book.id

            # Collect all changes
            changes = {key: d.get(key) for key in ['title', 'title_sort', 'author_sort', 'authors', 'categories', 'series', 'languages', 'publishers', 'comments'] if d.get(key)}

            metadata_changed = False
            log_payload = {}

            # Apply changes without committing or updating directory structure yet
            title_changed = False
            author_path_changed = False
            renamed_here = set()
            path_author = book.authors[0].name if book.authors else None

            if 'title' in changes:
                vals['value'] = changes['title']
                if handle_title_on_edit(book, vals.get('value', "")):
                    title_changed = True
                    metadata_changed = True
                    log_payload['title'] = vals.get('value', "")

            if 'title_sort' in changes:
                vals['value'] = changes['title_sort']
                book.sort = vals['value']

            if 'author_sort' in changes:
                vals['value'] = changes['author_sort']
                book.author_sort = vals['value']

            if 'authors' in changes:
                vals['value'] = changes['authors']
                auto_sort = vals.get('checkA') == "true"
                input_authors, author_change = handle_author_on_edit(
                    book, vals['value'], auto_sort, renamed_authors=renamed_here)
                path_author = input_authors[0]
                # With auto-sort off, the submitted order can differ from the
                # saved order. Use the saved lead for the directory and for
                # recognizing a spelling changed by an earlier book.
                if not auto_sort:
                    ordered_authors = calibre_db.order_authors([book])
                    if ordered_authors:
                        path_author = ordered_authors[0].name
                author_path_changed = author_change or path_author in renamed_in_batch
                if author_change:
                    metadata_changed = True
                    log_payload['authors'] = vals.get('value', "")

            if 'categories' in changes:
                vals['value'] = changes['categories']
                if edit_book_tags(vals['value'], book):
                    metadata_changed = True
                    log_payload['tags'] = vals.get('value', "")

            if 'series' in changes:
                vals['value'] = changes['series']
                if edit_book_series(vals['value'], book):
                    metadata_changed = True
                    log_payload['series'] = vals.get('value', "")

            if 'languages' in changes:
                vals['value'] = changes['languages']
                invalid = list()
                if edit_book_languages(vals['value'], book, invalid=invalid):
                    metadata_changed = True
                    log_payload['languages'] = vals.get('value', "")

            if 'publishers' in changes:
                vals['value'] = changes['publishers']
                if edit_book_publisher(vals['value'], book):
                    metadata_changed = True
                    log_payload['publisher'] = vals.get('value', "")

            if 'comments' in changes:
                vals['value'] = changes['comments']
                if edit_book_comments(vals['value'], book):
                    metadata_changed = True
                    log_payload['comments'] = vals.get('value', "")

            # Update directory structure once if title or authors changed
            update_path = title_changed or author_path_changed
            if update_path:
                rename_error = helper.update_dir_structure(resolved_book_id, config.get_book_path(), path_author)
                if rename_error:
                    calibre_db.session.rollback()
                    log.error("Bulk edit failed to rename book %s: %s", resolved_book_id, rename_error)
                    failed_books.append({
                        'book_id': resolved_book_id,
                        'stage': 'rename',
                        'files_may_be_inconsistent': True,
                    })
                    continue

            helper.mark_book_modified(book, set_dirty=metadata_changed, metadata_only=True)
            try:
                with helper.files_follow_rollback(book):
                    calibre_db.session.commit()
            except (OperationalError, IntegrityError, StaleDataError) as e:
                log.error_or_exception("Database error: {}".format(e))
                failed_books.append({
                    'book_id': resolved_book_id,
                    'stage': 'commit',
                    'files_may_be_inconsistent': not getattr(e, 'files_restored', False),
                })
                continue

            successful_books.append(resolved_book_id)
            renamed_in_batch.update(renamed_here)
            if metadata_changed and log_payload:
                try:
                    log_payload.setdefault('title', book.title)
                    log_payload.setdefault('authors', ' & '.join([a.name for a in book.authors]))
                    log_payload['_cwa_meta'] = {
                        'modify_date': True,
                        'change_count': len([k for k in log_payload.keys() if not k.startswith('_')]),
                        'has_content': any(v != '' for k, v in log_payload.items() if not k.startswith('_')),
                        'timestamp': datetime.now().isoformat()
                    }

                    now = datetime.now()
                    os.makedirs(constants.CWA_METADATA_CHANGE_LOGS_DIR, exist_ok=True)
                    log_path = os.path.join(
                        constants.CWA_METADATA_CHANGE_LOGS_DIR,
                        f'{now.strftime("%Y%m%d%H%M%S")}-{resolved_book_id}.json')
                    with open(log_path, 'w', encoding='utf-8') as f:
                        json.dump(log_payload, f, indent=4, ensure_ascii=False)
                    log.debug(f"Created metadata change log for book {resolved_book_id} with changes: {list(log_payload.keys())}")
                except Exception as e:
                    log.error_or_exception(f"Failed to write metadata change log for book {resolved_book_id}: {e}")

        if failed_books:
            failed_ids = ", ".join(
                str(failure['book_id'])
                for failure in failed_books
                if isinstance(failure['book_id'], int)
                and not isinstance(failure['book_id'], bool)
            )
            failed_ids_message = _(
                " (book IDs: %(failed_ids)s)", failed_ids=failed_ids,
            ) if failed_ids else ""
            message = _(
                "Bulk edit completed with errors: %(success_count)s succeeded and "
                "%(failure_count)s failed%(failed_ids_message)s. One or more "
                "failed books may have had files renamed before the database update "
                "failed; their files and database entries may now be inconsistent.",
                success_count=len(successful_books),
                failure_count=len(failed_books),
                failed_ids_message=failed_ids_message,
            )
            return json.dumps({
                'success': False,
                'partial': bool(successful_books),
                'successful_books': successful_books,
                'failed_books': failed_books,
                'message': message,
            })
        return json.dumps({'success': True})
    return ""

# Calibre exports FB2 books as "Title.fb2.zip" but names the format "fbz"
# everywhere else — its input plugins and this project's ingest pipeline both
# match ".fbz" only. The upload gates read just the last dotted segment, so
# the double extension used to be rejected as "zip". Normalizing it here
# keeps validation, the ingest staging name and the format-add gate on one
# canonical name.
_FB2_ZIP_SUFFIX = ".fb2.zip"


def _normalized_upload_filename(filename):
    """Map a trailing ".fb2.zip" (any case) to Calibre's canonical ".fbz"."""
    name = filename or ""
    if name.lower().endswith(_FB2_ZIP_SUFFIX):
        return name[:-len(_FB2_ZIP_SUFFIX)] + ".fbz"
    return name


def _uploaded_file_extension(filename):
    """Last dotted segment after fb2.zip normalization, or None without one."""
    name = _normalized_upload_filename(filename)
    if '.' not in name:
        return None
    return name.rsplit('.', 1)[-1].lower()


# Helper to validate upload according to server settings
def _validate_uploaded_file(uploaded_file):
    allowed_extensions = config.config_upload_formats.split(',')
    if uploaded_file:
        if config.config_check_extensions and allowed_extensions != ['']:
            if not validate_mime_type(uploaded_file, allowed_extensions):
                flash(_("File type isn't allowed to be uploaded to this server"), category="error")
                return False
    file_ext = _uploaded_file_extension(uploaded_file.filename)
    if file_ext is not None:
        if file_ext not in allowed_extensions and '' not in allowed_extensions:
            flash(_("File extension '%(ext)s' is not allowed to be uploaded to this server",
                    ext=file_ext), category="error")
            return False
    else:
        flash(_('File to be uploaded must have an extension'), category="error")
        return False
    return True

# Helper to get a unique, prefixed path in the ingest directory
def _get_ingest_owner_id(variable):
    value = os.environ.get(variable, "1000")
    try:
        return int(value)
    except (TypeError, ValueError):
        log.warning("Invalid %s value %r; falling back to 1000", variable, value)
        return 1000


def _safe_upload_basename(filename):
    """Sanitize an upload's name for the ingest staging file, keeping its extension.

    ``secure_filename()`` transliterates to ASCII and then strips leading and
    trailing dots, so a name whose stem has no ASCII characters (``龙蛋.epub``,
    ``файл.epub``) collapses to ``epub`` with no dot.  The ingest service reads
    the format from the staged name's last suffix, so it rejected and deleted
    such files after the upload had already been reported as queued (#2701).

    The stem and the last suffix are sanitized separately: the suffix is the
    same one ``_validate_uploaded_file`` checked, and a stem that sanitizes to
    nothing becomes ``book``.  The browser-supplied name still reaches ingest
    unchanged through the sidecar's ``original_filename``.
    """
    name = os.path.basename(filename or "")
    stem, dot, extension = name.rpartition(".")
    if not dot:
        return secure_filename(name) or "book"
    safe_stem = secure_filename(stem) or "book"
    safe_extension = secure_filename(extension)
    return f"{safe_stem}.{safe_extension}" if safe_extension else safe_stem


def _import_manifest(original_filename):
    """The sidecar that tells ingest who sent a browser upload and under what
    file name. Shared by the classic and the API upload routes."""
    manifest = {
        "action": "import",
        "original_filename": original_filename,
        "uploader_user_id": int(current_user.id),
        "uploader_personal_library": bool(current_user.has_own_library),
    }
    tags = {}
    setting = getattr(config, "config_upload_tags", None)
    for tag in (setting.split(",") if isinstance(setting, str) else []):
        tag = " ".join(tag.split())
        if tag:
            tags.setdefault(tag.casefold(), tag)
    if getattr(config, "config_upload_user_tag", False) is True:
        # A comma separates tags everywhere Calibre reads them.
        name = " ".join(str(current_user.name or "").replace(",", " ").split())
        if name:
            tags.setdefault(f"user/{name}".casefold(), "user/" + name)
    if tags:
        manifest["tags"] = list(tags.values())
    return manifest


def _get_ingest_path(uploaded_file, prefix_parts=None):
    ingest_dir = get_ingest_dir()
    try:
        os.makedirs(ingest_dir, exist_ok=True)
    except Exception as e:
        log.error_or_exception("Failed to create ingest directory %s: %s", ingest_dir, e)
        raise
    # Ensure proper ownership of ingest directory (fix for issue #603)
    try:
        nsm = network_share_mode_enabled()
        # Like cwa-init, a network share is never chowned, wherever it is mounted.
        if not nsm:
            # Set ownership to abc:abc (uid=1000, gid=1000)
            uid = _get_ingest_owner_id("PUID")
            gid = _get_ingest_owner_id("PGID")
            os.chown(ingest_dir, uid, gid)
    except (OSError, PermissionError) as e:
        # Log warning but don't crash the upload process
        log.warning('Failed to set ownership of ingest directory %s: %s', ingest_dir, e)
        log.warning("If you're using a network share, consider setting NETWORK_SHARE_MODE=true in your environment variables to skip this step.")
    except Exception as e:
        # Silently ignore any other permission-related errors but log for debugging
        log.debug('Other permission error setting ingest directory ownership: %s', e)

    _ensure_ingest_dir_writable(ingest_dir)

    # Calibre's ".fb2.zip" export is staged as ".fbz" — the only form the
    # ingest pipeline's format matching knows (see _FB2_ZIP_SUFFIX).
    # Normalization runs before the stem/suffix split in
    # _safe_upload_basename, whose "last suffix" would otherwise be "zip".
    base_name = _safe_upload_basename(_normalized_upload_filename(uploaded_file.filename))
    # CWA change: use timestamp for more predictable sorting vs uuid
    unique = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    prefix = "_".join([str(p) for p in (prefix_parts or []) if p])
    final_name = f"{prefix + '_' if prefix else ''}{unique}_{base_name}"
    final_name = _truncate_ingest_name(final_name)
    final_path = os.path.join(ingest_dir, final_name)
    return final_path


# Most Unix filesystems (ext4/xfs/btrfs/APFS) cap a single path component at
# 255 bytes (NAME_MAX). The ingest pipeline appends suffixes to the staging
# file we drop in — ".uploading" while streaming, ".cwa.json" for the
# add-format sidecar — so reserve room for the longest of those.
_INGEST_NAME_MAX_BYTES = 255
_INGEST_SUFFIX_RESERVE = len(".uploading")


def _truncate_ingest_name(final_name):
    """Trim an over-long staging filename so the path component (plus the
    suffixes the ingest pipeline appends) stays within the filesystem
    NAME_MAX, keeping the extension intact.

    The ingest service renames imported books from their metadata, so the
    staging name is throwaway — but an un-trimmed one raises
    OSError(ENAMETOOLONG) and the upload fails with no actionable message
    (issue #553). Truncating lets the upload succeed instead.
    """
    budget = _INGEST_NAME_MAX_BYTES - _INGEST_SUFFIX_RESERVE
    if len(final_name.encode("utf-8")) <= budget:
        return final_name
    stem, ext = os.path.splitext(final_name)
    ext_bytes = ext.encode("utf-8")
    # Pathological case: a crafted name whose "extension" alone exceeds the
    # budget (e.g. "x." + 250 chars — os.path.splitext treats it all as the
    # extension). Truncate the extension too so the result still fits NAME_MAX
    # instead of re-tripping ENAMETOOLONG (the very error we're preventing).
    if len(ext_bytes) > budget:
        return ext_bytes[:budget].decode("utf-8", "ignore")
    # Normal case: keep the extension, spend the rest of the budget on the stem.
    # Cut on a byte boundary; decode(..., "ignore") drops a dangling partial
    # multi-byte sequence so we never split a codepoint.
    stem_budget = budget - len(ext_bytes)
    stem = stem.encode("utf-8")[:stem_budget].decode("utf-8", "ignore")
    return stem + ext

# Helper to save file to a temporary path, then atomically rename to final path
def _save_to_ingest_atomic_rename(uploaded_file, final_path):
    tmp_path = final_path + ".uploading"
    try:
        # Stream directly into ingest dir, then atomically rename
        uploaded_file.save(tmp_path)
        return tmp_path, final_path
    except Exception as e:
        # Ensure partial uploads are cleaned up on error
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise e


def _ensure_ingest_dir_writable(ingest_dir=None, allow_create=False, check_write=True):
    ingest_dir = ingest_dir or get_ingest_dir()
    if not ingest_dir:
        raise PermissionError("Ingest directory not configured")
    if allow_create and not os.path.isdir(ingest_dir):
        try:
            os.makedirs(ingest_dir, exist_ok=True)
        except Exception as e:
            raise PermissionError("Ingest directory missing and could not be created: {} ({})".format(ingest_dir, e))
    if not os.path.isdir(ingest_dir):
        raise PermissionError("Ingest directory missing: {}".format(ingest_dir))
    if check_write:
        if not os.access(ingest_dir, os.W_OK | os.X_OK):
            raise PermissionError("Ingest directory not writable: {}".format(ingest_dir))
        # Verify write by touching a temp file (covers ACL/mount oddities)
        test_path = os.path.join(ingest_dir, ".cwa_write_test_{}".format(uuid.uuid4().hex))
        try:
            with open(test_path, "w", encoding="utf-8") as handle:
                handle.write("ok")
        except Exception as e:
            raise PermissionError("Ingest directory not writable: {} ({})".format(ingest_dir, e))
        finally:
            try:
                if os.path.exists(test_path):
                    os.remove(test_path)
            except Exception:
                pass

# Separated from /editbooks so that /editselectedbooks can also use this
#
# param: the property of the book to be changed
# vals - JSON Object:
#   {
#       'pk': "the book id",
#       'value': "changes value of param to what's passed here"
#       'checkA': "Optional. Used to check if autosort author is enabled. Assumed as true if not passed"
#       'checkT': "Optional. Used to check if autotitle author is enabled. Assumed as true if not passed"
#   }
#
@login_required_if_no_ano
@edit_required
def edit_book_param(param, vals):
    return change_book_param(param, vals)


@metadata_db_write_lock()
def change_book_param(param, vals):
    """``edit_book_param`` for a caller that has checked who may do this."""
    # The full inline-edit transaction is locked, rather than only commit:
    # relationship helpers issue queries that can autoflush pending metadata
    # writes. This also makes a per-book tag edit mutually exclusive with the
    # global tag-rename route while it snapshots every linked book (#914).
    book = calibre_db.get_book(vals['pk'])
    sort_param = ""
    ret = ""
    metadata_changed = False
    log_key = None
    log_value = None
    try:
        if param == 'series_index':
            edit_book_series_index(vals['value'], book)
            ret = Response(json.dumps({'success': True, 'newValue': book.series_index}), mimetype='application/json')
            metadata_changed = True
            log_key = 'series_index'
            log_value = vals.get('value', '')
        elif param == 'tags':
            edit_book_tags(vals['value'], book)
            ret = Response(json.dumps({'success': True, 'newValue': ', '.join([tag.name for tag in book.tags])}),
                           mimetype='application/json')
            metadata_changed = True
            log_key = 'tags'
            log_value = vals.get('value', '')
        elif param == 'series':
            edit_book_series(vals['value'], book)
            ret = Response(json.dumps({'success': True, 'newValue':  ', '.join([serie.name for serie in book.series])}),
                           mimetype='application/json')
            metadata_changed = True
            log_key = 'series'
            log_value = vals.get('value', '')
        elif param == 'publishers':
            edit_book_publisher(vals['value'], book)
            ret = Response(json.dumps({'success': True,
                                       'newValue': ', '.join([publisher.name for publisher in book.publishers])}),
                           mimetype='application/json')
            metadata_changed = True
            log_key = 'publisher'
            log_value = vals.get('value', '')
        elif param == 'languages':
            invalid = list()
            edit_book_languages(vals['value'], book, invalid=invalid)
            if invalid:
                # edit_book_languages already mutated book.languages (dropping the
                # existing set) before flagging the invalid entries; the commit
                # below would persist that loss. Roll the mutation back so an
                # invalid request is a no-op instead of erasing the book's
                # languages, and return without committing.
                calibre_db.session.rollback()
                return Response(json.dumps({'success': False,
                                            'msg': 'Invalid languages in request: {}'.format(','.join(invalid))}),
                                mimetype='application/json')
            else:
                lang_names = list()
                for lang in book.languages:
                    lang_names.append(isoLanguages.get_language_name(get_locale(), lang.lang_code))
                ret = Response(json.dumps({'success': True, 'newValue':  ', '.join(lang_names)}),
                               mimetype='application/json')
                metadata_changed = True
                log_key = 'languages'
                log_value = vals.get('value', '')
        elif param == 'author_sort':
            book.author_sort = vals['value']
            ret = Response(json.dumps({'success': True, 'newValue':  book.author_sort}),
                           mimetype='application/json')
        elif param == 'title':
            sort_param = book.sort
            if handle_title_on_edit(book, vals.get('value', "")):
                # Pass the current author to prevent directory structure issues
                current_author = book.authors[0].name if book.authors else None
                rename_error = helper.update_dir_structure(book.id, config.get_book_path(), current_author)
                if not rename_error:
                    ret = Response(json.dumps({'success': True, 'newValue':  book.title}),
                                   mimetype='application/json')
                    metadata_changed = True
                    log_key = 'title'
                    log_value = vals.get('value', '')
                else:
                    calibre_db.session.rollback()
                    return Response(json.dumps({'success': False,
                                                'msg': rename_error}),
                                    mimetype='application/json')
        elif param == 'sort':
            book.sort = vals['value']
            ret = Response(json.dumps({'success': True, 'newValue':  book.sort}),
                           mimetype='application/json')
        elif param == 'comments':
            edit_book_comments(vals['value'], book)
            # An empty comment leaves book.comments empty — guard the [0] access
            # (clearing a description previously 500'd with IndexError).
            new_comment = book.comments[0].text if book.comments else ""
            ret = Response(json.dumps({'success': True, 'newValue': new_comment}),
                           mimetype='application/json')
            metadata_changed = True
            log_key = 'comments'
            log_value = vals.get('value', '')
        elif param == 'authors':
            input_authors, __ = handle_author_on_edit(book, vals['value'], vals.get('checkA', None) == "true")
            rename_error = helper.update_dir_structure(book.id, config.get_book_path(), input_authors[0])
            if not rename_error:
                ret = Response(json.dumps({
                    'success': True,
                    'newValue':  ' & '.join([author.replace('|', ',') for author in input_authors])}),
                    mimetype='application/json')
                metadata_changed = True
                log_key = 'authors'
                log_value = vals.get('value', '')
            else:
                calibre_db.session.rollback()
                return Response(json.dumps({'success': False,
                                            'msg': rename_error}),
                                mimetype='application/json')
        elif param == 'rating':
            rating_changed = edit_book_ratings({'rating': vals.get('value', '')}, book)
            ret = Response(json.dumps({'success': True, 'newValue': vals.get('value', '')}),
                           mimetype='application/json')
            metadata_changed = rating_changed
            log_key = 'rating'
            log_value = vals.get('value', '')
        elif param == 'pubdate':
            # Publication date in the redesigned editor (#689). The SPA's
            # <input type="date"> posts YYYY-MM-DD, but accept the partial
            # forms (YYYY, YYYY-MM) the classic editor accepts too (#472) via
            # the shared validator — single source of truth for date parsing.
            # parse_partial_pubdate raises BEFORE the assignment, so an invalid
            # value leaves book.pubdate unchanged (rejected, not clobbered —
            # unlike the classic editor's reset-to-default). Empty clears,
            # matching the classic editor (reset to the DEFAULT_PUBDATE
            # sentinel, year 101).
            pubdate_text = (vals.get('value') or '').strip()
            try:
                book.pubdate = parse_partial_pubdate(pubdate_text) if pubdate_text else db.Books.DEFAULT_PUBDATE
            except ValueError as e:
                ret = Response(json.dumps({'success': False, 'msg': str(e)}),
                               mimetype='application/json')
            else:
                new_pubdate = (book.pubdate.date().isoformat()
                               if getattr(book.pubdate, 'year', 0) > 101 else '')
                ret = Response(json.dumps({'success': True, 'newValue': new_pubdate}),
                               mimetype='application/json')
                metadata_changed = True
                log_key = 'pubdate'
                log_value = pubdate_text
        elif param == 'is_archived':
            is_archived = change_archived_books(book.id, vals['value'] == "True",
                                                message="Book {} archive bit set to: {}".format(book.id, vals['value']))
            if is_archived:
                kobo_sync_status.remove_synced_book(book.id)
            return ""
        elif param == 'read_status':
            ret = helper.edit_book_read_status(book.id, vals['value'] == "True")
            if ret:
                return ret, 400
        elif param.startswith("custom_column_"):
            new_val = dict()
            new_val[param] = vals['value']
            edit_single_cc_data(book.id, book, param[14:], new_val)
            # ToDo: Very hacky find better solution
            if vals['value'] in ["True", "False"]:
                ret = ""
            else:
                ret = Response(json.dumps({'success': True, 'newValue': vals['value']}),
                               mimetype='application/json')
            metadata_changed = True
            log_key = param
            log_value = vals.get('value', '')
        else:
            return _("Parameter not found"), 400
        helper.mark_book_modified(book, set_dirty=metadata_changed, metadata_only=True)

        with helper.files_follow_rollback(book):
            calibre_db.session.commit()
        # revert change for sort if automatic fields link is deactivated
        if param == 'title' and vals.get('checkT') == "false":
            book.sort = sort_param
            calibre_db.session.commit()

        if metadata_changed and log_key is not None:
            try:
                payload = {log_key: log_value}
                payload.setdefault('title', book.title)
                payload.setdefault('authors', ' & '.join([a.name for a in book.authors]))
                payload['_cwa_meta'] = {
                    'modify_date': True,
                    'change_count': 1,
                    'has_content': log_value != '',
                    'timestamp': datetime.now().isoformat()
                }

                now = datetime.now()
                os.makedirs(constants.CWA_METADATA_CHANGE_LOGS_DIR, exist_ok=True)
                log_path = os.path.join(
                    constants.CWA_METADATA_CHANGE_LOGS_DIR,
                    f'{now.strftime("%Y%m%d%H%M%S")}-{book.id}.json')
                with open(log_path, 'w', encoding='utf-8') as f:
                    json.dump(payload, f, indent=4, ensure_ascii=False)
                log.debug(f"Created metadata change log for book {book.id} with changes: {list(payload.keys())}")
            except Exception as e:
                log.error_or_exception(f"Failed to write metadata change log for book {book.id}: {e}")
    except (OperationalError, IntegrityError, StaleDataError, InvalidRequestError) as e:
        calibre_db.session.rollback()
        log.error_or_exception("Database error: {}".format(e))
        ret = Response(json.dumps({'success': False,
                                   'msg': 'Database error: {}'.format(e.orig if hasattr(e, "orig") else e)}),
                       mimetype='application/json')
    return ret


@editbook.route("/ajax/sort_value/<field>/<int:bookid>")
@user_login_required
def get_sorted_entry(field, bookid):
    if field in ['title', 'authors', 'sort', 'author_sort']:
        # allow_show_hidden=True so the sort-value AJAX endpoint mirrors
        # the metadata-edit page's access (#319 pushback): editing a user's
        # own hidden book must work end-to-end, including the live sort
        # value preview that fires while typing the title/authors fields.
        book = calibre_db.get_filtered_book(bookid, allow_show_hidden=True)
        if book:
            if field == 'title':
                return json.dumps({'sort': book.sort})
            elif field == 'authors':
                return json.dumps({'author_sort': book.author_sort})
            if field == 'sort':
                return json.dumps({'sort': book.title})
            if field == 'author_sort':
                return json.dumps({'authors': " & ".join([a.name for a in calibre_db.order_authors([book])])})
    return ""


@editbook.route("/ajax/simulatemerge", methods=['POST'])
@user_login_required
@edit_required
def simulate_merge_list_book():
    vals = request.get_json().get('Merge_books')
    if vals:
        to_book = calibre_db.get_book(vals[0]).title
        vals.pop(0)
        if to_book:
            from_book = []
            for book_id in vals:
                from_book.append(calibre_db.get_book(book_id).title)
            return json.dumps({'to': to_book, 'from': from_book})
    return ""


@editbook.route("/ajax/displayselectedbooks", methods=['POST'])
@user_login_required
@edit_required
def display_selected_books():
    vals = request.get_json().get('selections')
    books = []
    if vals:
        for book_id in vals:
            books.append(calibre_db.get_book(book_id).title)
        return json.dumps({'books': books})
    return ""

@editbook.route("/ajax/archiveselectedbooks", methods=['POST'])
@login_required_if_no_ano
@edit_required
def archive_selected_books():
    vals = request.get_json().get('selections')
    state = request.get_json().get('archive')
    if vals:
        for book_id in vals:
            is_archived = change_archived_books(book_id, state,
                                                message="Book {} archive bit set to: {}".format(book_id, state))
            if is_archived:
                kobo_sync_status.remove_synced_book(book_id)
        return json.dumps({'success': True})
    return ""

@editbook.route("/ajax/deleteselectedbooks", methods=['POST'])
@user_login_required
@edit_required
def delete_selected_books():
    vals = request.get_json().get('selections')
    if vals:
        for book_id in vals:
            delete_book_from_table(book_id, "", True, skip_cache_invalidation=True)
        _refresh_duplicate_cache_after_delete(vals)
        _queue_duplicate_scan_after_change(vals)
        return json.dumps({'success': True})
    return ""

@editbook.route("/ajax/readselectedbooks", methods=['POST'])
@user_login_required
@edit_required
def read_selected_books():
    vals = request.get_json().get('selections')
    markAsRead = request.get_json().get('markAsRead')
    if vals:
        marked_read = []
        try:
            for book_id in vals:
                if (helper.edit_book_read_status(book_id, markAsRead, sync_hardcover=False) == ""
                        and markAsRead):
                    marked_read.append(book_id)

        except (OperationalError, IntegrityError, StaleDataError) as e:
            calibre_db.session.rollback()
            log.error_or_exception("Database error: {}".format(e))
        # One Hardcover task for the selection, not one per book (#2289).
        helper.queue_hardcover_mark_read(marked_read)

        return json.dumps({'success': True})
    return ""


@editbook.route("/ajax/mergebooks", methods=['POST'])
@user_login_required
@edit_required
def merge_list_book():
    payload = request.get_json()
    vals = payload.get('Merge_books')
    overwrite_formats = [f.upper() for f in payload.get('overwrite_formats', [])]
    to_file = list()
    if vals:
        # load all formats from target book
        to_book = calibre_db.get_book(vals[0])
        vals.pop(0)
        if to_book:
            target_formats_changed = False
            for file in to_book.data:
                to_file.append(file.format)
            to_name = helper.get_valid_filename(to_book.title,
                                                chars=96) + ' - ' + helper.get_valid_filename(to_book.authors[0].name,
                                                                                              chars=96)
            for book_id in vals:
                from_book = calibre_db.get_book(book_id)
                if from_book:
                    for element in from_book.data:
                        filepath_new = os.path.normpath(os.path.join(config.get_book_path(),
                                                                     to_book.path,
                                                                     to_name + "." + element.format.lower()))
                        filepath_old = os.path.normpath(os.path.join(config.get_book_path(),
                                                                     from_book.path,
                                                                     element.name + "." + element.format.lower()))
                        if element.format not in to_file:
                            copyfile(filepath_old, filepath_new)
                            to_book.data.append(db.Data(to_book.id,
                                                        element.format,
                                                        element.uncompressed_size,
                                                        to_name))
                            to_file.append(element.format)
                            target_formats_changed = True
                        elif element.format in overwrite_formats:
                            # Replace keeper's existing format file and update its size
                            copyfile(filepath_old, filepath_new)
                            for data_entry in to_book.data:
                                if data_entry.format == element.format:
                                    data_entry.uncompressed_size = element.uncompressed_size
                                    target_formats_changed = True
                                    break
                    delete_book_from_table(from_book.id, "", True, skip_cache_invalidation=True)
            if target_formats_changed:
                # Format availability and Size are rendered into Kobo
                # entitlements, so every add/overwrite must advance the same
                # cursor provenance as ordinary metadata edits.
                helper.mark_book_modified(to_book)
            calibre_db.session.commit()
            _refresh_duplicate_cache_after_delete([to_book.id] + vals)
            _queue_duplicate_scan_after_change([to_book.id] + vals)
            return json.dumps({'success': True})
    return ""


def _invalidate_duplicate_cache():
    try:
        from cps.cwa_db_loader import load_cwa_db

        load_cwa_db().CWA_DB().invalidate_duplicate_cache()
    except Exception as e:
        log.error("Failed to invalidate duplicate cache after deletion: %s", str(e))


def _refresh_duplicate_cache_after_delete(book_ids):
    """Recompute only the duplicate groups the given books belonged to.

    Rebuilding every group here loaded the whole library's duplicates inside
    the request, once per deleted book, and blocked the worker on large
    libraries (#2751). The incremental merge reads each book's group members
    from its key rows before dropping the rows of books that no longer exist,
    so a batch must call it once after all its deletes rather than delete key
    rows book by book. If it fails, the cache is marked stale instead.
    """
    try:
        from cps.duplicate_index import merge_affected_groups_into_cache
        from cps.cwa_db_loader import load_cwa_db

        merge_affected_groups_into_cache(
            book_ids, load_cwa_db().CWA_DB().cwa_settings, preserve_pending=True
        )
    except Exception as e:
        log.warning(
            "Failed to refresh duplicate index/cache after deleting books %s: %s",
            list(book_ids),
            str(e),
        )
        _invalidate_duplicate_cache()


def _queue_duplicate_scan_after_change(book_ids=None):
    """Queue a debounced duplicate scan after manual changes."""
    try:
        from cps.cwa_db_loader import load_cwa_db
        CWA_DB = load_cwa_db().CWA_DB
        from .cwa_functions import queue_debounced_duplicate_scan

        cwa_db = CWA_DB()
        delay_seconds = int(cwa_db.cwa_settings.get('duplicate_scan_debounce_seconds', 30))
        delay_seconds = max(10, min(600, delay_seconds))
        result = queue_debounced_duplicate_scan(delay_seconds=delay_seconds, book_ids=book_ids or [])
        if result.get("skipped"):
            log.debug("Duplicate scan scheduling skipped after change: %s", result.get("reason"))
    except Exception as e:
        log.error("Failed to queue duplicate scan after change: %s", str(e))


@editbook.route("/ajax/xchange", methods=['POST'])
@user_login_required
@edit_required
def table_xchange_author_title():
    vals = request.get_json().get('xchange')
    edited_books_id = False
    if vals:
        for val in vals:
            modify_date = False
            book = calibre_db.get_book(val)
            authors = book.title
            book.authors = calibre_db.order_authors([book])
            author_names = []
            for authr in book.authors:
                author_names.append(authr.name.replace('|', ','))

            title_change = handle_title_on_edit(book, " ".join(author_names))
            input_authors, author_change = handle_author_on_edit(book, authors)
            if author_change or title_change:
                edited_books_id = book.id
                modify_date = True

            if config.config_use_google_drive:
                gdriveutils.updateGdriveCalibreFromLocal()

            if edited_books_id:
                rename_error = helper.update_dir_structure(edited_books_id, config.get_book_path(), input_authors[0])
                if rename_error:
                    calibre_db.session.rollback()
                    log.error("Swapping title and author of book %s failed: %s", edited_books_id, rename_error)
                    return json.dumps({'success': False})
            if modify_date:
                helper.mark_book_modified(book, metadata_only=True)
            try:
                with helper.files_follow_rollback(book):
                    calibre_db.session.commit()
            except (OperationalError, IntegrityError, StaleDataError) as e:
                log.error_or_exception("Database error: {}".format(e))
                return json.dumps({'success': False})

            if config.config_use_google_drive:
                gdriveutils.updateGdriveCalibreFromLocal()
        return json.dumps({'success': True})
    return ""


def _commit_edited_book(book, request_start):
    try:
        with metadata_db_write_lock():
            calibre_db.session.merge(book)
            calibre_db.session.commit()
        log.debug("[edit_book] db commit ok book_id=%s duration=%.3fs", book.id, time.monotonic() - request_start)
    except InvalidRequestError as e:
        # Recover from closed/invalid transaction by recreating the session and retrying once
        log.warning("Edit book transaction invalid, retrying commit: %s", e)
        try:
            calibre_db.session.rollback()
        except Exception:
            pass
        try:
            calibre_db.session.close()
        except Exception:
            pass
        calibre_db.session = None
        calibre_db.ensure_session()
        with metadata_db_write_lock():
            calibre_db.session.merge(book)
            calibre_db.session.commit()
        log.debug("[edit_book] db commit retry ok book_id=%s duration=%.3fs", book.id, time.monotonic() - request_start)


def do_edit_book(book_id, upload_formats=None):
    request_start = time.monotonic()
    log.debug("[edit_book] start book_id=%s user=%s upload_formats=%s", book_id, getattr(current_user, "name", "unknown"), bool(upload_formats))
    modify_date = False
    edit_error = False
    refresh_cover_thumbnail_after_commit = False
    cover_stage = None
    moved_files = None

    # allow_show_hidden=True: the metadata-save POST must succeed against
    # a user's own hidden book — droM4X reported the metadata icon on
    # hidden book detail pages bouncing as "unavailable" (#319 pushback).
    # Hidden is a per-user listing exclusion, not an access revocation.
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True, allow_show_hidden=True)
    # Book not found
    if not book:
        flash(_("Oops! Selected book is unavailable. File does not exist or is not accessible"),
              category="error")
        return redirect(url_for("web.index"))

    previous_cover_metadata = (book.has_cover, book.last_modified)

    to_save = request.form.to_dict()

    try:
        title_change = False
        author_change = False
        title_author_error = None
        input_authors = [author.name for author in book.authors]

        # Stage 1: Apply title/author changes before touching the remaining metadata fields.
        if "title" in to_save:
            title_change = handle_title_on_edit(book, to_save["title"])

        if not upload_formats:
            new_input_authors, author_change = handle_author_on_edit(book, to_save["authors"])
            if author_change:
                input_authors = new_input_authors
            # Keep the filesystem path in sync before staging relationship-heavy metadata.
            if title_change or author_change:
                title_author_error = helper.update_dir_structure(book.id, config.get_book_path(), input_authors[0])
                if title_author_error:
                    flash(title_author_error, category="error")
                    calibre_db.session.rollback()
                    return render_edit_book(book_id)
                # Anything below can still fail; the files then go back.
                moved_files = helper.book_files_place(book)
                modify_date = True
            modify_date |= edit_book_ratings(to_save, book)
        else:
            to_save, edit_error, format_written = upload_book_formats(upload_formats, book, book_id, book.has_cover)
            modify_date |= format_written

        cover_upload_success = upload_cover(request, book)
        if cover_upload_success or to_save.get("format_cover"):
            cover_stage = cover_upload_success or cover_stage
            book.has_cover = 1
            modify_date = True

        if to_save.get("cover_url"):
            if not current_user.role_edit():
                edit_error = True
                flash(_("User has no rights to upload cover"), category="error")
            elif _book_cover_is_locked(book.id):
                # Resolves janeczku/calibre-web#2165 (8 hearts):
                # users explicitly opt-in to a cover lock from the focused
                # cover-picker page; once set, the metadata-fetch save path
                # must not silently replace the cover with whatever the
                # last picked record carried.
                edit_error = True
                flash(_("Cover is locked. Unlock it on the cover-picker page first."), category="error")
            elif to_save["cover_url"].endswith('/static/generic_cover.svg'):
                book.has_cover = 0
            else:
                cover_start = time.monotonic()
                # parallel.run_blocking, not a bare call: the download is a
                # blocking socket read on the request greenlet, and gevent
                # runs unpatched, so a slow cover CDN froze every other user's
                # page load for the whole read timeout (fork #1111).
                #
                # copy_current_request_context is load-bearing, not decoration:
                # save_cover_from_url returns flask_babel `_("...")` on all of
                # its error paths, and off-context gettext does not raise — it
                # silently returns the English msgid. Without this wrapper every
                # non-English user gets "Error Downloading Cover" in English.
                result, error = parallel.run_blocking(copy_current_request_context(partial(
                    helper.save_cover_from_url, to_save["cover_url"].strip(), book.path)))
                if result:
                    if cover_stage is not None:
                        cover_stage.discard()
                    cover_stage = result
                    book.has_cover = 1
                    modify_date = True
                    log.debug("[edit_book] cover staged book_id=%s duration=%.3fs", book.id, time.monotonic() - cover_start)
                else:
                    log.warning("[edit_book] cover save failed book_id=%s duration=%.3fs error=%s", book.id, time.monotonic() - cover_start, error)
                    edit_error = True
                    flash(error, category="error")

        # Stage 2: Apply the remaining metadata changes to the database session.
        modify_date |= edit_book_series_index(to_save.get("series_index"), book)
        modify_date |= edit_book_comments(Markup(to_save.get('comments')).unescape(), book)

        input_identifiers = identifier_list(to_save, book)
        modification, warning = modify_identifiers(input_identifiers, book.identifiers, calibre_db.session)
        if warning:
            flash(_("Identifiers are not Case Sensitive, Overwriting Old Identifier"), category="warning")
        modify_date |= modification

        modify_date |= edit_book_tags(to_save.get('tags'), book)
        modify_date |= edit_book_series(to_save.get("series"), book)
        modify_date |= edit_book_publisher(to_save.get('publisher'), book)

        try:
            invalid = []
            modify_date |= edit_book_languages(to_save.get('languages'), book, upload_mode=upload_formats, invalid=invalid)
            if invalid:
                for lang in invalid:
                    flash(_("'%(langname)s' is not a valid language", langname=lang), category="warning")
        except ValueError as e:
            flash(str(e), category="error")
            edit_error = True

        modify_date |= edit_all_cc_data(book_id, book, to_save)

        # Stored in app.db, so the book itself is not marked as modified.
        if not hardcover_exclusions.save(book_id, {
            "annotations": "blacklist_annotations" in to_save,
            "reading_progress": "blacklist_reading_progress" in to_save,
        }):
            flash(_("The Hardcover settings could not be saved"), category="error")

        previous_pubdate = book.pubdate
        if to_save.get("pubdate"):
            try:
                # Accept year-only ("2020") and year-month ("2020-05") in
                # addition to full dates; missing parts default to Jan 1st
                # (issue #472).
                book.pubdate = parse_partial_pubdate(to_save["pubdate"])
            except ValueError as e:
                book.pubdate = db.Books.DEFAULT_PUBDATE
                flash(str(e), category="error")
                edit_error = True
        else:
            book.pubdate = db.Books.DEFAULT_PUBDATE
        modify_date |= book.pubdate != previous_pubdate

        # Stage 3: Commit all changes to the database.
        if modify_date:
            # A replaced file has to reach a Kobo that holds the book; a new cover or
            # title reaches it without the book being unloaded there.
            helper.mark_book_modified(book, metadata_only=not upload_formats)

        # Hold the process-shared metadata.db write lock for the
        # duration of the commit. Coordinates with the ingest_processor
        # subprocess so concurrent imports cannot poison the commit
        # with apsw.BusyError on filesystems with unreliable POSIX
        # locks (mergerfs, SMB, NFS). See fork issue #192.
        _commit_edited_book(book, request_start)

        if cover_stage is not None:
            published, publish_error = cover_stage.publish()
            if not published:
                cover_stage.discard()
                cover_stage = None
                book.has_cover, book.last_modified = previous_cover_metadata
                try:
                    with metadata_db_write_lock():
                        calibre_db.session.merge(book)
                        calibre_db.session.commit()
                except Exception as compensation_error:
                    log.error_or_exception(
                        "Cover metadata compensation failed for book %s after "
                        "publish failure %s: %s",
                        book.id,
                        publish_error,
                        compensation_error,
                    )
                    try:
                        calibre_db.session.rollback()
                    except Exception:
                        pass
                flash(_("Cover-file is not a valid image file, or could not be stored"), category="error")
                return redirect(url_for('web.show_book', book_id=book.id))
            cover_stage = None
            refresh_cover_thumbnail_after_commit = True

        if refresh_cover_thumbnail_after_commit:
            # Without a replaced file the Kobos keep their record of this book:
            # cleared, the book would count as new there and be loaded again.
            if upload_formats:
                try:
                    from . import kobo_sync_status
                    kobo_sync_status.remove_synced_book(book.id, all=True)
                except Exception as ex:
                    log.error_or_exception("Failed to invalidate Kobo cover state for book %s: %s",
                                           book.id, ex)
            try:
                helper.replace_cover_thumbnail_cache(
                    book.id,
                    book_path=book.path,
                    last_modified=book.last_modified,
                )
            except Exception as ex:
                log.error_or_exception("Failed to replace cover thumbnail cache for book %s: %s",
                                       book.id, ex)

        # CWA: Export of changed Metadata after commit, to avoid race conditions with folder renames
        # Only create log if there were actual meaningful metadata changes
        try:
            # Define metadata fields that represent actual content changes
            metadata_fields = {
                'title', 'authors', 'series', 'series_index', 'tags', 'comments',
                'cover_url', 'pubdate', 'publisher', 'languages', 'rating'
            }

            # Filter to meaningful metadata changes (including empty values for legitimate clearing)
            # but exclude pure form artifacts
            meaningful_changes = {}
            for key, value in to_save.items():
                if (key in metadata_fields and
                    value is not None and
                    key not in ['csrf_token', 'book_format']):
                    meaningful_changes[key] = value

            # Also include custom column changes (including empty values)
            custom_column_changes = {k: v for k, v in to_save.items()
                                   if k.startswith('custom_column_') and v is not None}
            meaningful_changes.update(custom_column_changes)

            # Create log if we have actual database changes (modify_date=True)
            # OR if this appears to be a metadata fetch with content (non-empty meaningful_changes)
            should_create_log = (modify_date or
                               (meaningful_changes and any(v != '' for v in meaningful_changes.values())))

            if should_create_log:
                payload = dict(meaningful_changes)
                payload.setdefault('title', book.title)
                payload.setdefault('authors', ' & '.join([a.name for a in book.authors]))

                # Add source information for debugging
                payload['_cwa_meta'] = {
                    'modify_date': modify_date,
                    'change_count': len(meaningful_changes),
                    'has_content': any(v != '' for v in meaningful_changes.values()),
                    'timestamp': datetime.now().isoformat()
                }

                now = datetime.now()
                os.makedirs(constants.CWA_METADATA_CHANGE_LOGS_DIR, exist_ok=True)
                log_path = os.path.join(
                    constants.CWA_METADATA_CHANGE_LOGS_DIR,
                    f'{now.strftime("%Y%m%d%H%M%S")}-{book.id}.json')
                with open(log_path, 'w', encoding='utf-8') as f:
                    json.dump(payload, f, indent=4, ensure_ascii=False)
                log.debug(f"Created metadata change log for book {book.id} with changes: {list(meaningful_changes.keys())}")
            else:
                log.debug(f"Skipped metadata change log for book {book.id} - no meaningful changes detected (modify_date={modify_date}, changes={list(meaningful_changes.keys())})")
        except Exception as e:
            log.error_or_exception(f"Failed to write metadata change log for book {book.id}: {e}")

        # Stage 4: Post-commit operations.
        if config.config_use_google_drive:
            gdriveutils.updateGdriveCalibreFromLocal()

        if not edit_error and not title_author_error and cover_upload_success is not False:
            flash(_("Metadata successfully updated"), category="success")
            if modify_date:
                _queue_duplicate_scan_after_change([book.id])

        if upload_formats:
            return Response(json.dumps({"location": url_for('edit-book.show_edit_book', book_id=book_id)}), mimetype='application/json')

        if "detail_view" in to_save:
            return redirect(url_for('web.show_book', book_id=book.id))
        else:
            return render_edit_book(book_id)

    except (ValueError, OperationalError, IntegrityError, StaleDataError, InterfaceError, InvalidRequestError) as e:
        log.error_or_exception("Database or Value error: {}".format(e))
        calibre_db.session.rollback()
        if moved_files:
            helper.return_files_to_catalog_place(moved_files)
        if cover_stage is not None:
            cover_stage.discard()
            book.has_cover, book.last_modified = previous_cover_metadata
        flash(_("Oops! Database Error: %(error)s.", error=e.orig if hasattr(e, "orig") else e), category="error")
        return redirect(url_for('web.show_book', book_id=book.id))
    except Exception as ex:
        log.error_or_exception(ex)
        calibre_db.session.rollback()
        if moved_files:
            helper.return_files_to_catalog_place(moved_files)
        if cover_stage is not None:
            cover_stage.discard()
            book.has_cover, book.last_modified = previous_cover_metadata
        flash(_("Error editing book: {}".format(ex)), category="error")
        return redirect(url_for('web.show_book', book_id=book.id))


def merge_metadata(book, meta, to_save):
    if meta.cover:
        to_save['cover_format'] = meta.cover
    for s_field, m_field in [
            ('tags', 'tags'), ('authors', 'author'), ('series', 'series'),
            ('series_index', 'series_id'), ('languages', 'languages'),
            ('title', 'title'), ('comments', 'description')]:
        try:
            val = None if len(getattr(book, s_field)) else getattr(meta, m_field, '')
        except TypeError:
            val = None if len(str(getattr(book, s_field))) else getattr(meta, m_field, '')
        if val:
            to_save[s_field] = val


def identifier_list(to_save, book):
    """Generate a list of Identifiers from form information"""
    id_type_prefix = 'identifier-type-'
    id_val_prefix = 'identifier-val-'
    result = []
    rows = {}
    for key, value in to_save.items():
        if key.startswith(id_type_prefix):
            row_id = key[len(id_type_prefix):]
            rows.setdefault(row_id, {})['type'] = value
        elif key.startswith(id_val_prefix):
            row_id = key[len(id_val_prefix):]
            rows.setdefault(row_id, {})['val'] = value
    for row in rows.values():
        id_type = (row.get('type') or "").strip()
        id_val = (row.get('val') or "").strip()
        if not id_type or not id_val:
            continue
        if id_val.startswith("data:"):
            id_val, __, __ = str.partition(id_val, ",")
        result.append(db.Identifiers(id_val, id_type, book.id))
    return result


def _same_name(column, name):
    """Match ``name`` whatever its case or accents.

    "_" and "%" are ordinary characters in a name. Left as wildcards, adding
    the tag "to_read" found "to-read" and renamed it on every book.
    """
    escaped = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return func.lower(column).ilike(escaped, escape="\\")


def select_existing_author(candidates, in_aut):
    """Pick the existing author that ``in_aut`` refers to, from a candidate set.

    The author lookup in :func:`prepare_authors` filters with
    ``_same_name(db.Authors.name, in_aut)``. The registered ``lower``
    SQLite UDF is ``unidecode.unidecode(s.lower())`` (see ``cps/db.py``), so it
    strips accents and transliterates: "Pólya" and "Polya" both fold to
    "polya"; "姚尧" and "妖妖" both fold to "yao yao". Those are *distinct*
    authors in Calibre, so the filter can return several genuinely-different
    rows. A blind ``.first()`` then picks an arbitrary transliteration twin and
    the caller renames it onto ``in_aut`` — colliding with the real author's
    existing ``authors.name`` UNIQUE constraint and failing every metadata edit
    on the affected book (janeczku/calibre-web #3403).

    Resolution order, so a transliteration twin is never chosen for a rename:
      1. An exact-name match — that author already *is* ``in_aut``; nothing to
         rename, no collision possible.
      2. A true case-only variant (Unicode casefold equality, which does NOT
         strip accents) — preserves the legitimate "adopt the new casing"
         rename, e.g. "Stephen King" -> "stephen king".
      3. Deterministic fallback to the first candidate — covers the legitimate
         single-author accent correction (DB has only "Polya", user types
         "Pólya"): there is no twin to collide with, so renaming is correct.

    Returns the chosen ``db.Authors`` row, or ``None`` when ``candidates`` is
    empty.
    """
    if not candidates:
        return None
    for cand in candidates:
        if cand.name == in_aut:
            return cand
    for cand in candidates:
        if cand.name.casefold() == in_aut.casefold():
            return cand
    return candidates[0]


def _own_sort_token(parts, candidates, other_sorts):
    """Index of the author_sort token that belongs to the edited author, or None.

    candidates are the author's possible tokens, most specific first. A token
    equal to another author's sort on the same book is theirs, one per author.
    """
    claimed = {}
    for sort in other_sorts:
        claimed[sort] = claimed.get(sort, 0) + 1
    for candidate in candidates:
        skip = claimed.get(candidate, 0)
        for index, part in enumerate(parts):
            if part.strip() == candidate:
                if skip:
                    skip -= 1
                else:
                    return index
    return None


def prepare_authors(authr):
    input_authors = helper.uniq([author.strip().replace(',', '|') for author in authr.split('&')])
    if input_authors == ['']:
        input_authors = [_('Unknown')]

    renamed = set()
    for name in input_authors:
        # SQLite's lower UDF strips accents. Prefer the exact name or a real
        # case variant before renaming an existing row (#3403).
        candidates = calibre_db.session.query(db.Authors).filter(
            _same_name(db.Authors.name, name)).all()
        author = select_existing_author(candidates, name)
        if author is None or name == author.name:
            continue

        # A book's author_sort holds one token per author. This author's token
        # is its custom sort or, on older books, its generated sort. Missing it
        # leaves a stale token and the author loses their place in the book's
        # author order. Another author on the same book can hold an equal token
        # (a shared house name, or a custom sort that matches this author's
        # generated one); tokens those authors still need are left alone, and
        # only one token, this author's own, is replaced.
        generated_sort = helper.get_sorted_author(author.name.replace('|', ','))
        candidates = [sort for sort in dict.fromkeys((
            author.sort, generated_sort, helper.invert_author_name(author.name.replace('|', ',')))) if sort]
        create_objects_for_addition(author, name, 'author')
        books = calibre_db.session.query(db.Books).filter(
            db.Books.authors.any(db.Authors.id == author.id)).all()
        for book in books:
            if book.author_sort:
                parts = book.author_sort.split('&')
                index = _own_sort_token(parts, candidates, [
                    other.sort for other in book.authors if other is not None and other.id != author.id])
                if index is not None:
                    parts[index] = parts[index].replace(parts[index].strip(), author.sort, 1)
                    book.author_sort = '&'.join(parts)
        # Paths belong to individual books. An author folder can contain books
        # by a different author whose name sanitizes to the same directory.
        # Only the caller editing a book may move that book's files.
        renamed.add(name)

    return input_authors, renamed


def _library_author_sort(author):
    """This author's sort name, filed as written when the library asks for it (#3062).

    An author has one sort name, so their other books follow. A sort name that
    isn't just the name reordered was chosen by somebody and stays.
    """
    name = author.name.replace('|', ',')
    if (getattr(config, 'config_author_sort_as_written', False) is True
            and author.sort != name and has_same_words(author.sort, name)):
        old, author.sort = author.sort, name
        for book in calibre_db.session.query(db.Books).filter(
                db.Books.authors.any(db.Authors.id == author.id)).all():
            book.author_sort = replace_author_sort(book.author_sort, old, name)
    return author.sort


def prepare_authors_on_upload(title, authr):
    if title != _('Unknown') and authr != _('Unknown'):
        entry = calibre_db.check_exists_book(authr, title)
        if entry:
            log.info("Uploaded book probably exists in library")
            flash(_("Uploaded book probably exists in the library, consider to change before upload new: ")
                  + Markup(render_title_template('book_exists_flash.html', entry=entry)), category="warning")

    input_authors, _renamed = prepare_authors(authr)

    sort_authors_list = list()
    db_author = None
    for inp in input_authors:
        # stored_author = calibre_db.session.query(db.Authors).filter(db.Authors.name == inp).first()
        # Same accent-folding lookup as prepare_authors: disambiguate so an
        # upload by one author isn't attached to a transliteration twin (#3403).
        stored_author = select_existing_author(
            calibre_db.session.query(db.Authors).filter(
                _same_name(db.Authors.name, inp)).all(),
            inp)
        if not stored_author:
            if not db_author:
                db_author = db.Authors(inp, helper.get_sorted_author(inp), "")
                calibre_db.session.add(db_author)
                calibre_db.session.commit()
            sort_author = helper.get_sorted_author(inp)
        else:
            if not db_author:
                db_author = stored_author
            sort_author = _library_author_sort(stored_author)
        sort_authors_list.append(sort_author)
    sort_authors = ' & '.join(sort_authors_list)
    return sort_authors, input_authors, db_author


def create_book_on_upload(modify_date, meta):
    title = meta.title
    authr = meta.author
    sort_authors, input_authors, db_author = prepare_authors_on_upload(title, authr)

    title_dir = helper.get_valid_filename(title, chars=96)
    author_dir = helper.get_valid_filename(db_author.name, chars=96)

    # combine path and normalize path from Windows systems
    path = os.path.join(author_dir, title_dir).replace('\\', '/')

    try:
        pubdate = datetime.strptime(meta.pubdate[:10], "%Y-%m-%d")
    except ValueError:
        pubdate = datetime(101, 1, 1)

    # Calibre adds books with utc as timezone
    db_book = db.Books(title, "", sort_authors, datetime.now(timezone.utc), pubdate,
                       '1', datetime.now(timezone.utc), path, meta.cover, db_author, [], "")

    modify_date |= modify_database_object(input_authors, db_book.authors, db.Authors, calibre_db.session,
                                          'author')

    # Add series_index to book
    modify_date |= edit_book_series_index(meta.series_id, db_book)

    # add languages
    invalid = []
    modify_date |= edit_book_languages(meta.languages, db_book, upload_mode=True, invalid=invalid)
    if invalid:
        for lang in invalid:
            flash(_("'%(langname)s' is not a valid language", langname=lang), category="warning")

    # handle tags
    modify_date |= edit_book_tags(meta.tags, db_book)

    # handle publisher
    modify_date |= edit_book_publisher(meta.publisher, db_book)

    # handle series
    modify_date |= edit_book_series(meta.series, db_book)

    # Add file to book
    file_size = os.path.getsize(meta.file_path)
    db_data = db.Data(db_book, meta.extension.upper()[1:], file_size, title_dir)
    db_book.data.append(db_data)
    calibre_db.session.add(db_book)

    # flush content, get db_book.id available
    calibre_db.session.flush()

    # Handle identifiers now that db_book.id is available
    identifier_list = []
    for type_key, type_value in meta.identifiers:
        identifier_list.append(db.Identifiers(type_value, type_key, db_book.id))
    modification, warning = modify_identifiers(identifier_list, db_book.identifiers, calibre_db.session)
    if warning:
        flash(_("Identifiers are not Case Sensitive, Overwriting Old Identifier"), category="warning")
    modify_date |= modification

    return db_book, input_authors, title_dir


def file_handling_on_upload(requested_file):
    # check if file extension is correct
    allowed_extensions = config.config_upload_formats.split(',')
    if requested_file:
        if config.config_check_extensions and allowed_extensions != ['']:
            if not validate_mime_type(requested_file, allowed_extensions):
                flash(_("File type isn't allowed to be uploaded to this server"), category="error")
                return None, Response(json.dumps({"location": url_for("web.index")}), mimetype='application/json')
    if '.' in requested_file.filename:
        file_ext = requested_file.filename.rsplit('.', 1)[-1].lower()
        if file_ext not in allowed_extensions and '' not in allowed_extensions:
            flash(
                _("File extension '%(ext)s' is not allowed to be uploaded to this server",
                  ext=file_ext), category="error")
            return None, Response(json.dumps({"location": url_for("web.index")}), mimetype='application/json')
    else:
        flash(_('File to be uploaded must have an extension'), category="error")
        return None, Response(json.dumps({"location": url_for("web.index")}), mimetype='application/json')

    # extract metadata from file
    try:
        meta = uploader.upload(requested_file, config.config_rarfile_location)
    except (IOError, OSError):
        log.error("File %s could not saved to temp dir", requested_file.filename)
        flash(_("File %(filename)s could not saved to temp dir",
                filename=requested_file.filename), category="error")
        return None, Response(json.dumps({"location": url_for("web.index")}), mimetype='application/json')
    return meta, None


def move_coverfile(meta, db_book):
    # move cover to final directory, including book id
    if meta.cover:
        cover_file = meta.cover
    else:
        cover_file = os.path.join(constants.STATIC_DIR, 'generic_cover.svg')
    new_cover_path = os.path.join(config.get_book_path(), db_book.path)
    try:
        os.makedirs(new_cover_path, exist_ok=True)
        copyfile(cover_file, os.path.join(new_cover_path, "cover.jpg"))
        if meta.cover:
            os.unlink(meta.cover)
    except OSError as e:
        log.error("Failed to move cover file %s: %s", new_cover_path, e)
        flash(_("Failed to Move Cover File %(file)s: %(error)s", file=new_cover_path,
                error=e),
              category="error")


class _DeletedBookFileRef:
    """Plain-value stand-in for a just-deleted Book, used by the files-last cleanup
    in delete_book_from_table so it never reads an expired/detached ORM instance
    (data-safety, D3-sibling). delete_whole_book runs intermediate commits that
    expire + detach the real ``book``; a whole-book helper.delete_book reads only
    ``.id`` and ``.path``, so we capture those as plain values before the DB delete
    and hand the cleanup this object."""
    __slots__ = ("id", "path")

    def __init__(self, book_id, path):
        self.id = book_id
        self.path = path


def delete_whole_book(book_id, book):
    # Capture a tombstone for every Kobo-synced user BEFORE we touch
    # any of the metadata.db / app.db rows. The Kobo protocol needs the
    # book's UUID to address the archived ChangedEntitlement on the device;
    # once
    # the book row is gone there is no way to recover it. Sync handler
    # consumes these on the next sync and tells each affected device to
    # archive its local copy. Without this, hard-deleted books linger on
    # synced devices forever.
    try:
        kobo_sync_status.record_book_deletion(book_id, getattr(book, "uuid", None))
    except Exception as e:
        # Tombstone capture is best-effort; a failure here must not
        # block the user's delete action. Worst case: the device keeps
        # the orphan (same as pre-fix behavior), no data loss.
        log.warning("Could not record kobo deletion tombstone for book %s: %s", book_id, e)

    # Delete every per-user-book row (shelves, read status, annotations,
    # Kobo state, downloads…) through the single enumerator (D4). The
    # annotation-backup snapshots are deliberately retained — they're the
    # recovery path for an accidental delete; retention keeps managing them.
    user_book_data.purge_user_book_data(book_id=book_id, remove_backup_files=False)
    ub.session.query(ub.BookOriginalFilename).filter(ub.BookOriginalFilename.book_id == book_id).delete()
    ub.session_commit()

    # check if only this book links to:
    # author, language, series, tags, custom columns
    modify_database_object([''], book.authors, db.Authors, calibre_db.session, 'author')
    modify_database_object([u''], book.tags, db.Tags, calibre_db.session, 'tags')
    modify_database_object([u''], book.series, db.Series, calibre_db.session, 'series')
    modify_database_object([u''], book.languages, db.Languages, calibre_db.session, 'languages')
    modify_database_object([u''], book.publishers, db.Publishers, calibre_db.session, 'publishers')

    cc = calibre_db.session.query(db.CustomColumns). \
        filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()
    for c in cc:
        cc_string = "custom_column_" + str(c.id)
        if not c.is_multiple:
            if len(getattr(book, cc_string)) > 0:
                if c.datatype == 'bool' or c.datatype == 'integer' or c.datatype == 'float':
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    log.debug('remove ' + str(c.id))
                    calibre_db.session.delete(del_cc)
                    calibre_db.session.commit()
                elif c.datatype == 'rating':
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    if len(del_cc.books) == 0:
                        log.debug('remove ' + str(c.id))
                        calibre_db.session.delete(del_cc)
                        calibre_db.session.commit()
                else:
                    del_cc = getattr(book, cc_string)[0]
                    getattr(book, cc_string).remove(del_cc)
                    # text/enumeration values are shared between books: only drop an orphaned row
                    if c.datatype in ('int', 'datetime', 'comments') or len(del_cc.books) == 0:
                        log.debug('remove ' + str(c.id))
                        calibre_db.session.delete(del_cc)
                    calibre_db.session.commit()
        else:
            modify_database_object([u''], getattr(book, cc_string), db.cc_classes[c.id],
                                   calibre_db.session, 'custom')
    calibre_db.session.query(db.Books).filter(db.Books.id == book_id).delete()


def render_delete_book_result(book_format, json_response, warning, book_id, location=""):
    if book_format:
        if json_response:
            return json.dumps([warning, {"location": url_for("edit-book.show_edit_book", book_id=book_id),
                                         "type": "success",
                                         "format": book_format,
                                         "message": _('Book Format Successfully Deleted')}])
        else:
            flash(_('Book Format Successfully Deleted'), category="success")
            return redirect(url_for('edit-book.show_edit_book', book_id=book_id))
    else:
        if json_response:
            return json.dumps([warning, {"location": get_redirect_location(location, "web.index"),
                                         "type": "success",
                                         "format": book_format,
                                         "message": _('Book Successfully Deleted')}])
        else:
            flash(_('Book Successfully Deleted'), category="success")
            return redirect(get_redirect_location(location, "web.index"))


def get_visible_book_for_delete(book_id):
    """Resolve a delete target through the caller's canonical library policy.

    Both Classic and API deletion routes delegate to ``delete_book_from_table``,
    so keeping the object-level authorization lookup here makes it impossible
    for either surface (or a future caller) to fall back to the raw Books table.
    """
    book = calibre_db.get_filtered_book(
        book_id,
        allow_show_archived=True,
        allow_show_hidden=True,
        # Global metadata and deletion are library-wide operations. This only
        # bypasses personal membership; common visibility filters still apply.
        allow_show_global=bool(current_user.role_edit()),
    )
    if not book:
        abort(404)
    return book


def delete_book_from_table(
    book_id, book_format, json_response, location="", skip_cache_invalidation=False
):
    warning = {}
    if current_user.role_delete_books():
        book = get_visible_book_for_delete(book_id)
        format_delete = None
        format_commit_succeeded = False
        try:
            if not book_format:
                # Whole-book delete — data-safety (D3-sibling): commit the DB deletes
                # FIRST, remove files LAST. The old order deleted the files
                # (helper.delete_book) before delete_whole_book + commit, so a DB failure
                # left the files gone but the Books row surviving — a phantom book that
                # still shows in the library and 404s when opened, unrecoverable. DB-first
                # leaves the book fully intact on a DB failure (the except below rolls back);
                # a file-cleanup failure after the DB is consistent is recoverable (rows
                # already gone, orphaned files reclaimable) and is logged + warned, not raised.
                deleted_book_id = book.id
                deleted_book_path = book.path
                delete_whole_book(deleted_book_id, book)
                calibre_db.session.commit()
                # Files last: a plain stand-in, never the now-detached ORM book
                # (delete_whole_book's intermediate commits expire/detach it; a whole-book
                # cleanup reads only .id and .path).
                result, error = helper.delete_book(
                    _DeletedBookFileRef(deleted_book_id, deleted_book_path),
                    config.get_book_path(),
                    book_format="",
                )
                if not result:
                    log.warning(
                        "[delete-book] Book %s removed from the database but file "
                        "cleanup failed: %s (files remain on disk)",
                        deleted_book_id,
                        error,
                    )
                if error:
                    if json_response:
                        warning = {
                            "location": url_for(
                                "edit-book.show_edit_book", book_id=book_id
                            ),
                            "type": "warning",
                            "format": "",
                            "message": error,
                        }
                    else:
                        flash(error, category="warning")
            else:
                # Single-format delete: hide the bytes behind a reversible,
                # same-filesystem (or compensating Google Drive) rename. The
                # Data row can then be committed without creating a window in
                # which SQL rollback advertises bytes already destroyed.
                format_delete, error = helper.stage_book_format_delete(
                    book, config.get_book_path(), book_format.upper()
                )
                if format_delete is None:
                    if json_response:
                        return json.dumps(
                            [
                                {
                                    "location": url_for(
                                        "edit-book.show_edit_book", book_id=book_id
                                    ),
                                    "type": "danger",
                                    "format": "",
                                    "message": error,
                                }
                            ]
                        )
                    else:
                        flash(error, category="error")
                        return redirect(
                            url_for("edit-book.show_edit_book", book_id=book_id)
                        )
                if error:
                    if json_response:
                        warning = {
                            "location": url_for(
                                "edit-book.show_edit_book", book_id=book_id
                            ),
                            "type": "warning",
                            "format": "",
                            "message": error,
                        }
                    else:
                        flash(error, category="warning")
                calibre_db.session.query(db.Data).filter(
                    db.Data.book == book.id
                ).filter(db.Data.format == book_format).delete()
                calibre_db.session.commit()
                format_commit_succeeded = True

                cleanup_succeeded, cleanup_error = format_delete.finalize()
                if not cleanup_succeeded:
                    log.warning(
                        "[delete-format] Book %s format %s was removed from the database "
                        "but quarantine cleanup failed; bytes remain recoverable: %s",
                        book.id,
                        book_format,
                        cleanup_error,
                    )
                    error = _(
                        "Format metadata was deleted, but file cleanup was incomplete; "
                        "an administrator can recover the quarantined file."
                    )
                if error:
                    if json_response:
                        warning = {
                            "location": url_for(
                                "edit-book.show_edit_book", book_id=book_id
                            ),
                            "type": "warning",
                            "format": "",
                            "message": error,
                        }
                    else:
                        flash(error, category="warning")
                if book_format.upper() in ["KEPUB", "EPUB", "EPUB3"]:
                    try:
                        kobo_sync_status.remove_synced_book(book.id, True)
                    except Exception as ex:
                        log.warning(
                            "Failed to invalidate Kobo sync state after deleting book %s "
                            "format %s: %s",
                            book.id,
                            book_format,
                            ex,
                        )

            # A batching caller (bulk delete, merge) refreshes the duplicate
            # cache once for its whole selection, so it skips this per-book work.
            if not skip_cache_invalidation:
                if book_format:
                    _invalidate_duplicate_cache()
                else:
                    _refresh_duplicate_cache_after_delete([book_id])

        except Exception as ex:
            log.error_or_exception(ex)
            calibre_db.session.rollback()
            if format_delete is not None and not format_commit_succeeded:
                restored, restore_error = format_delete.restore()
                if not restored:
                    log.error(
                        "[delete-format] Restoring book %s format %s after database "
                        "failure also failed; quarantined bytes were retained: %s",
                        book_id,
                        book_format,
                        restore_error,
                    )
            if json_response:
                return json.dumps(
                    [
                        {
                            "location": url_for(
                                "edit-book.show_edit_book", book_id=book_id
                            ),
                            "type": "danger",
                            "format": "",
                            "message": str(ex),
                        }
                    ]
                )
            else:
                flash(str(ex), category="error")
                return redirect(url_for("edit-book.show_edit_book", book_id=book_id))

        return render_delete_book_result(
            book_format, json_response, warning, book_id, location
        )
    message = _("You are missing permissions to delete books")
    if json_response:
        return json.dumps(
            {
                "location": url_for("edit-book.show_edit_book", book_id=book_id),
                "type": "danger",
                "format": "",
                "message": message,
            }
        )
    else:
        flash(message, category="error")
        return redirect(url_for("edit-book.show_edit_book", book_id=book_id))


def render_edit_book(book_id):
    cc = calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()
    # allow_show_hidden=True: the metadata-edit page (the metadata icon on
    # the book detail page) must reach a user's own hidden book — droM4X
    # reported that icon errored "unavailable" for hidden books (#319
    # pushback). Hidden is a listing exclusion, not an access revocation.
    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True, allow_show_hidden=True)
    if not book:
        flash(_("Oops! Selected book is unavailable. File does not exist or is not accessible"),
              category="error")
        return redirect(url_for("web.index"))

    for lang in book.languages:
        lang.language_name = isoLanguages.get_language_name(get_locale(), lang.lang_code)

    book.authors = calibre_db.order_authors([book])

    # Every text custom column gets the picker button, in one of two modes.
    # The detector is the single source of truth the browse surfaces already
    # use (get_hierarchical_column_ids), so a column never offers a tree here
    # while the browse page shows a flat list. Fail CLOSED on an error: an
    # unknown mode must not silently offer a wrong-shaped list.
    cc_picker_modes = {}
    try:
        hier_ids = calibre_db.get_hierarchical_column_ids()
        eligible_ids = {column.id for column in calibre_db.get_cc_columns(
            config, filter_config_custom_read=False) if not column.mark_for_delete}
        for c in cc:
            if c.datatype == 'text' and c.id in eligible_ids:
                cc_picker_modes[c.id] = 'hierarchical' if c.id in hier_ids else 'flat'
    except Exception as ex:  # noqa: BLE001 - a picker must never break the page
        log.error("Could not classify custom columns for the edit picker: %s", ex)
        cc_picker_modes = {}
    for c in cc:
        c.cc_picker_mode = cc_picker_modes.get(c.id)

    author_names = []
    for authr in book.authors:
        author_names.append(authr.name.replace('|', ','))

    # Option for showing convert_book button
    valid_source_formats, allowed_conversion_formats = helper.get_convert_options(book)
    original_filename_row = ub.session.query(ub.BookOriginalFilename).filter(
        ub.BookOriginalFilename.book_id == book.id).first()
    return render_title_template('book_edit.html', book=book, authors=author_names, cc=cc,
                                 page_count_column=page_counts.editor_key(calibre_db),
                                 original_filename=(original_filename_row.filename
                                                    if original_filename_row else None),
                                 title=_("edit metadata"), page="editbook",
                                 conversion_formats=allowed_conversion_formats,
                                 config=config,
                                 hardcover_exclusions=hardcover_exclusions.for_book(book.id),
                                 source_formats=valid_source_formats)


def edit_book_ratings(to_save, book):
    changed = False
    if strip_whitespaces(to_save.get("rating", "")):
        old_rating = False
        if len(book.ratings) > 0:
            old_rating = book.ratings[0].rating
        rating_x2 = int(float(to_save.get("rating", "")) * 2)
        if rating_x2 != old_rating:
            changed = True
            is_rating = calibre_db.session.query(db.Ratings).filter(db.Ratings.rating == rating_x2).first()
            if is_rating:
                book.ratings.append(is_rating)
            else:
                new_rating = db.Ratings(rating=rating_x2)
                book.ratings.append(new_rating)
            if old_rating:
                book.ratings.remove(book.ratings[0])
    else:
        if len(book.ratings) > 0:
            book.ratings.remove(book.ratings[0])
            changed = True
    return changed


def edit_book_tags(tags, book):
    if tags is not None:
        input_tags = tags.split(',')
        input_tags = list(map(lambda it: strip_whitespaces(it), input_tags))
        # Remove duplicates
        input_tags = helper.uniq(input_tags)
        return modify_database_object(input_tags, book.tags, db.Tags, calibre_db.session, 'tags')
    return False

def edit_book_series(series, book):
    if series is not None:
        input_series = [strip_whitespaces(series)]
        input_series = [x for x in input_series if x != '']
        return modify_database_object(input_series, book.series, db.Series, calibre_db.session, 'series')
    return False


def edit_book_series_index(series_index, book):
    if series_index:
        # Add default series_index to book
        modify_date = False
        series_index = series_index or '1'
        if not series_index.replace('.', '', 1).isdigit():
            flash(_("Seriesindex: %(seriesindex)s is not a valid number, skipping", seriesindex=series_index), category="warning")
            return False
        if str(book.series_index) != series_index:
            book.series_index = series_index
            modify_date = True
        return modify_date
    return False


# Handle book comments/description
def edit_book_comments(comments, book):
    if comments is not None:
        modify_date = False
        if comments:
            comments = clean_string(comments, book.id)
        if len(book.comments):
            if book.comments[0].text != comments:
                book.comments[0].text = comments
                modify_date = True
        else:
            if comments:
                # Add comment via session instead of appending to collection during flush
                new_comment = db.Comments(comment=comments, book=book.id)
                calibre_db.session.add(new_comment)
                modify_date = True
        return modify_date


def edit_book_languages(languages, book, upload_mode=False, invalid=None):
    if languages is not None:
        input_languages = languages.split(',')
        unknown_languages = []
        if not upload_mode:
            # The editors send back the names they were given. One that stands for a code nobody
            # knows ("Unknown") keeps that code, so saving something else can't remove it (#3403).
            sent = {strip_whitespaces(name).lower() for name in input_languages}
            kept = [language.lang_code for language in book.languages
                    if isoLanguages.get_language_name(get_locale(), language.lang_code).lower() in sent]
            names = {isoLanguages.get_language_name(get_locale(), code).lower() for code in kept}
            input_languages = [name for name in input_languages if strip_whitespaces(name).lower() not in names]
            input_l = kept + isoLanguages.get_language_code_from_name(get_locale(), input_languages, unknown_languages)
        else:
            input_l = isoLanguages.get_valid_language_codes_from_code(get_locale(), input_languages, unknown_languages)
        for lang in unknown_languages:
            log.error("'%s' is not a valid language", lang)
            if isinstance(invalid, list):
                invalid.append(lang)
            else:
                raise ValueError(_("'%(langname)s' is not a valid language", langname=lang))
        # ToDo: Not working correct
        if upload_mode and len(input_l) == 1:
            # If the language of the file is excluded from the users view, it's not imported, to allow the user to view
            # the book it's language is set to the filter language
            if input_l[0] != current_user.filter_language() and current_user.filter_language() != "all":
                input_l[0] = calibre_db.session.query(db.Languages). \
                    filter(db.Languages.lang_code == current_user.filter_language()).first().lang_code
        # Remove duplicates from normalized langcodes
        input_l = helper.uniq(input_l)
        return modify_database_object(input_l, book.languages, db.Languages, calibre_db.session, 'languages')
    return False


def edit_book_publisher(publishers, book):
    if publishers is not None:
        changed = False
        if publishers:
            publisher = strip_whitespaces(publishers)
            if len(book.publishers) == 0 or (len(book.publishers) > 0 and publisher != book.publishers[0].name):
                changed |= modify_database_object([publisher], book.publishers, db.Publishers, calibre_db.session,
                                                  'publisher')
        elif len(book.publishers):
            changed |= modify_database_object([], book.publishers, db.Publishers, calibre_db.session, 'publisher')
        return changed
    return False

def edit_cc_data_value(book_id, book, c, to_save, cc_db_value, cc_string):
    changed = False
    # 'None' is the unset sentinel emitted by the yes/no <select> in
    # book_edit.html (<option value="None">) — the only control in the app that
    # sends it. It must not be applied to 'comments', where the value is free
    # prose and "None" is a legitimate note (#1233). It is kept for
    # int/float/datetime: no control emits it there (number inputs cannot
    # submit it, and the datepicker's delete button clears via '', which is
    # handled by the caller), so it is unparseable input and clearing beats
    # storing the text "None" in a numeric column or defaulting a date.
    if c.datatype != 'comments' and to_save[cc_string] == 'None':
        to_save[cc_string] = None
    elif c.datatype == 'bool':
        to_save[cc_string] = 1 if to_save[cc_string] == 'True' else 0
    elif c.datatype == 'comments':
        to_save[cc_string] = Markup(to_save[cc_string]).unescape()
        if to_save[cc_string]:
            to_save[cc_string] = clean_string(to_save[cc_string], book_id)
    elif c.datatype == 'datetime':
        try:
            to_save[cc_string] = datetime.strptime(to_save[cc_string], "%Y-%m-%d")
        except ValueError:
            to_save[cc_string] = db.Books.DEFAULT_PUBDATE

    if to_save[cc_string] != cc_db_value:
        if cc_db_value is not None:
            if to_save[cc_string] is not None:
                setattr(getattr(book, cc_string)[0], 'value', to_save[cc_string])
                changed = True
            else:
                del_cc = getattr(book, cc_string)[0]
                getattr(book, cc_string).remove(del_cc)
                calibre_db.session.delete(del_cc)
                changed = True
        else:
            cc_class = db.cc_classes[c.id]
            new_cc = cc_class(value=to_save[cc_string], book=book_id)
            calibre_db.session.add(new_cc)
            changed = True
    if type(to_save[cc_string]) is datetime:
        to_save[cc_string] = to_save[cc_string].strftime("%Y-%m-%d")
    return changed, to_save


def edit_cc_data_string(book, c, to_save, cc_db_value, cc_string):
    changed = False
    if c.datatype == 'rating':
        to_save[cc_string] = str(int(float(to_save[cc_string]) * 2))
    if strip_whitespaces(to_save[cc_string]) != cc_db_value:
        if cc_db_value is not None:
            # remove old cc_val
            del_cc = getattr(book, cc_string)[0]
            getattr(book, cc_string).remove(del_cc)
            if len(del_cc.books) == 0:
                calibre_db.session.delete(del_cc)
                changed = True
        cc_class = db.cc_classes[c.id]
        new_cc = calibre_db.session.query(cc_class).filter(
            cc_class.value == strip_whitespaces(to_save[cc_string])).first()
        # if no cc val is found add it
        if new_cc is None:
            new_cc = cc_class(value=strip_whitespaces(to_save[cc_string]))
            calibre_db.session.add(new_cc)
            changed = True
            calibre_db.session.flush()
            new_cc = calibre_db.session.query(cc_class).filter(
                cc_class.value == strip_whitespaces(to_save[cc_string])).first()
        # add cc value to book
        getattr(book, cc_string).append(new_cc)
    return changed, to_save


def edit_single_cc_data(book_id, book, column_id, to_save):
    cc = (calibre_db.session.query(db.CustomColumns)
          .filter(db.CustomColumns.datatype.notin_(db.cc_exceptions))
          .filter(db.CustomColumns.id == column_id)
          .all())
    return edit_cc_data(book_id, book, to_save, cc)


def _preserve_classic_text_newlines(value, existing, multiple):
    """Match multipart textarea text to existing values before saving it."""
    def normalized(text):
        return strip_whitespaces(text).replace("\r\n", "\n").replace("\r", "\n")

    originals = {}
    for row in existing:
        if isinstance(row.value, str):
            originals.setdefault(normalized(row.value), []).append(row.value)
    parts = value.split(",") if multiple else [value]
    result = []
    for part in parts:
        key = normalized(part)
        matches = originals.get(key)
        result.append(matches.pop(0) if matches else key)
    return ", ".join(result)


def _classic_picker_values(value, encoded, column):
    """Decode an explicit picker selection that matches the submitted editor text."""
    try:
        selected = json.loads(encoded)
    except (ValueError, RecursionError):
        return None
    if not isinstance(selected, list) or (not column.is_multiple and len(selected) > 1):
        return None
    if any(not isinstance(item, str) or not strip_whitespaces(item) for item in selected):
        return None

    displayed = ',\n'.join(selected).replace('\r\n', '\n').replace('\r', '\n')
    submitted = value.replace('\r\n', '\n').replace('\r', '\n')
    if column.is_multiple:
        def comparable(text):
            return [part for value in text.split(',') if (part := strip_whitespaces(value))]

        if comparable(displayed) != comparable(submitted):
            return None
    else:
        if '\n' in displayed and calibre_db.is_flat_cc_column(column.id):
            displayed = displayed.replace('\n', ' ')
        if strip_whitespaces(displayed) != strip_whitespaces(submitted):
            return None
    return selected


def _apply_classic_text_values(book, column, selected):
    """Use Calibre's equality rules and leave shared category spelling intact."""
    linked = getattr(book, 'custom_column_' + str(column.id))
    current = {row.value: row for row in linked}
    model = db.cc_classes[column.id]
    session = calibre_db.session
    desired = set()
    changed = False
    for value in dict.fromkeys(selected):
        row = current.get(value)
        if row is None:
            # SQLite applies the column's collation. In a NOCASE column
            # a new spelling can already exist on another book.
            row = session.query(model).filter(model.value == value).first()
            if row is None:
                row = model(value=value)
                session.add(row)
                session.flush()
        if row not in linked:
            linked.append(row)
            changed = True
        desired.add(row)
    return remove_objects(linked, session, [row for row in linked if row not in desired]) or changed


def edit_all_cc_data(book_id, book, to_save):
    cc = calibre_db.session.query(db.CustomColumns).filter(db.CustomColumns.datatype.notin_(db.cc_exceptions)).all()
    remaining = []
    changed = False
    for column in cc:
        if column.datatype != 'text':
            remaining.append(column)
            continue
        key = 'custom_column_' + str(column.id)
        value = to_save.get(key)
        if value is None:
            continue
        encoded = to_save.get(key + '_picker')
        selected = _classic_picker_values(value, encoded, column) if encoded else None
        if selected is None:
            if '\r' in value:
                value = _preserve_classic_text_newlines(value, getattr(book, key), column.is_multiple)
            parts = value.split(',') if column.is_multiple else [value]
            selected = [part for text in parts if (part := strip_whitespaces(text))]
        changed |= _apply_classic_text_values(book, column, selected)
    return edit_cc_data(book_id, book, to_save, remaining) or changed


def edit_cc_data(book_id, book, to_save, cc):
    changed = False
    for c in cc:
        cc_string = "custom_column_" + str(c.id)
        if to_save.get(cc_string) is not None:
            if not c.is_multiple:
                if len(getattr(book, cc_string)) > 0:
                    cc_db_value = getattr(book, cc_string)[0].value
                else:
                    cc_db_value = None
                if strip_whitespaces(to_save[cc_string]):
                    if c.datatype in ['int', 'bool', 'float', "datetime", "comments"]:
                        change, to_save = edit_cc_data_value(book_id, book, c, to_save, cc_db_value, cc_string)
                    else:
                        change, to_save = edit_cc_data_string(book, c, to_save, cc_db_value, cc_string)
                    changed |= change
                else:
                    if cc_db_value is not None:
                        # remove old cc_val
                        del_cc = getattr(book, cc_string)[0]
                        getattr(book, cc_string).remove(del_cc)
                        if not del_cc.books or len(del_cc.books) == 0:
                            calibre_db.session.delete(del_cc)
                            changed = True
            else:
                input_tags = to_save[cc_string].split(',')
                input_tags = list(map(lambda it: strip_whitespaces(it), input_tags))
                changed |= modify_database_object(input_tags,
                                                  getattr(book, cc_string),
                                                  db.cc_classes[c.id],
                                                  calibre_db.session,
                                                  'custom')
    # CWA: Export of changed metadata moved to do_edit_book after commit to avoid race conditions
    return changed


# returns False if an error occurs or no book is uploaded, in all other cases the ebook metadata to change is returned
def _book_has_annotations(book_id):
    """True when any user holds a highlight or note against this book.

    Used to decide whether a newly uploaded KEPUB may be split into one document
    per chapter. Splitting renames spine documents, and every stored annotation
    -- Kobo `ContentID`, web-reader `cfi_range`, KOReader position -- is
    anchored to the document it was made in, so renaming strands them. A book
    nobody has annotated has nothing to strand.

    Deliberately across ALL users, not just the uploader: an admin replacing a
    format must not silently break another account's highlights.

    Fails CLOSED. If the annotation store cannot be read, this returns True and
    the upload is merely normalized rather than split -- the outcome users had
    before splitting existed, which is the safe side of the trade.
    """
    try:
        return ub.session.query(ub.Annotation).filter(
            ub.Annotation.book_id == book_id).first() is not None
    except Exception:
        log.exception(
            "Could not check annotations for book %s; not splitting its KEPUB", book_id)
        return True


def _package_was_split_by_us(path):
    """Thin indirection so tests can drive the decision without a real archive."""
    from .services.kepub_spine_splitter import package_was_split_by_us

    return package_was_split_by_us(path)


def _may_split_replacement(book_id, replacing_a_split_package):
    """Whether a replacement KEPUB for this book may be split.

    A book with no annotations is always safe to split — there is nothing to
    strand. When it HAS annotations the answer turns on what is already stored,
    because piece naming is deterministic (F-bbd10e):

      * stored package ALREADY SPLIT -> split. A replacement from the same source
        re-splits to the same names, so splitting preserves an annotation
        anchored to `X-split-2.xhtml`, while withholding it deletes the file that
        anchor names. A replacement from a different edition breaks those anchors
        either way, so splitting is never worse here.
      * stored package NOT split -> do not split. Splitting would rename the
        documents its existing annotations are anchored to.

    An earlier version of this guard withheld the split whenever annotations
    existed, which is right for the second case and causes the first case's harm.
    """
    if not _book_has_annotations(book_id):
        return True
    return bool(replacing_a_split_package)


def upload_book_formats(requested_files, book, book_id, no_cover=True):
    # Check and handle Uploaded file
    to_save = dict()
    error = False
    format_written = False
    allowed_extensions = config.config_upload_formats.split(',')
    for requested_file in requested_files:
        current_filename = requested_file.filename
        if config.config_check_extensions and allowed_extensions != ['']:
            if not validate_mime_type(requested_file, allowed_extensions):
                flash(_("File type isn't allowed to be uploaded to this server"), category="error")
                error = True
                continue
        if current_filename != '':
            if not current_user.role_upload():
                flash(_("User has no rights to upload additional file formats"), category="error")
                error = True
                continue
            file_ext = _uploaded_file_extension(current_filename)
            if file_ext is not None:
                if file_ext not in allowed_extensions and '' not in allowed_extensions:
                    flash(_("File extension '%(ext)s' is not allowed to be uploaded to this server", ext=file_ext),
                          category="error")
                    error = True
                    continue
            else:
                flash(_('File to be uploaded must have an extension'), category="error")
                error = True
                continue

            file_name = book.path.rsplit('/', 1)[-1]
            filepath = os.path.normpath(os.path.join(config.get_book_path(), book.path))
            saved_filename = os.path.join(filepath, file_name + '.' + file_ext)

            # check if file path exists, otherwise create it, copy file to calibre path and delete temp file
            if not os.path.exists(filepath):
                try:
                    os.makedirs(filepath)
                except OSError:
                    flash(_("Failed to create path %(path)s (Permission denied).", path=filepath),
                          category="error")
                    error = True
                    continue
            # Asked BEFORE the save, because the save overwrites the evidence.
            # See _may_split_replacement for why the answer decides the split.
            replacing_a_split_package = (
                file_ext == "kepub" and os.path.exists(saved_filename)
                and _package_was_split_by_us(saved_filename))

            try:
                requested_file.save(saved_filename)
            except OSError:
                flash(_("Failed to store file %(file)s.", file=saved_filename), category="error")
                error = True
                continue
            format_written = True

            if file_ext == "kepub":
                # An uploaded KEPUB never passes through conversion, and the
                # repair task is one-shot per REPAIR_VERSION, so without this it
                # would keep its fragment-anchored TOC targets forever and a
                # Kobo would file every highlight in those chapters under an id
                # no spine row carries (#1715, same defect as #1657).
                #
                # normalize_kepub_package logs and returns None on any failure,
                # leaving the archive untouched -- storing an un-normalized
                # KEPUB is strictly better than refusing the upload, which is
                # the same trade-off convert.py makes.
                #
                # Splitting is withheld for an annotated book unless the stored
                # KEPUB was already split by us; _may_split_replacement explains
                # why re-splitting is then the anchor-preserving choice. This
                # route is reached from EDIT BOOK, so
                # `book_id` can be a book that has been in the library for
                # years: a split renames its spine documents, and a Kobo matches
                # its stored Bookmark rows by ContentID, so it would keep the
                # rows, rewrite each ContentID to the bare old filename, render
                # nothing, and report "no annotations" for a book the reader had
                # highlighted. Normalization alone never renames a document,
                # which is why it stays unconditional and this does not.
                normalize_kepub_package(
                    saved_filename,
                    split_chapters=_may_split_replacement(
                        book_id, replacing_a_split_package))

            # AFTER normalization: it rewrites the archive, so measuring first
            # would record a stale size in the Calibre data row.
            file_size = os.path.getsize(saved_filename)

            # Format entry already exists, no need to update the database
            if calibre_db.get_book_format(book_id, file_ext.upper()):
                log.warning('Book format %s already existing', file_ext.upper())
            else:
                try:
                    db_format = db.Data(book_id, file_ext.upper(), file_size, file_name)
                    calibre_db.session.add(db_format)
                    calibre_db.session.commit()
                except (OperationalError, IntegrityError, StaleDataError) as e:
                    calibre_db.session.rollback()
                    log.error_or_exception("Database error: {}".format(e))
                    flash(_("Oops! Database Error: %(error)s.", error=e.orig if hasattr(e, "orig") else e),
                          category="error")
                    error = True
                    continue

            # Queue uploader info
            link = '<a href="{}">{}</a>'.format(url_for('web.show_book', book_id=book.id), escape(book.title))
            upload_text = N_("File format %(ext)s added to %(book)s", ext=file_ext.upper(), book=link)
            WorkerThread.add(current_user.name, TaskUpload(upload_text, escape(book.title)))
            meta = uploader.process(
                saved_filename,
                *os.path.splitext(current_filename),
                rar_executable=config.config_rarfile_location,
                no_cover=no_cover)
            merge_metadata(book, meta, to_save)
    #if to_save.get('languages'):
    #    langs = []
    #    for lang_code in to_save['languages'].split(','):
    #        langs.append(isoLanguages.get_language_name(get_locale(), lang_code))
    #    to_save['languages'] = ",".join(langs)
    return to_save, error, format_written


def upload_cover(cover_request, book):
    requested_file = cover_request.files.get('btn-upload-cover', None)
    if requested_file:
        # check for empty request
        if requested_file.filename != '':
            # Decouple cover updates from general uploads; require edit permission instead
            if not current_user.role_edit():
                flash(_("User has no rights to upload cover"), category="error")
                return False
            staged_cover, message = helper.save_cover(requested_file, book.path)
            if staged_cover:
                return staged_cover
            else:
                flash(message, category="error")
                return False
    return None


def handle_title_on_edit(book, book_title):
    # handle book title
    book_title = strip_whitespaces(book_title)
    if book.title != book_title:
        if book_title == '':
            book_title = _(u'Unknown')
        book.title = book_title
        return True
    return False


def handle_author_on_edit(book, author_name, update_stored=True, *, renamed_authors=None):
    input_authors, renamed = prepare_authors(author_name)
    if renamed_authors is not None:
        renamed_authors.update(renamed)
    change = bool(renamed)

    # Search for each author if author is in database, if not, author name and sorted author name is generated new
    # everything then is assembled for sorted author field in database
    sort_authors_list = list()
    for inp in input_authors:
        stored_author = calibre_db.session.query(db.Authors).filter(db.Authors.name == inp).first()
        if not stored_author:
            stored_author = helper.get_sorted_author(inp.replace('|', ','))
        else:
            stored_author = _library_author_sort(stored_author)
        sort_authors_list.append(helper.get_sorted_author(stored_author))
    sort_authors = ' & '.join(sort_authors_list)
    if book.author_sort != sort_authors and update_stored:
        book.author_sort = sort_authors
        change = True

    change |= modify_database_object(input_authors, book.authors, db.Authors, calibre_db.session, 'author')

    return input_authors, change


def search_objects_remove(db_book_object, db_type, input_elements):
    del_elements = []
    for c_elements in db_book_object:
        found = False
        if db_type == 'custom':
            type_elements = c_elements.value
        else:
            type_elements = c_elements
        for inp_element in input_elements:
            if type_elements == inp_element:
                found = True
                break
        # if the element was not found in the new list, add it to remove list
        if not found:
            del_elements.append(c_elements)
    return del_elements


def search_objects_add(db_book_object, db_type, input_elements):
    add_elements = []
    for inp_element in input_elements:
        found = False
        for c_elements in db_book_object:
            if db_type == 'custom':
                type_elements = c_elements.value
            else:
                type_elements = c_elements
            if type_elements == inp_element:
                found = True
                break
        if not found:
            add_elements.append(inp_element)
    return add_elements


def remove_objects(db_book_object, db_session, del_elements):
    changed = False
    if len(del_elements) > 0:
        for del_element in del_elements:
            db_book_object.remove(del_element)
            changed = True
            # Ask the database whether any book still links to this element instead of
            # loading del_element.books: for a common language or tag that pulls every
            # linked book (plus all its selectin relationships) into memory, which took
            # ~40 s per deleted book on a 190k-book library.
            db_session.flush()
            still_used = (db_session.query(db.Books.id)
                          .filter(with_parent(del_element, type(del_element).books))
                          .limit(1)
                          .first())
            if still_used is None:
                db_session.delete(del_element)
                db_session.flush()
    return changed


def add_objects(db_book_object, db_object, db_session, db_type, add_elements):
    changed = False
    if db_type == 'languages':
        db_filter = db_object.lang_code
    elif db_type == 'custom':
        db_filter = db_object.value
    else:
        db_filter = db_object.name
    for add_element in add_elements:
        # check if an element with that name exists
        changed = True
        db_element = db_session.query(db_object).filter(_same_name(db_filter, add_element)).all()
        # if no element is found add it
        if not db_element:
            if db_type == 'author':
                new_element = db_object(add_element, helper.get_sorted_author(add_element.replace('|', ',')))
            elif db_type == 'series':
                new_element = db_object(add_element, add_element)
            elif db_type == 'custom':
                new_element = db_object(value=add_element)
            elif db_type == 'publisher':
                new_element = db_object(add_element, None)
            else:  # db_type should be tag or language
                new_element = db_object(add_element)
            db_session.add(new_element)
            # Append new element (should not exist in collection, but check for safety)
            if new_element not in db_book_object:
                db_book_object.append(new_element)
        else:
            if len(db_element) == 1:
                db_element = create_objects_for_addition(db_element[0], add_element, db_type)
            else:
                db_el = db_session.query(db_object).filter(db_filter == add_element).first()
                db_element = db_element[0] if not db_el else db_el
            # add element to book only if not already present (prevents UNIQUE constraint errors)
            if db_element not in db_book_object:
                db_book_object.append(db_element)

    return changed


def create_objects_for_addition(db_element, add_element, db_type):
    if db_type == 'custom':
        if db_element.value != add_element:
            db_element.value = add_element
    elif db_type == 'languages':
        if db_element.lang_code != add_element:
            db_element.lang_code = add_element
    elif db_type == 'series':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = add_element
    elif db_type == 'author':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = helper.get_sorted_author(add_element.replace('|', ','))
    elif db_type == 'publisher':
        if db_element.name != add_element:
            db_element.name = add_element
            db_element.sort = None
    elif db_element.name != add_element:
        db_element.name = add_element
    return db_element


# Modifies different Database objects, first check if elements have to be deleted,
# because they are no longer used, than check if elements have to be added to database
def modify_database_object(input_elements, db_book_object, db_object, db_session, db_type):
    # passing input_elements not as a list may lead to undesired results
    if not isinstance(input_elements, list):
        raise TypeError(str(input_elements) + " should be passed as a list")
    input_elements = [x for x in input_elements if x != '']

    changed = False
    # If elements are renamed (upper lower case), rename it
    for rec_a, rec_b in zip(db_book_object, input_elements):
        if db_type == "custom":
            if rec_a.value.casefold() == rec_b.casefold() and rec_a.value != rec_b:
                create_objects_for_addition(rec_a, rec_b, db_type)
        else:
            if rec_a.get().casefold() == rec_b.casefold() and rec_a.get() != rec_b:
                create_objects_for_addition(rec_a, rec_b, db_type)
        # we have all input element (authors, series, tags) names now
    # 1. search for elements to remove
    del_elements = search_objects_remove(db_book_object, db_type, input_elements)
    # 2. search for elements that need to be added
    add_elements = search_objects_add(db_book_object, db_type, input_elements)

    # if there are elements to remove, we remove them now
    changed |= remove_objects(db_book_object, db_session, del_elements)
    # if there are elements to add, we add them now!
    if len(add_elements) > 0:
        changed |= add_objects(db_book_object, db_object, db_session, db_type, add_elements)
    return changed


def modify_identifiers(input_identifiers, db_identifiers, db_session):
    """Modify Identifiers to match input information.
       input_identifiers is a list of read-to-persist Identifiers objects.
       db_identifiers is a list of already persisted list of Identifiers objects.

       Books.identifiers excludes reserved ingest state at the ORM boundary.
       Still reject reserved input here so a crafted form/API payload cannot
       create or replace an internal row."""
    changed = False
    error = False
    input_dict = {}
    for identifier in input_identifiers:
        identifier_type = (identifier.type or "").strip().lower()
        if not identifier_type or db.is_internal_identifier_type(identifier_type):
            continue
        if identifier_type in input_dict:
            error = True
        input_dict[identifier_type] = identifier
    db_dict = {}
    for identifier in db_identifiers:
        identifier_type = (identifier.type or "").strip().lower()
        if not identifier_type:
            continue
        db_dict[identifier_type] = identifier
    # delete db identifiers not present in input or modify them with input val
    for identifier_type, identifier in db_dict.items():
        if identifier_type not in input_dict.keys():
            db_session.delete(identifier)
            changed = True
        else:
            input_identifier = input_dict[identifier_type]
            if (identifier.type != input_identifier.type
                    or identifier.val != input_identifier.val):
                identifier.type = input_identifier.type
                identifier.val = input_identifier.val
                changed = True
    # add input identifiers not present in db
    for identifier_type, identifier in input_dict.items():
        if identifier_type not in db_dict.keys():
            db_session.add(identifier)
            changed = True
    return changed, error


def _refresh_format_sizes(book, book_dir):
    """Re-stat every present format and return the changed format names.

    Missing rows are ignored here so metadata reload retains its established
    source-format error; all mutations remain session-local until its caller's
    single locked commit.
    """
    changed = []
    for data_row in book.data:
        data_ext = (data_row.format or '').lower()
        data_path = os.path.join(book_dir, data_row.name + '.' + data_ext)
        if not os.path.isfile(data_path):
            continue
        actual_size = os.path.getsize(data_path)
        if actual_size != data_row.uncompressed_size:
            data_row.uncompressed_size = actual_size
            changed.append((data_row.format or '').upper())
    return changed


@editbook.route("/admin/book/<int:book_id>/reload_metadata", methods=["POST"])
@login_required_if_no_ano
@edit_required
def reload_metadata_from_disk(book_id):
    """Re-read embedded metadata from the book's on-disk file and update
    the Calibre catalog. Fork issue #218 (@yodatak): users who edit EPUB
    metadata via external tools (grimmory etc.) saw the old cached
    metadata in CWNG until manual re-ingest. This endpoint lets them
    pull the on-disk file as source of truth without round-tripping
    through ingest.

    Updates: title, authors, tags, series (+ index), comments, publisher,
    pubdate, languages. Authors/tags/series ride the SAME helpers the
    edit-book save path uses (handle_author_on_edit, edit_book_tags,
    edit_book_series) so relationship bookkeeping — author_sort
    regeneration, tag dedup + orphan cleanup, series create-on-demand —
    stays identical, and title/author changes trigger
    helper.update_dir_structure exactly like every other edit path
    (#218 follow-up, @yodatak: "it don't reload all the metadata").

    Absent-field safety: get_epub_info returns the literal 'Unknown' for
    a missing <dc:creator> and '' for missing <dc:subject>/series. Both
    mean "the file carries nothing", not "clear the field" — a tool that
    drops those elements must not stomp curated data, so each of the
    three is gated on a real value being present.

    Authorization: @edit_required (admin OR edit role) — same gate as
    /admin/book/<id> POST.
    """
    book = calibre_db.get_book(book_id)
    if not book:
        return jsonify(success=False, error=_("Book not found")), 404

    if not getattr(book, 'data', None) or len(book.data) == 0:
        return jsonify(success=False,
                       error=_("Book has no file formats on disk to reload from")), 400

    # Prefer EPUB/KEPUB as the canonical embedded-metadata source, then use the
    # first available format. Parsing itself goes through uploader.process,
    # the upload pipeline's single dispatcher for PDF, FB2, comics, audio,
    # EPUB and KEPUB, so reload cannot drift into EPUB-only logic (#877).
    chosen_data = None
    for d in book.data:
        if (d.format or '').upper() in ('EPUB', 'KEPUB'):
            chosen_data = d
            break
    if chosen_data is None:
        chosen_data = book.data[0]

    book_dir = os.path.join(config.get_book_path(), book.path)
    updated = []
    file_ext = chosen_data.format.lower()
    file_path = os.path.join(book_dir, chosen_data.name + '.' + file_ext)
    if not os.path.isfile(file_path):
        log.error("reload_metadata: file not found on disk: %s", file_path)
        return jsonify(success=False,
                       error=_("Book file not found on disk: %(path)s",
                               path=file_path)), 404

    try:
        # strict=True is the reload contract: apply only what the file
        # actually carries. Without it, a file with no embedded title (the
        # norm for PDFs) comes back titled after its own filename and
        # silently overwrites the curated title — and renames the book's
        # folder on disk via update_dir_structure below (#877).
        meta = uploader.process(
            file_path,
            chosen_data.name,
            '.' + file_ext,
            rar_executable=config.config_rarfile_location,
            no_cover=True,
            strict=True)
    except Exception as ex:
        log.error_or_exception("reload_metadata: parse failed for %s: %s",
                               file_path, ex)
        return jsonify(success=False,
                       error=_("Could not parse metadata from %(format)s file: %(err)s",
                               format=file_ext.upper(), err=str(ex))), 500

    try:
        # Field mutations are session-local — the edit-book POST path runs
        # them unlocked too, and takes metadata_db_write_lock only around
        # the final COMMIT (the lock's contract is single-commit duration;
        # holding it across file renames would starve the ingest
        # coordinator, #192). Same for the dir move below.
        # File size is metadata too: external conversion/replacement changes
        # the bytes on disk without updating data.uncompressed_size. Re-stat
        # every real format inside this same rollback/commit boundary.
        updated.extend('format_size:' + fmt
                       for fmt in _refresh_format_sizes(book, book_dir))

        # Title.
        if meta.title and meta.title != book.title:
            book.title = strip_whitespaces(meta.title)
            updated.append('title')

        # A missing or blank embedded description leaves the library's description intact.
        if isinstance(meta.description, str) and strip_whitespaces(meta.description):
            if edit_book_comments(meta.description, book):
                updated.append('comments')

        # Publisher. From a file, so the clean-up rules apply, as for tags below.
        if meta.publisher:
            file_publisher = map_incoming("publishers", [meta.publisher], calibre_db.session)
            if file_publisher and edit_book_publisher(file_publisher[0], book):
                updated.append('publisher')

        # Pubdate. Only update if parseable + different.
        if meta.pubdate:
            try:
                new_pub = datetime.strptime(meta.pubdate, "%Y-%m-%d")
                current_pub = getattr(book, 'pubdate', None)
                if current_pub is None or current_pub.date() != new_pub.date():
                    book.pubdate = new_pub
                    updated.append('pubdate')
            except (TypeError, ValueError):
                log.debug("reload_metadata: unparseable pubdate %r", meta.pubdate)

        # Languages — meta.languages is a string like 'eng'.
        if meta.languages:
            try:
                if edit_book_languages(meta.languages, book, upload_mode=True):
                    updated.append('languages')
            except Exception as ex:
                log.debug("reload_metadata: language update failed: %s", ex)

        # Authors — same helper as the edit-book save path
        # (author_sort regeneration, rename handling, orphan
        # cleanup). A strict parse reports a file with no creator as an
        # empty author, so an absent author is simply falsy here. Do not
        # reintroduce a comparison against the literal 'Unknown': that
        # sentinel is localised on the upload path, so the guard passed
        # for every non-English user and stomped their real authors (#877).
        input_authors = None
        author_value = strip_whitespaces(meta.author or '')
        if author_value:
            input_authors, author_change = handle_author_on_edit(
                book, author_value)
            if author_change:
                updated.append('authors')

        # Tags — comma-joined <dc:subject> values; '' when the file
        # has none, which is ambiguous (the editing tool may simply
        # not write subjects) and must not wipe curated tags.
        if meta.tags and strip_whitespaces(meta.tags):
            # They arrive from a file, so the clean-up rules apply (#2438).
            # An empty result leaves the book's tags alone, like an empty file.
            file_tags = map_incoming("tags", meta.tags.split(","), calibre_db.session)
            if file_tags and edit_book_tags(",".join(file_tags), book):
                updated.append('tags')

        # Series + index — create-on-demand via the standard helper.
        # The numeric check is inline because edit_book_series_index
        # flashes on invalid input, and a flash inside a JSON
        # endpoint leaks a stale message into the next rendered page.
        if meta.series and strip_whitespaces(meta.series) \
                and meta.series != 'Unknown':
            if edit_book_series(meta.series, book):
                updated.append('series')
            series_id = strip_whitespaces(meta.series_id or '')
            if series_id and series_id.replace('.', '', 1).isdigit():
                # Compare numerically: series_index is a REAL column, so
                # str(4.0) != "4" makes a string compare report a change
                # on every reload — each one re-marking the book modified
                # and churning Kobo-sync cursors. (edit_book_series_index
                # carries the same latent string compare; form posts
                # rarely trip it.)
                try:
                    if float(book.series_index or 0) != float(series_id):
                        book.series_index = series_id
                        updated.append('series_index')
                except (TypeError, ValueError):
                    log.debug("reload_metadata: unparseable series index %r",
                              series_id)

        # Title/author changes move the book's on-disk directory the
        # same way every other edit path does (Author/Title (id)
        # convention) — otherwise reload leaves a layout no other
        # write path produces. The v4.0.149 title-only reload skipped
        # this; fixed here. On rename failure: rollback + bail, exactly
        # like the edit-book POST path — never commit a layout the move
        # didn't produce.
        if 'title' in updated or 'authors' in updated:
            if input_authors:
                first_author = input_authors[0]
            elif book.authors:
                # Same idiom the title-only edit path uses (web edit,
                # "Pass the current author to prevent directory
                # structure issues").
                first_author = book.authors[0].name
            else:
                first_author = None
            rename_error = helper.update_dir_structure(
                book.id, config.get_book_path(), first_author)
            if rename_error:
                calibre_db.session.rollback()
                log.error(
                    "reload_metadata: dir-structure update failed for "
                    "book %d: %s", book.id, rename_error)
                return jsonify(
                    success=False,
                    error=_("Could not rename the book folder to match "
                            "the reloaded metadata: %(err)s",
                            err=str(rename_error))), 500

        if updated:
            # Only the COMMIT takes the writers' lock — single-commit
            # duration per the lock's contract.
            with helper.files_follow_rollback(book), metadata_db_write_lock():
                helper.mark_book_modified(book, set_dirty=False)
                calibre_db.session.commit()
            log.info("Reloaded metadata for book %d from disk (fields: %s)",
                     book.id, ', '.join(updated))
        else:
            calibre_db.session.rollback()
    except Exception as ex:
        log.error_or_exception("reload_metadata: commit failed for book %d: %s",
                               book.id, ex)
        try:
            calibre_db.session.rollback()
        except Exception:
            pass
        return jsonify(success=False,
                       error=_("Could not save reloaded metadata: %(err)s",
                               err=str(ex))), 500

    return jsonify(success=True,
                   updated_fields=updated,
                   source_format=file_ext.upper(),
                   message=(_("Reloaded %(n)d field(s) from on-disk %(fmt)s",
                              n=len(updated), fmt=file_ext.upper())
                            if updated
                            else _("On-disk metadata matches current — no fields updated"))), 200
