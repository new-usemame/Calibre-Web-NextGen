# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-book user actions for /api/v1: favorite, covers, hide, archive, delivery.

These mirror the legacy web.py routes (toggle_favorite / toggle_hidden /
toggle_archived / send_to_ereader) and reuse the same models + helpers so the SPA
and the Jinja UI never diverge. All are per-user actions, so they require a real
(non-anonymous) session — the anonymous-browse guest can't own favorites/hidden
state or send mail.
"""
import re

from flask import jsonify, request

from . import api_v1
from .. import ub, config, calibre_db, db, user_library
from ..cw_login import current_user
from ..usermanagement import login_required_if_no_ano
from ..helper import convert_book_format, get_valid_filename, reset_reading_position, send_mail, valid_email
from ..kobo_sync_status import change_archived_books, remove_synced_book
from ..cover_picker import designer_state
from ..services import cover_extract, cover_url_validator, device_delivery, user_cover
from ..services.ereader_send import (
    ereader_addresses, other_users_with_ereader, record_email_activity,
    send_includes_own_address,
)
from ..services import kindle_usb
from ..services.activity import record_read
from ..services.read_status import record_reader_open, stop_reading as stop_reading_status

BATCH_MEMBERSHIP_LIMIT = 200


def _err(code, message, status, **details):
    error = {"code": code, "message": message}
    error.update(details)
    return jsonify({"error": error}), status


def _require_real_user():
    """Per-user actions need a real login — reject the anonymous-browse guest."""
    if not current_user.is_authenticated or current_user.is_anonymous:
        return _err("unauthorized", "You must be signed in", 401)
    return None


def _book_or_404(book_id):
    return calibre_db.get_book(book_id)


def _personal_cover_book(book_id):
    """Apply normal visibility, except for an explicit Global Library viewer."""
    try:
        allow_show_global = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        allow_show_global = False
    return calibre_db.get_filtered_book(
        book_id,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=allow_show_global,
    )


def _my_cover_payload(book, row):
    from .serializers import cover_url_for

    using_my_cover = row is not None
    return {
        "ok": True,
        "locked": False,
        "using_my_cover": using_my_cover,
        "cover_url": user_cover.cover_url(row) if row else cover_url_for(book, "md"),
        "library_cover_url": cover_url_for(book, "md"),
        "ereader_enabled": bool(getattr(config, "config_kobo_cover_padding_enabled", False)),
        "ereader_defaults": {
            "aspect": getattr(config, "config_kobo_cover_padding_aspect", None) or "kobo_libra_color",
            "fill_mode": getattr(config, "config_kobo_cover_padding_fill_mode", None) or "edge_mirror",
            "color": getattr(config, "config_kobo_cover_padding_color", None) or "",
        },
        # Same designs as the library picker: a personal cover a reader designs
        # for themselves is the same render, stored per user instead of in the
        # book folder.
        "designer": designer_state(),
    }


@api_v1.route("/books/<int:book_id>/stop-reading", methods=["POST"])
@login_required_if_no_ano
def stop_reading_book(book_id):
    """Clear only the caller's active marker, preserving every position carrier."""
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()

    # Match book detail's visibility boundary, including the caller's own
    # hidden/archived books and books available through a public shelf.
    try:
        allow_show_global = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        allow_show_global = False
    result = calibre_db.get_book_read_archived(
        book_id, config.config_read_column,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=allow_show_global,
        allow_public_shelf_books=True,
    )
    if result is None:
        return _err("not_found", "Book not found", 404)
    _, custom_read, _ = result
    if config.config_read_column and custom_read:
        return _err("finished", "Finished books cannot be removed from Currently Reading", 409)

    row = ub.session.query(ub.ReadBook).filter(
        ub.ReadBook.user_id == int(current_user.id),
        ub.ReadBook.book_id == int(book_id),
    ).one_or_none()
    if row is not None and row.read_status == ub.ReadBook.STATUS_FINISHED:
        return _err("finished", "Finished books cannot be removed from Currently Reading", 409)

    changed = stop_reading_status(ub.session, current_user.id, book_id, ub.ReadBook)
    if changed:
        if not ub.session_commit("Stopped reading book {} for user {}".format(
                book_id, current_user.id)):
            return _err("update_failed", "Could not update reading status", 500)
    return jsonify({"ok": True, "changed": changed})


