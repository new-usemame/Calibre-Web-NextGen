# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
Hardcover.app GraphQL API client for syncing reading progress and annotations.

This module provides a client for interacting with Hardcover's GraphQL API to:
- Track reading progress
- Sync book annotations/highlights
- Manage reading journal entries
- Update book status (Want to Read, Reading, Read)
"""

from datetime import datetime, timezone
import base64
import json
from os import getenv
import time

import requests
from flask import has_request_context

from .. import logger

log = logger.create()

# API Configuration. The env override exists for integration testing against
# a local mock; production deployments leave it unset.
GRAPHQL_ENDPOINT = getenv("HARDCOVER_API_ENDPOINT", "https://api.hardcover.app/v1/graphql")
REQUEST_TIMEOUT = 10  # seconds
# Hardcover refuses with 429 once an account has asked too much in a minute.
BUSY_WAITS = (15, 30, 60)  # seconds


def token_status(token):
    """Return privacy-safe presence, validity, and JWT expiry metadata."""
    status = {"present": False, "valid": None, "expires_at": None, "expired": None}
    if not isinstance(token, str) or not token.strip():
        return status
    token = token.strip().replace("Bearer ", "", 1)
    status["present"] = True

    parts = token.split(".")
    if len(parts) == 3:
        try:
            payload = parts[1] + "=" * (-len(parts[1]) % 4)
            exp = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8")).get("exp")
            if isinstance(exp, (int, float)) and not isinstance(exp, bool):
                expiry = datetime.fromtimestamp(exp, tz=timezone.utc)
                status["expires_at"] = int(exp * 1000)
                status["expired"] = expiry <= datetime.now(timezone.utc)
        except (ValueError, TypeError, json.JSONDecodeError):
            pass

    try:
        response = requests.post(
            GRAPHQL_ENDPOINT,
            json={"query": "{ me { id } }", "variables": {}},
            headers={"Content-Type": "application/json", "Authorization": "Bearer {}".format(token)},
            timeout=3,
        )
        if response.status_code == 401:
            status["valid"] = False
        else:
            response.raise_for_status()
            body = response.json()
            status["valid"] = not body.get("errors") and bool((body.get("data") or {}).get("me"))
    except (requests.RequestException, ValueError):
        status["valid"] = None
    return status

# Book Status Constants (Hardcover status IDs)
STATUS_WANT_TO_READ = 1
STATUS_READING = 2
STATUS_READ = 3

# Progress Calculation Constants
MAX_PROGRESS_PERCENTAGE = 100
DECIMAL_PLACES = 2  # For rounding percentages

USER_BOOK_FRAGMENT = """
    fragment userBookFragment on user_books {
        id
        status_id
        book_id
        book {
            slug
            title
        }
        edition  {
            id
            pages
        }
        user_book_reads(order_by: {started_at: desc}, where: {finished_at: {_is_null: true}}) {
            id
            started_at
            finished_at
            edition_id
            progress_pages
        }
    }"""


def escape_markdown(text):
    """Escape markdown special characters to prevent injection.

    Escapes both markdown syntax and HTML to prevent injection attacks
    when annotations are displayed on Hardcover.
    """
    if not text:
        return text
    # Order matters: backslash must be first to avoid double-escaping
    # Remove '-' and '.' as they don't need escaping in most markdown flavors
    # Add '<' and '>' to prevent HTML injection
    special_chars = ['\\', '`', '*', '_', '{', '}', '[', ']', '(', ')', '#', '+', '!', '|', '<', '>']
    for char in special_chars:
        text = text.replace(char, '\\' + char)
    return text


class MissingHardcoverToken(Exception):
    """Exception raised when Hardcover API token is missing."""
    pass


class HardcoverBusy(Exception):
    """Hardcover refused because the account asked too much, also after waiting."""


class HardcoverClient:
    _busy_waits = BUSY_WAITS

    def __init__(self, token: str):
        if not token:
            raise MissingHardcoverToken("Hardcover API token is required")
        self.endpoint = GRAPHQL_ENDPOINT
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        try:
            self.privacy = self.get_privacy()
        except Exception as e:
            log.error(f"Error fetching Hardcover account privacy setting: {e}")
            raise

    def get_privacy(self):
        query = """
            {
                me {
                    account_privacy_setting_id
                }
            }"""
        response = self.execute(query)
        me = response.get("me") or []
        return ((me[0] if me else None) or {}).get("account_privacy_setting_id", 1)

    def get_user_book(self, ids):
        ids = self.parse_identifiers(ids)
        # Return None if no hardcover identifiers present
        if not ids or not any(key in ids for key in ["hardcover-edition", "hardcover-id", "hardcover-slug"]):
            log.warning("No Hardcover identifiers (hardcover-id, hardcover-edition, or hardcover-slug) found for book. Skipping Hardcover sync.")
            return None

        query = ""
        variables = {}
        if "hardcover-edition" in ids:
            query = """
                query ($query: Int) {
                    me {
                        user_books(where:  {edition_id: {_eq: $query}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["query"] = ids["hardcover-edition"]
        elif "hardcover-id" in ids:
            query = """
                query ($query: Int) {
                    me {
                        user_books(where: {book: {id: {_eq: $query}}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["query"] = ids["hardcover-id"]
        elif "hardcover-slug" in ids:
            query = """
                query ($slug: String!) {
                    me {
                        user_books(where: {book: {slug: {_eq: $slug}}}) {
                            ...userBookFragment
                        }
                    }
                }"""
            variables["slug"] = ids["hardcover-slug"]
        query += USER_BOOK_FRAGMENT
        response = self.execute(query, variables)
        me = response.get("me") or []
        user_books = (me[0].get("user_books") if me else None) or []
        return next(iter(user_books), None)

    # TODO Add option for autocreate if missing books instead of forcing it.
    def update_reading_progress(self, identifiers, progress_percent):
        # Our devices and the web reader finish a book at 99% (the tail is notes
        # and index), so Hardcover must agree or a finished book stays Reading
        # there (#2289). Imported here: kosync imports cps.kobo, which imports us.
        from ..progress_syncing.protocols.kosync import FINISHED_PERCENT_THRESHOLD
        if progress_percent >= FINISHED_PERCENT_THRESHOLD:
            progress_percent = MAX_PROGRESS_PERCENTAGE
        ids = self.parse_identifiers(identifiers)
        if len(ids) != 0:
            book = self.get_user_book(ids)
            # Book doesn't exist, add it in Reading status
            if not book:
                book = self.add_book(ids, status=STATUS_READING)
            if not book:
                log.warning("Book not on Hardcover and could not be added, skipping progress sync")
                return
            # Book is either WTR or Read, and we aren't finished reading
            if book.get("status_id") != STATUS_READING and progress_percent != MAX_PROGRESS_PERCENTAGE:
                # A rejected mutation returns user_book: null; keep the fetched row
                book = self.change_book_status(book, STATUS_READING) or book
            # Book is already marked as read, and we are also done
            if book.get("status_id") == STATUS_READ and progress_percent == MAX_PROGRESS_PERCENTAGE:
                return
            # A user_book without a chosen edition serializes as "edition": null —
            # the key is present, so .get("edition", {}) does not protect here
            edition = book.get("edition") or {}
            pages = edition.get("pages") or 0
            if not pages:
                # Books added by the auto-match, the review page or a shelf
                # sync carry no edition, so they could never show progress.
                # Pick one with a page count and use it for this read.
                edition = self.edition_for_progress(book, ids) or edition
                pages = edition.get("pages") or 0
            if not pages:
                if progress_percent == MAX_PROGRESS_PERCENTAGE:
                    # Finishing needs no page count (#2289). Without an edition
                    # the page progress below cannot be written, but a finished
                    # book is still Read, and it used to stay "Reading" forever.
                    self.change_book_status(book, STATUS_READ)
                    return
                log.info("Hardcover user_book has no edition page count; progress not synced. "
                         "Pick an edition for the book on Hardcover to enable page-based progress.")
            if pages:
                pages_read = round(pages * (progress_percent / 100))
                read = next(iter(book.get("user_book_reads") or []), None)
                if not read:
                    # A book just added, or moved from Want to Read, has no
                    # read yet: open one, or its first progress is lost (#3237).
                    read = self.add_read(dict(book, edition=edition), pages_read)
                if not read:
                    if progress_percent == MAX_PROGRESS_PERCENTAGE:
                        self.change_book_status(book, STATUS_READ)
                    return
                else:
                    mutation = """
                    mutation ($readId: Int!, $pages: Int, $editionId: Int, $startedAt: date, $finishedAt: date) {
                        update_user_book_read(id: $readId, object: {
                            progress_pages: $pages,
                            edition_id: $editionId,
                            started_at: $startedAt,
                            finished_at: $finishedAt
                        }) {
                            id
                        }
                    }"""
                    variables = {
                        "readId": int(read.get("id")),
                        "pages": pages_read,
                        "editionId": int(edition["id"]) if edition.get("id") else None,
                        "startedAt": read.get("started_at")
                        or datetime.now().strftime("%Y-%m-%d"),
                        "finishedAt": (
                            datetime.now().strftime("%Y-%m-%d")
                            if progress_percent == MAX_PROGRESS_PERCENTAGE
                            else None
                        ),
                    }
                    if progress_percent == MAX_PROGRESS_PERCENTAGE:
                        self.change_book_status(book, STATUS_READ)
                    self.execute(query=mutation, variables=variables)
            return
        else:
            return

    # reading_format_id of e-book editions (see Hardcover.FORMATS in the
    # metadata provider). Preferred: these sync from e-readers.
    EBOOK_READING_FORMAT = 4

    def edition_for_progress(self, user_book, ids):
        """Choose an edition with a page count for a user_book that has none.

        In order: the book's own ``hardcover-edition`` identifier, Hardcover's
        default e-book then physical edition, then the most shelved edition
        with pages (e-books first). The choice is also saved on the user_book
        so Hardcover shows it, best effort. Returns ``{"id", "pages"}`` or
        None, in which case progress stays unsynced as before.
        """
        book_id = user_book.get("book_id")
        if not book_id:
            return None
        preferred = ids.get("hardcover-edition")
        candidates = self._editions_with_pages(int(book_id), edition_ids=[int(preferred)]) if preferred else []
        chosen = next(iter(candidates), None)
        if chosen is None:
            defaults = self._default_edition_ids(int(book_id))
            candidates = self._editions_with_pages(int(book_id), edition_ids=defaults) if defaults else []
            by_id = {str(e.get("id")): e for e in candidates}
            chosen = next((by_id[str(d)] for d in defaults if str(d) in by_id), None)
        if chosen is None:
            candidates = (self._editions_with_pages(int(book_id), ebooks_only=True)
                          or self._editions_with_pages(int(book_id)))
            chosen = next(iter(candidates), None)
        if chosen is None:
            return None
        edition = {"id": int(chosen["id"]), "pages": int(chosen["pages"])}
        log.info("Hardcover user_book %s had no edition with pages; using edition %s (%s pages)",
                 user_book.get("id"), edition["id"], edition["pages"])
        self._set_user_book_edition(user_book, edition["id"])
        return edition

    def _editions_with_pages(self, book_id, edition_ids=None, ebooks_only=False):
        """The book's editions that have a page count.

        ``users_count`` only orders the fallback choice; if the schema refuses
        it, the query is retried with the fields the client already relies on.
        """
        # Filter and order before limiting: popular books can have thousands
        # of editions, and their own/default e-book may be beyond the first 100.
        where = {"book_id": {"_eq": book_id}, "pages": {"_gt": 0}}
        if edition_ids is not None:
            where["id"] = {"_in": edition_ids}
        if ebooks_only:
            where["reading_format_id"] = {"_eq": self.EBOOK_READING_FORMAT}
        query = """
            query ($where: editions_bool_exp!, $order: [editions_order_by!], $limit: Int!) {
                editions(where: $where, order_by: $order, limit: $limit) {
                    id
                    pages
                    reading_format_id%s
                }
            }"""
        for extra in ("\n                    users_count", ""):
            order = ([{"users_count": "desc_nulls_last"}] if extra else []) + [{"id": "asc"}]
            try:
                response = self.execute(query % extra, {
                    "where": where, "order": order,
                    "limit": len(edition_ids) if edition_ids is not None else 1,
                })
            except Exception as e:
                log.debug(f"Hardcover editions query failed for book {book_id}: {e}")
                continue
            return [e for e in (response.get("editions") or []) if e and e.get("id") and e.get("pages")]
        log.warning(f"Could not list Hardcover editions for book {book_id}")
        return []

    def _default_edition_ids(self, book_id):
        """Hardcover's default e-book and physical editions, when it exposes them."""
        try:
            response = self.execute("""
                query ($id: Int!) {
                    books(where: {id: {_eq: $id}}, limit: 1) {
                        default_ebook_edition_id
                        default_physical_edition_id
                    }
                }""", {"id": book_id})
        except Exception as e:
            log.debug(f"Hardcover default editions unavailable for book {book_id}: {e}")
            return []
        books = response.get("books") or []
        row = (books[0] if books else None) or {}
        return [row.get(k) for k in ("default_ebook_edition_id", "default_physical_edition_id") if row.get(k)]

    def _set_user_book_edition(self, user_book, edition_id):
        """Record the chosen edition on the user_book; failure is only logged."""
        try:
            response = self.execute("""
                mutation ($id: Int!, $edition_id: Int!) {
                    update_user_book(id: $id, object: {edition_id: $edition_id}) {
                        error
                    }
                }""", {"id": int(user_book.get("id")), "edition_id": int(edition_id)})
            error = (response.get("update_user_book") or {}).get("error")
            if error:
                log.warning(f"Hardcover update_user_book edition error: {error}")
        except Exception as e:
            log.warning(f"Could not set the edition of Hardcover user_book {user_book.get('id')}: {e}")

    def mark_book_read(self, identifiers):
        """Mirror a manual "mark as read" into the user's Hardcover library (#2289).

        A book that is not on Hardcover yet is added as Read; one that is there
        in any other status moves to Read. Returns the user_book, or None when
        Hardcover could not match or add the book.
        """
        ids = self.parse_identifiers(identifiers)
        book = self.get_user_book(ids)
        if not book:
            return self.add_book(ids, status=STATUS_READ)
        if book.get("status_id") == STATUS_READ:
            return book
        return self.change_book_status(book, STATUS_READ) or None

    def change_book_status(self, book, status):
        mutation = (
            """
            mutation ($id:Int!, $status_id: Int!) {
                update_user_book(id: $id, object: {status_id: $status_id}) {
                    error
                    user_book {
                        ...userBookFragment
                    }
                }
            }"""
            + USER_BOOK_FRAGMENT
        )
        variables = {"id": book.get("id"), "status_id": status}
        response = self.execute(query=mutation, variables=variables)
        result = response.get("update_user_book") or {}
        if result.get("error"):
            log.warning(f"Hardcover update_user_book error: {result['error']}")
        return result.get("user_book") or {}


    def add_journal_entry(self, identifiers, note_text, progress_percent=None, progress_page=None, highlighted_text=None, highlight_color=None, source_tag=None):
        """
        Add a journal entry (reading note) to Hardcover.

        Args:
            identifiers: Book identifiers (hardcover-id, hardcover-edition, isbn)
            note_text: The note text to add
            progress_percent: Optional reading progress (0-100)
            highlighted_text: Optional highlighted quote
            source_tag: Optional tag that names the reader the entry came from

        Returns:
            Response from Hardcover API or None if failed
        """
        ids = self.parse_identifiers(identifiers)
        if len(ids) == 0:
            log.warning("No valid Hardcover identifiers found")
            return None

        book = self.get_user_book(ids)
        if not book:
            log.warning("Book not found on Hardcover, cannot add journal entry")
            return None

        user_book_id = book.get("book_id")
        if not user_book_id:
            log.warning("No user_book_id found")
            return None

        # Combine highlighted text and note
        # Escape markdown special characters to prevent injection
        journal_text = ""
        if highlighted_text:
            escaped_highlight = escape_markdown(highlighted_text)
            if note_text:
                escaped_note = escape_markdown(note_text)
                journal_text = f'> {escaped_highlight}' + '\n\n -- ' + escaped_note
            else:
                journal_text = f'> {escaped_highlight}'
        elif note_text:
            # This shouldn't happen but just in case
            journal_text = escape_markdown(note_text)
        else:
            log.warning("No text provided for journal entry")
            return None

        # Calculate page number and prepare metadata if progress is provided
        metadata = {}
        if progress_percent is not None or progress_page is not None:
            pages = (book.get("edition") or {}).get("pages") or 0

            # Calculate actual page number from percentage or use provided page
            page_number = progress_page if progress_page else round(pages * (progress_percent / 100))

            # Calculate percentage from page number if only page was provided
            page_percent = round((page_number / pages) * 100, DECIMAL_PLACES) if pages else None

            # Use provided percentage or calculated percentage
            percent = round(progress_percent, DECIMAL_PLACES) if progress_percent is not None else page_percent

            # Match Hardcover's web UI metadata structure for progress tracking
            metadata["position"] = {
                "type": "pages",           # Progress type (pages vs. percentage)
                "value": page_number,      # Current page number
                "percent": percent,        # Overall progress percentage
                "possible": pages          # Total pages in book
            }
            log.info(f"Calculated page {page_number} from {progress_percent:.1f}% of {pages} pages")

        mutation = """
            mutation ($bookId: Int!, $entry: String!, $event: String!, $privacySettingId: Int!, $editionId: Int, $actionAt: date, $tags: [BasicTag]!, $metadata: jsonb) {
                insert_reading_journal(object: {
                    book_id: $bookId,
                    entry: $entry,
                    event: $event,
                    privacy_setting_id: $privacySettingId,
                    edition_id: $editionId,
                    action_at: $actionAt,
                    tags: $tags,
                    metadata: $metadata
                }) {
                    errors
                    id
                    reading_journal {
                        id
                        entry
                    }
                }
            }"""
        variables = {
            "bookId": int(book.get("book_id")),
            "entry": journal_text,
            # quote or note in Hardcover,
            "event": "note" if note_text else "quote",
            "privacySettingId": self.privacy,
            "editionId": int(book["edition"]["id"]) if (book.get("edition") or {}).get("id") else None,
            "tags": [
                {"tag": "CWA", "category": "general", "spoiler": False}
            ],
            "metadata": metadata if metadata else None
        }

        if source_tag:
            variables["tags"].append({"tag": source_tag, "category": "general", "spoiler": False})

        # Add the highlight color as a tag
        if highlight_color:
            variables["tags"].append({"tag": highlight_color, "category": "general", "spoiler": False})

        try:
            response = self.execute(query=mutation, variables=variables)

            if not response:
                log.error("Empty response from Hardcover API")
                return None

            errors = (response.get("insert_reading_journal") or {}).get("errors")
            if errors:
                log.error(f"Hardcover journal entry errors: {errors}")
                return None

            journal_entry = (response.get("insert_reading_journal") or {}).get("reading_journal")
            if not journal_entry:
                log.error("No journal entry returned in response")
                return None

            return journal_entry
        except requests.exceptions.Timeout as e:
            log.error(f"Timeout syncing to Hardcover: {e}")
            return None
        except requests.exceptions.RequestException as e:
            log.error(f"Network error syncing to Hardcover: {e}")
            return None
        except (KeyError, AttributeError) as e:
            log.error(f"Malformed Hardcover API response: {e}")
            return None
        except HardcoverBusy:
            raise
        except Exception as e:
            log.error(f"Unexpected error adding journal entry: {e}")
            import traceback
            log.error(traceback.format_exc())
            return None


    def update_journal_entry(self, journal_id: int, note_text: str | None = None, highlighted_text: str | None = None):
        """
        Update a journal entry (reading note) in Hardcover.

        Args:
            journal_id: The ID of the journal entry to update
            note_text: The note text to update
            highlighted_text: The highlighted text to update
        """
        # Combine highlighted text and note
        # Escape markdown special characters to prevent injection
        journal_text = ""
        if highlighted_text:
            escaped_highlight = escape_markdown(highlighted_text)
            if note_text:
                escaped_note = escape_markdown(note_text)
                journal_text = f'> {escaped_highlight}' + '\n\n -- ' + escaped_note
            else:
                journal_text = f'> {escaped_highlight}'
        elif note_text:
            # This shouldn't happen but just in case
            journal_text = escape_markdown(note_text)
        else:
            log.warning("No text provided for journal entry")
            return None
        mutation = """
            mutation ($journalId: Int!, $entry: String!, $event: String!) {
                update_reading_journal(id: $journalId, object: {
                    entry: $entry,
                    event: $event,
                }) {
                    errors
                    id
                }
            }"""
        variables = {
            "journalId": journal_id,
            "entry": journal_text,
            # quote or note in Hardcover,
            "event": "note" if note_text else "quote",
        }
        try:
            response = self.execute(query=mutation, variables=variables)

            if not response:
                log.error("Empty response from Hardcover API")
                return None

            errors = (response.get("update_reading_journal") or {}).get("errors")
            if errors:
                log.error(f"Hardcover journal entry errors: {errors}")
                return None

            updated_id = (response.get("update_reading_journal") or {}).get("id")
            if not updated_id:
                log.error("No journal entry returned in response")
                return None

            return {"id": updated_id}
        except requests.exceptions.Timeout as e:
            log.error(f"Timeout syncing to Hardcover: {e}")
            return None
        except requests.exceptions.RequestException as e:
            log.error(f"Network error syncing to Hardcover: {e}")
            return None
        except (KeyError, AttributeError) as e:
            log.error(f"Malformed Hardcover API response: {e}")
            return None
        except HardcoverBusy:
            raise
        except Exception as e:
            log.error(f"Unexpected error adding journal entry: {e}")
            import traceback
            log.error(traceback.format_exc())
            return None

    def delete_journal_entry(self, journal_id: int):
        """
        Delete a journal entry from Hardcover.

        Args:
            journal_id: The ID of the journal entry to delete

        Returns:
            The deleted journal entry ID or None if failed
        """
        mutation = """
            mutation ($journal_id: Int!) {
                delete_reading_journal(id: $journal_id) {
                    id
                }
            }"""
        variables = {"journal_id": journal_id}
        response = self.execute(query=mutation, variables=variables)
        return (response.get("delete_reading_journal") or {}).get("id")

    def add_book(self, identifiers, status=1):
        ids = self.parse_identifiers(identifiers)
        # Return None if no hardcover-id present (required for adding book)
        if not ids or "hardcover-id" not in ids:
            log.warning("No hardcover-id identifier found for book. Cannot add book to Hardcover. Please fetch metadata to add Hardcover identifiers.")
            return None

        book_id = int(ids.get("hardcover-id"))
        edition_id = (
            int(ids.get("hardcover-edition"))
            if ids.get("hardcover-edition")
            else None
        )
        result = self._insert_user_book(book_id, edition_id, status)
        error = str(result.get("error") or "")
        if error:
            log.warning(f"Hardcover insert_user_book error: {error}")
        if "find that book" in error.lower():
            # Hardcover merges duplicate books and retires the old book id,
            # so a hardcover-id stored in Calibre metadata can go stale
            # ("We weren't able to find that book. Was it deleted?").
            # Re-resolve the current id from the other identifiers and
            # retry once (fork #433 follow-up).
            resolved = self._resolve_book_id(ids)
            if resolved and resolved != book_id:
                log.info(f"Stored hardcover-id {book_id} is stale (book likely "
                         f"merged on Hardcover); retrying with current id {resolved}")
                result = self._insert_user_book(resolved, edition_id, status)
                retry_error = str(result.get("error") or "")
                if retry_error:
                    log.warning(f"Hardcover insert_user_book retry error: {retry_error}")
            else:
                log.warning(f"Hardcover does not know book id {book_id} and it could "
                            f"not be re-resolved from the book's other identifiers. "
                            f"Refresh the book's metadata (Edit book -> Fetch metadata) "
                            f"to update its Hardcover identifiers.")
        return result.get("user_book") or None

    def _insert_user_book(self, book_id, edition_id, status):
        """Run the insert_user_book mutation; returns the (null-normalized)
        insert_user_book result object, with "error" / "user_book" keys."""
        mutation = (
            """
            mutation ($object: UserBookCreateInput!) {
                insert_user_book(object: $object) {
                    error
                    user_book {
                        ...userBookFragment
                    }
                }
            }"""
            + USER_BOOK_FRAGMENT
        )
        variables = {
            "object": {
                "book_id": book_id,
                "edition_id": edition_id,
                "status_id": status,
                "privacy_setting_id": self.privacy,
            }
        }
        response = self.execute(query=mutation, variables=variables)
        return response.get("insert_user_book") or {}

    def _resolve_book_id(self, ids):
        """Resolve the CURRENT Hardcover book id for possibly-stale identifiers.

        Editions survive Hardcover book merges (they are re-parented to the
        canonical book), so the edition id is the strongest signal; the slug
        is the fallback. Returns the resolved book id or None.
        """
        try:
            if ids.get("hardcover-edition"):
                query = """
                    query ($id: Int!) {
                        editions(where: {id: {_eq: $id}}, limit: 1) {
                            book_id
                        }
                    }"""
                response = self.execute(query, {"id": int(ids["hardcover-edition"])})
                editions = response.get("editions") or []
                resolved = ((editions[0] if editions else None) or {}).get("book_id")
                if resolved:
                    return int(resolved)
            if ids.get("hardcover-slug"):
                query = """
                    query ($slug: String!) {
                        books(where: {slug: {_eq: $slug}}, limit: 1) {
                            id
                        }
                    }"""
                response = self.execute(query, {"slug": ids["hardcover-slug"]})
                books = response.get("books") or []
                resolved = ((books[0] if books else None) or {}).get("id")
                if resolved:
                    return int(resolved)
        except Exception as e:
            log.warning(f"Could not re-resolve Hardcover book id: {e}")
        return None

    def add_read(self, book, pages=0):
        mutation = """
            mutation ($id: Int!, $pages: Int, $editionId: Int, $startedAt: date) {
                insert_user_book_read(user_book_id: $id, user_book_read: {
                    progress_pages: $pages,
                    edition_id: $editionId,
                    started_at: $startedAt,
                }) {
                    error
                    user_book_read {
                        id
                        started_at
                        finished_at
                        edition_id
                        progress_pages
                    }
                }
            }"""
        variables = {
            "id": int(book.get("id")),
            "editionId": (
                int((book.get("edition") or {}).get("id"))
                if (book.get("edition") or {}).get("id")
                else None
            ),
            "pages": pages,
            "startedAt": datetime.now().strftime("%Y-%m-%d"),
        }
        response = self.execute(query=mutation, variables=variables)
        result = response.get("insert_user_book_read") or {}
        if result.get("error"):
            log.warning(f"Hardcover insert_user_book_read error: {result['error']}")
        return result.get("user_book_read")

    def parse_identifiers(self, identifiers):
        if type(identifiers) != dict:
            return {id.type: id.val for id in identifiers if "hardcover" in id.type}
        return identifiers

    def execute(self, query, variables=None):
        payload = {"query": query, "variables": variables or {}}
        while True:
            response = requests.post(self.endpoint, json=payload, headers=self.headers,
                                     timeout=REQUEST_TIMEOUT)
            if response.status_code != 429:
                self._busy_waits = BUSY_WAITS
                break
            # A refused request did nothing, so it can be sent again. Only a
            # worker may wait: a request that sleeps stops the whole app. Once
            # the waits are used up, the rest of this client's work fails at once.
            if not self._busy_waits or has_request_context():
                raise HardcoverBusy("Hardcover is busy (429 Too Many Requests)")
            wait, *self._busy_waits = self._busy_waits
            log.info("Hardcover is busy, trying again in %s seconds", wait)
            time.sleep(wait)
        try:
            response.raise_for_status()
        except requests.exceptions.HTTPError as e:
            # 401 Unauthorized means invalid/missing token - treat as missing token
            if response.status_code == 401:
                raise MissingHardcoverToken("Invalid or expired Hardcover API token")
            raise Exception(f"HTTP error occurred: {e}")
        result = response.json()
        if "errors" in result:
            raise Exception(f"GraphQL error: {result['errors']}")
        return result.get("data", {})