@api_v1.route("/books/<int:book_id>/clear-position", methods=["POST"])
@login_required_if_no_ano
def clear_book_reading_position(book_id):
    """Clear the caller's saved reading position for one book, everywhere (#2831).

    Removes the web-reader bookmark, the Kobo bookmark, the KOSync rows and
    every device's own journal row for this user and book, so web, Kobo and
    KOReader stop disagreeing. The read status is left alone (a finished book
    stays read); "Mark as unread" is the call that changes status. A device
    still holding its own place can push it back on its next sync.
    """
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()

    # Same visibility boundary as the other per-user book actions.
    try:
        allow_show_global = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        allow_show_global = False
    if calibre_db.get_book_read_archived(
        book_id, config.config_read_column,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=allow_show_global,
        allow_public_shelf_books=True,
    ) is None:
        return _err("not_found", "Book not found", 404)

    cleared = reset_reading_position(
        ub.session, current_user.id, book_id, keep_read_status=True)
    if cleared:
        if not ub.session_commit("Cleared reading position of book {} for user {}".format(
                book_id, current_user.id)):
            return _err("update_failed", "Could not clear the reading position", 500)
    return jsonify({"ok": True, "cleared": cleared})


@api_v1.route("/books/<int:book_id>/reader-open", methods=["POST"])
@login_required_if_no_ano
def reader_open_book(book_id):
    """Record an open in the new UI reader, as the classic ``/read`` route does (#2750).

    The SPA posts this once per open outside lookup mode. A refresh is not a
    new session and a finished book stays finished (``record_reader_open``).
    """
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    try:
        allow_show_global = bool(current_user.role_browse_global())
    except (AttributeError, RuntimeError):
        allow_show_global = False
    book = calibre_db.get_book_read_archived(
        book_id, config.config_read_column,
        allow_show_archived=True,
        allow_show_hidden=True,
        allow_show_global=allow_show_global,
        allow_public_shelf_books=True,
    )
    if book is None:
        return _err("not_found", "Book not found", 404)

    record_reader_open(current_user, int(book_id))
    record_read(current_user, book_id, book[0].title, (request.get_json(silent=True) or {}).get("format"))
    if not ub.session_commit("Reader open of book {} for user {}".format(
            book_id, current_user.id)):
        return _err("update_failed", "Could not update reading status", 500)
    return jsonify({"ok": True})


@api_v1.route("/books/<int:book_id>/my-cover", methods=["GET"])
@login_required_if_no_ano
def get_my_book_cover(book_id):
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    book = _personal_cover_book(book_id)
    if book is None:
        return _err("not_found", "Book not found", 404)
    row = user_cover.override_for_user(current_user.id, book_id)
    return jsonify(_my_cover_payload(book, row))


@api_v1.route("/books/<int:book_id>/my-cover/image", methods=["GET"])
@login_required_if_no_ano
def get_my_book_cover_image(book_id):
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    if _personal_cover_book(book_id) is None:
        return _err("not_found", "Book not found", 404)
    row = user_cover.override_for_user(current_user.id, book_id)
    if row is None:
        return _err("not_found", "Personal cover not found", 404)
    return user_cover.send_override(row)


@api_v1.route("/books/<int:book_id>/my-cover", methods=["PUT"])
@login_required_if_no_ano
def set_my_book_cover(book_id):
    """Set only the current user's cover from upload, URL, or embedded bytes."""
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    book = _personal_cover_book(book_id)
    if book is None:
        return _err("not_found", "Book not found", 404)

    existing = user_cover.row_for_user(current_user.id, book_id)
    updated_at = user_cover.next_updated_at(existing)

    if request.files.get("file"):
        staged, message = user_cover.stage_upload(
            current_user.id, book_id, updated_at, request.files["file"])
    else:
        body = request.get_json(silent=True) or {}
        kind = body.get("kind") or "url"
        if kind == "url":
            url = (body.get("url") or "").strip()
            if not url:
                return _err("invalid_request", "Provide a cover URL", 400)
            url = cover_url_validator.resolve_pasted_cover_url(url)
            staged, message = user_cover.stage_url(
                current_user.id, book_id, updated_at, url)
        elif kind == "embedded":
            extracted = cover_extract.extract_embedded_cover(book)
            if extracted is None:
                return _err("invalid_request", "This book has no embedded cover", 400)
            staged, message = user_cover.stage_bytes(
                current_user.id, book_id, updated_at, extracted.data)
        elif kind == "generated":
            # Design ids only; the bytes are rendered here from the book's own
            # metadata, never taken from the client.
            from ..cover_picker import _book_cover_meta, _designer_error, _spec_from_body
            from ..services import cover_generator, cover_preview
            try:
                spec = _spec_from_body(
                    body, cover_generator.APPLY_WIDTH, cover_generator.APPLY_HEIGHT)
                rendered = cover_preview._run_in_pool(
                    cover_generator.render, _book_cover_meta(book), spec,
                    getattr(config, "config_binariesdir", "") or "")
            except cover_generator.CoverGenerationError as error:
                # The renderer's own message quotes up to 400 characters of
                # calibre-debug stderr, which carries server paths. It belongs in
                # the log (_designer_error writes it there), never in a response.
                code, message, status = _designer_error(error)
                return _err(code, str(message), status)
            staged, message = user_cover.stage_bytes(
                current_user.id, book_id, updated_at, rendered.data)
        else:
            return _err("invalid_request", "Unknown cover source", 400)
    if staged is None:
        return _err("invalid_cover", str(message or "Cover could not be saved"), 400)

    previous_updated_at = getattr(existing, "updated_at", None)
    # Publish an immutable, version-named file before making the row point to
    # it. Existing readers keep resolving the old row/file until the commit;
    # a crash or DB failure can leave only an unreferenced file, never a row
    # whose version URL serves different bytes.
    published, publish_error = staged.publish()
    if not published:
        staged.discard()
        return _err("save_failed", "Personal cover image could not be published", 500,
                    reason=publish_error)

    row = existing or ub.UserBookCover(
        user_id=int(current_user.id), book_id=int(book_id))
    row.updated_at = updated_at
    if existing is None:
        ub.session.add(row)
    try:
        ub.session.commit()
    except Exception:
        row.updated_at = previous_updated_at
        ub.session.rollback()
        user_cover.remove_file(
            current_user.id, book_id,
            version=user_cover.version_token(updated_at),
        )
        return _err("save_failed", "Personal cover preference could not be saved", 500)

    if existing is not None and previous_updated_at is not None:
        user_cover.remove_file(
            current_user.id, book_id,
            version=user_cover.version_token(previous_updated_at),
        )
    return jsonify(_my_cover_payload(book, row))


@api_v1.route("/books/<int:book_id>/my-cover", methods=["DELETE"])
@login_required_if_no_ano
def clear_my_book_cover(book_id):
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    book = _personal_cover_book(book_id)
    if book is None:
        return _err("not_found", "Book not found", 404)
    row = user_cover.row_for_user(current_user.id, book_id)
    if row is not None:
        ub.session.delete(row)
        try:
            ub.session.commit()
        except Exception:
            ub.session.rollback()
            return _err("save_failed", "Personal cover preference could not be cleared", 500)
        user_cover.remove_file(current_user.id, book_id, row=row)
    return jsonify(_my_cover_payload(book, None))


@api_v1.route("/books/<int:book_id>/favorite", methods=["POST"])
@login_required_if_no_ano
def toggle_book_favorite(book_id):
    """Star/unstar a book for the current user (presence-based, fork #27)."""
    guard = _require_real_user()
    if guard:
        return guard
    favorite = (ub.session.query(ub.FavoriteBook)
                .filter(ub.FavoriteBook.user_id == int(current_user.id),
                        ub.FavoriteBook.book_id == book_id)
                .first())
    if favorite:
        ub.session.delete(favorite)
        favorited = False
    else:
        ub.session.add(ub.FavoriteBook(user_id=int(current_user.id), book_id=book_id))
        favorited = True
    ub.session_commit("Book {} favorite bit toggled".format(book_id))
    return jsonify({"favorited": favorited})


@api_v1.route("/books/<int:book_id>/my-library", methods=["PUT"])
@login_required_if_no_ano
def add_book_to_my_library(book_id):
    """Idempotently add a global book to the current user's membership set."""
    guard = _require_real_user()
    if guard:
        return guard
    try:
        user_library.add_book(current_user, book_id)
    except user_library.UserLibraryError as ex:
        return _err("library_membership_rejected", str(ex), 403)
    return jsonify({"in_my_library": True})


@api_v1.route("/books/<int:book_id>/my-library", methods=["GET"])
@login_required_if_no_ano
def my_library_removal_impact(book_id):
    """Describe shelf and Kobo effects before the SPA asks for confirmation."""
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    try:
        impact = user_library.removal_impact(current_user, book_id)
    except user_library.UserLibraryError as ex:
        return _err("library_membership_rejected", str(ex), 409)
    return jsonify(impact)


@api_v1.route("/books/<int:book_id>/my-library", methods=["DELETE"])
@login_required_if_no_ano
def remove_book_from_my_library(book_id):
    """Remove membership plus the user's ordinary shelf links.

    The response is the confirm/result contract for the SPA lane: it names
    affected shelves and makes the next-sync Kobo removal explicit.
    """
    guard = _require_real_user()
    if guard:
        return guard
    try:
        shelves = user_library.remove_book(current_user, book_id)
    except user_library.UserLibraryError as ex:
        return _err("library_membership_rejected", str(ex), 409)
    return jsonify({
        "in_my_library": False,
        "affected_shelves": shelves,
        "kobo_removal_on_next_sync": True,
        "reading_data_preserved": True,
    })


@api_v1.route("/books/my-library/batch", methods=["POST"])
@login_required_if_no_ano
def batch_my_library_membership():
    """Apply ordered, independently reportable membership operations.

    This is deliberately an HTTP batching layer over the single-book policy,
    not a bulk database path: every id calls ``add_book`` or ``remove_book``.
    Successful earlier items therefore stay committed when a later policy
    check fails, exactly as they would across sequential single-book requests.
    """
    guard = _require_real_user()
    if guard:
        return guard
    return membership_batch(
        lambda book_id: user_library.add_book(current_user, book_id, return_result=True),
        lambda book_id: user_library.remove_book(current_user, book_id, return_result=True),
    )


def membership_batch(add_one, remove_one):
    """Answer a batch request by calling ``add_one`` or ``remove_one`` per book."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err(
            "invalid_request", "A JSON object is required", 400
        )
    operation = data.get("operation")
    if operation not in ("add", "remove"):
        return _err(
            "invalid_request", "operation must be 'add' or 'remove'", 400
        )
    book_ids = data.get("book_ids")
    if not isinstance(book_ids, list) or not book_ids:
        return _err(
            "invalid_request", "book_ids must be a non-empty list", 400
        )
    if len(book_ids) > BATCH_MEMBERSHIP_LIMIT:
        return _err(
            "batch_too_large",
            "book_ids accepts at most {} items".format(
                BATCH_MEMBERSHIP_LIMIT
            ),
            400,
            max_items=BATCH_MEMBERSHIP_LIMIT,
        )
    if any(type(book_id) is not int or book_id <= 0 for book_id in book_ids):
        return _err(
            "invalid_request", "book_ids must contain positive integers", 400
        )

    user_library.mark_response_user_specific()
    results = []
    succeeded_ids = []
    failed_ids = []
    error_status = 403 if operation == "add" else 409

    for book_id in book_ids:
        try:
            mutation = (add_one if operation == "add" else remove_one)(book_id)
        except user_library.UserLibraryError as ex:
            failed_ids.append(book_id)
            results.append({
                "book_id": book_id,
                "status": "failed",
                "error": {
                    "code": "library_membership_rejected",
                    "message": str(ex),
                },
                "http_status": error_status,
            })
            continue

        item = {
            "book_id": book_id,
            "status": "succeeded",
            "changed": mutation.changed,
            "in_my_library": operation == "add",
        }
        if operation == "remove":
            item.update({
                "affected_shelves": list(mutation.affected_shelves),
                "kobo_removal_on_next_sync": True,
                "reading_data_preserved": True,
            })
        succeeded_ids.append(book_id)
        results.append(item)

    return jsonify({
        "operation": operation,
        "results": results,
        "succeeded_ids": succeeded_ids,
        "failed_ids": failed_ids,
        "succeeded": len(succeeded_ids),
        "failed": len(failed_ids),
        "partial_failure": bool(succeeded_ids and failed_ids),
    })


@api_v1.route("/books/<int:book_id>/archived", methods=["POST"])
@login_required_if_no_ano
def toggle_book_archived(book_id):
    """Archive/unarchive (sync-pause semantics). Reuses the legacy core so the
    Kobo synced-books bookkeeping stays identical.

    Without a body it flips the book's state (the book page's button). With
    ``{"archived": true|false}`` it sets it, so archiving a selection never
    takes a book in it back out of the archive.
    """
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True)
    state = data.get("archived") if isinstance(data, dict) else None
    if state is not None and not isinstance(state, bool):
        return _err("invalid_request", "archived must be a boolean", 400)
    archived = change_archived_books(
        book_id, state=state, message="Book {} archive state changed".format(book_id))
    # Force a resync so the device picks up the archive change (matches legacy).
    remove_synced_book(book_id)
    return jsonify({"archived": bool(archived)})


@api_v1.route("/books/<int:book_id>/hidden", methods=["POST"])
@login_required_if_no_ano
def toggle_book_hidden(book_id):
    """Hide/unhide a book for the current user (fork #64). Hiding is gated on the
    admin feature flag (#319); unhiding is always allowed so an admin disabling
    the feature can't strand already-hidden books."""
    guard = _require_real_user()
    if guard:
        return guard
    data = request.get_json(silent=True)
    desired = None
    if isinstance(data, dict) and "hidden" in data:
        if not isinstance(data["hidden"], bool):
            return _err("invalid_request", "hidden must be a boolean", 400)
        desired = data["hidden"]
    existing = (ub.session.query(ub.UserHiddenBook)
                .filter(ub.UserHiddenBook.user_id == int(current_user.id),
                        ub.UserHiddenBook.book_id == int(book_id))
                .first())
    if existing:
        if desired is True:
            return jsonify({"hidden": True})
        ub.session.delete(existing)
        ub.session.commit()
        return jsonify({"hidden": False})
    if desired is False:
        return jsonify({"hidden": False})
    # Hide path — gated; a direct POST must not bypass the disabled feature.
    if not bool(getattr(config, "config_user_hide_enabled", False)):
        return _err("forbidden", "The hide-books feature is disabled", 403)
    ub.session.add(ub.UserHiddenBook(user_id=int(current_user.id), book_id=int(book_id)))
    try:
        ub.session.commit()
    except Exception:
        ub.session.rollback()  # likely a dup/race; the row already exists
    return jsonify({"hidden": True})


@api_v1.route("/books/<int:book_id>/send", methods=["POST"])
@login_required_if_no_ano
def send_book_to_ereader(book_id):
    """Email a book to the user's e-reader (Kindle/Kobo), optionally converting.
    Body: {format, convert?: bool, emails?: "a@x,b@y"}. With no emails, sends to
    the user's configured kindle_mail. Reuses helper.send_mail. A book relayed
    only to other people's eReaders is not the sender's own download (fork
    #276), matching the classic send route."""
    guard = _require_real_user()
    if guard:
        return guard
    if not current_user.role_download():
        return _err("forbidden", "You don't have download permission", 403)
    if not config.get_mail_server_configured():
        return _err("mail_not_configured", "The server's email settings aren't configured", 400)

    data = request.get_json(silent=True) or {}
    book_format = (data.get("format") or "").strip().lower()
    if not book_format:
        return _err("invalid_request", "A book format is required", 400)
    convert = 1 if data.get("convert") else 0

    # Recipient: explicit list (validated) or the user's own kindle_mail.
    emails_raw = (data.get("emails") or "").strip()
    if emails_raw:
        try:
            recipients = valid_email(emails_raw)
        except Exception as ex:
            return _err("invalid_request", str(ex), 400)
    else:
        recipients = current_user.kindle_mail
        if not recipients:
            return _err("no_ereader_email",
                        "Add an e-reader email to your account first", 400)

    result = send_mail(book_id, book_format, convert, recipients, config.get_book_path(),
                       current_user.name, current_user.kindle_mail_subject)
    if result is None:
        if send_includes_own_address(current_user.kindle_mail, recipients):
            ub.update_download(book_id, int(current_user.id))
        record_email_activity(current_user, book_id, book_format)
        return jsonify({"ok": True, "message": "Book queued for sending to %s" % recipients})
    return _err("send_failed", "There was an error sending the book: %s" % result, 502)


# Formats a Kindle opens from a USB sideload, best first. EPUB is absent on purpose: Kindles only take
# EPUB through Send-to-Kindle, so for USB an EPUB is converted to AZW3 instead.
KINDLE_USB_FORMATS = ("AZW3", "MOBI", "AZW", "PDF", "TXT")
KINDLE_USB_CONVERT_FROM = ("EPUB", "FB2", "DOCX", "HTMLZ", "ODT", "RTF")


def _require_kindle_usb_access():
    guard = _require_real_user()
    if guard:
        return guard
    if not current_user.role_download():
        return _err("forbidden", "You don't have download permission", 403)
    if not getattr(config, "config_kindle_usb_enabled", False):
        return _err("kindle_usb_disabled", "Kindle USB is disabled", 404)
    return None


def kindle_usb_plan(available, converter_configured):
    """Decide what to put on the Kindle: (format, convert_from).

    An existing AZW3 wins. Otherwise a convertible source is turned into AZW3 when a converter is
    configured (convert_from names the source). With neither, fall back to the best format the
    Kindle can already read. (None, None) means nothing usable.
    """
    available = {f.upper() for f in available}
    if "AZW3" in available:
        return "AZW3", None
    if converter_configured:
        source = next((f for f in KINDLE_USB_CONVERT_FROM if f in available), None)
        if source:
            return "AZW3", source
    return next(((f, None) for f in KINDLE_USB_FORMATS if f in available), (None, None))


@api_v1.route("/books/<int:book_id>/kindle-usb", methods=["POST"])
@login_required_if_no_ano
def prepare_kindle_usb(book_id):
    """Pick (converting if needed) the file the browser should push to a USB-connected Kindle.

    The Kindle itself is reached from the browser over WebUSB, so the server only prepares the file.
    Conversion runs inline: the SPA has to wait for it before it can start the transfer. Returns
    {format, converted, filename, download_url}.
    """
    guard = _require_kindle_usb_access()
    if guard:
        return guard

    body = request.get_json(silent=True)
    owner_id = body.get("kindle_owner_id") if isinstance(body, dict) else None
    if type(owner_id) is not int:
        return _err("invalid_request", "A Kindle account ID is required", 400)
    if owner_id != current_user.id:
        return _err("kindle_account_changed", "The account changed before Kindle preparation", 409)

    book = calibre_db.get_filtered_book(book_id, allow_show_archived=True)
    if book is None:
        return _err("not_found", "Book not found", 404)

    available = [d.format.upper() for d in book.data]
    # Conversion persists another format in the shared library.
    can_convert = current_user.role_edit() and bool(getattr(config, "config_converterpath", None))
    chosen, source = kindle_usb_plan(available, can_convert)
    converted = False
    if source:
        err = convert_book_format(book.id, config.get_book_path(), source, chosen,
                                  current_user.name, blocking=True)
        if err:
            # A MOBI/PDF already in the library is still worth sending; only fail when there is nothing else.
            chosen, source = kindle_usb_plan([f for f in available if f != "AZW3"], False)
            if not chosen:
                return _err("convert_failed", "Could not convert this book for a Kindle: %s" % err, 502)
        else:
            converted = True
            calibre_db.session.expire_all()
    if not chosen:
        return _err("no_kindle_format", "No format of this book can be sent to a Kindle", 422)

    data = calibre_db.get_book_format(book.id, chosen)
    if data is None:
        return _err("not_found", "The %s file is missing" % chosen, 404)
    authors = " & ".join(a.name.replace("|", ",") for a in book.authors)
    stem = "%s - %s" % (book.title, authors) if authors else book.title
    # The Kindle's storage is FAT-like: strip what it rejects on top of get_valid_filename.
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", get_valid_filename(stem, replace_whitespace=False))
    return jsonify({
        "format": chosen,
        "converted": converted,
        "filename": stem + "." + chosen.lower(),
        # The download route ignores its trailing name segment, so leave it off: titles can hold # and ?.
        "download_url": "/download/%s/%s" % (book.id, chosen.lower()),
    })


@api_v1.route("/kindle-usb/resolve", methods=["POST"])
@login_required_if_no_ano
def resolve_kindle_usb_files():
    """Tell the browser which library books the files on a USB Kindle are.

    Body: {files: [filename, ...]}. Returns {items: [{file, book}]} in the same order, `book` being
    null for a file this library does not know. Only books the user may see are matched.
    """
    guard = _require_kindle_usb_access()
    if guard:
        return guard

    data = request.get_json(silent=True)
    files = data.get("files") if isinstance(data, dict) else None
    if (not isinstance(files, list) or len(files) > kindle_usb.MAX_FILES
            or not all(isinstance(f, str) and len(f) <= 512 for f in files)):
        return _err("invalid_request", "A list of file names is required", 400)

    wanted = set()
    for name in files:
        wanted.update(key for key, _ in kindle_usb.candidate_keys(name))
    title_index = {}
    if wanted:
        rows = calibre_db.session.query(db.Books.id, db.Books.title) \
            .filter(calibre_db.common_filters(allow_show_archived=True)).all()
        for book_id, title in rows:
            key = kindle_usb.name_key(title)
            if key in wanted:
                title_index.setdefault(key, []).append(book_id)

    books = {}
    ids = {i for group in title_index.values() for i in group}
    if ids:
        for book in calibre_db.session.query(db.Books).filter(db.Books.id.in_(ids)).all():
            books[book.id] = book
    author_keys = {i: kindle_usb.book_author_keys([a.name for a in b.authors]) for i, b in books.items()}

    from .serializers import cover_url_for  # local import, as in the covers helper above

    items = []
    for name in files:
        book_id = kindle_usb.match_book(name, title_index, lambda i: author_keys.get(i, set()))
        book = books.get(book_id)
        items.append({
            "file": name,
            "book": None if book is None else {
                "id": book.id,
                "title": book.title,
                "authors": [a.name.replace("|", ",") for a in book.authors],
                "cover_url": cover_url_for(book, "sm"),
            },
        })
    return jsonify({"items": items})


@api_v1.route("/send-recipients", methods=["GET"])
@login_required_if_no_ano
def list_send_recipients():
    """Other users' eReaders an admin can send a book to (fork #276, #2296).

    The classic book page offers these as checkboxes; this is the New UI's
    source for the same list. The addresses are other people's contact
    details, so only an admin gets them. Everyone else gets an empty list
    rather than an error, so the send panel needs no role logic of its own.
    """
    guard = _require_real_user()
    if guard:
        return guard
    user_library.mark_response_user_specific()
    others = []
    if current_user.role_admin():
        for user in other_users_with_ereader(current_user.id):
            others.append({"id": user.id, "name": user.name,
                           "emails": ereader_addresses(user.kindle_mail)})
    return jsonify({"others": others})


def _queue_outcome(result):
    """``(state, message, error)`` of one queue attempt; ``error`` is the
    ``(code, HTTP status)`` of a refusal, or ``None``."""
    if result.reason == "already_on_device":
        return "already_on_device", "This book is already on that device", None
    if result.reason == "insufficient_storage":
        return None, (
            "This device does not have enough reported free space for this book"
        ), ("insufficient_storage", 409)
    if result.delivery.state == device_delivery.FAILED:
        return None, result.reason, ("no_readable_format", 422)
    return result.delivery.state, (
        "Book queued for this device"
        if result.created else "This book is already queued for this device"
    ), None


@api_v1.route("/device-deliveries/batch", methods=["POST"])
@login_required_if_no_ano
def queue_books_for_device():
    """Queue up to ``BATCH_MEMBERSHIP_LIMIT`` books for one of this user's readers.

    Body: {device, book_ids}. Every book gets its own outcome, so one book the
    reader cannot open does not hold back the rest of the selection.
    """
    guard = _require_real_user()
    if guard:
        return guard
    if not current_user.role_download():
        return _err("forbidden", "You don't have download permission", 403)

    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    public_id = data.get("device")
    if not isinstance(public_id, str) or not public_id or len(public_id) > 36:
        return _err("invalid_request", "A device is required", 400)
    book_ids = data.get("book_ids")
    if (not isinstance(book_ids, list) or not book_ids
            or any(type(book_id) is not int or book_id <= 0 for book_id in book_ids)):
        return _err("invalid_request", "book_ids must list positive integers", 400)
    if len(book_ids) > BATCH_MEMBERSHIP_LIMIT:
        return _err(
            "batch_too_large",
            "book_ids accepts at most {} items".format(BATCH_MEMBERSHIP_LIMIT),
            400, max_items=BATCH_MEMBERSHIP_LIMIT,
        )

    books = {
        book.id: book
        for book in calibre_db.session.query(db.Books)
        .filter(db.Books.id.in_(book_ids))
        .filter(calibre_db.common_filters(allow_show_archived=True, allow_show_hidden=True))
        .all()
    }
    results = []
    try:
        for book_id in dict.fromkeys(book_ids):
            state, message, error = None, "Book not found", ("not_found", 404)
            if book_id in books:
                state, message, error = _queue_outcome(device_delivery.queue_book_for_device(
                    session=ub.session,
                    user_id=int(current_user.id),
                    device_public_id=public_id,
                    book=books[book_id],
                ))
            results.append(
                {"book_id": book_id, "status": "succeeded", "state": state} if error is None
                else {"book_id": book_id, "status": "failed",
                      "error": {"code": error[0], "message": message}}
            )
        ub.session.commit()
    except device_delivery.DeliveryValidationError as error:
        ub.session.rollback()
        return _err("device_not_found", str(error), 404)
    except Exception:
        ub.session.rollback()
        raise
    return jsonify({"results": results})


@api_v1.route("/books/<int:book_id>/device-deliveries", methods=["POST"])
@login_required_if_no_ano
def queue_book_for_device(book_id):
    """Queue a pull delivery for one registered device owned by this user."""
    guard = _require_real_user()
    if guard:
        return guard
    if not current_user.role_download():
        return _err("forbidden", "You don't have download permission", 403)

    data = request.get_json(silent=True)
    public_id = data.get("device") if isinstance(data, dict) else None
    if not isinstance(public_id, str) or not public_id or len(public_id) > 36:
        return _err("invalid_request", "A device is required", 400)

    book = calibre_db.get_filtered_book(
        book_id, allow_show_archived=True, allow_show_hidden=True,
    )
    if book is None:
        return _err("not_found", "Book not found", 404)

    try:
        result = device_delivery.queue_book_for_device(
            session=ub.session,
            user_id=int(current_user.id),
            device_public_id=public_id,
            book=book,
        )
        ub.session.commit()
    except device_delivery.DeliveryValidationError as error:
        ub.session.rollback()
        return _err("device_not_found", str(error), 404)
    except Exception:
        ub.session.rollback()
        raise

    state, message, error = _queue_outcome(result)
    if error is not None:
        return _err(error[0], message, error[1])
    body = {"queued": bool(result.created), "state": state, "message": message}
    if result.delivery is not None:
        body.update(delivery_id=result.delivery.id, format=result.delivery.format)
    return jsonify(body)
