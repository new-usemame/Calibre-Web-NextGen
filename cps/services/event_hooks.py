# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tell an address someone entered when something happens (#2857).

A person's own events (a book started, finished, rated, put on a shelf) are
taken from the rows as they are saved, because Kobo sync, KOReader sync, the
reader and both interfaces all write them. The rest is looked up every
``POLL_SECONDS``: new books and failed imports come from another process, and
requests have their own database transactions.

One thread does all of it and works with plain values, so nothing here can slow
or break the thing it reports. What is waiting to be sent is only in memory.
"""

import json
import threading
import time
from collections import deque, namedtuple
from contextlib import contextmanager
from datetime import datetime, timezone
from itertools import chain
from urllib.parse import urlsplit

import requests
import sqlalchemy as sa
from babel.support import Translations

from .. import config, constants, logger

log = logger.create()

KINDS = ("ntfy", "json")
SAVED = ("started", "finished", "rated", "shelf_added")
PERSONAL = SAVED + ("request_arrived",)
SERVER = ("book_added", "import_failed", "request_waiting")  # admins only
MAX_PER_USER = 10

SETTLE_SECONDS = 3      # a Kobo reports a week of reading in one go
POLL_SECONDS = 30
LONGEST_HOLD = 600      # an import that never pauses is reported in parts
RETRY_AFTER = (15, 120)
SHOWN = 5               # books named in one phone message

Hook = namedtuple("Hook", "id user_id user locale kind url token events link_base")
Event = namedtuple("Event", "name time user_id book_id extra")

_wake = threading.Condition()
_events = deque()
_outbox = {}            # hook id -> deque of (name, items)
_due = {}               # hook id -> (when to try again, failures so far)
_newest = {}            # source -> (highest id at the last look, held since)
_watched = frozenset()  # accounts whose own events someone wants
_polling = False
_next_poll = 0.0
_thread = None


def web_address(text):
    """The address as typed, with a scheme put in front if it has none, or None."""
    text = str(text or "").strip()
    if text and "://" not in text:
        # At home, such as 192.168.1.5:8080/x or ntfy.lan/x, it is rarely https.
        host = text.split("/")[0]
        at_home = ":" in host or host.replace(".", "").isdigit() or "." not in host \
            or host.endswith((".local", ".lan", ".home", ".internal", ".home.arpa"))
        text = ("http://" if at_home else "https://") + text
    try:
        parts = urlsplit(text)
        good = parts.scheme in ("http", "https") and parts.hostname and (parts.port or True)
    except ValueError:
        good = False
    return text if good and len(text) <= 2000 and not any(c.isspace() for c in text) else None


def allowed(user):
    return bool(user.role_admin() or config.config_reader_notifications)


# What people do ---------------------------------------------------------

@contextmanager
def quiet(session):
    """Rows moved between books inside this aren't something a person did."""
    session.info["event_hooks_quiet"] = True
    try:
        yield
        session.flush()
    finally:
        session.info.pop("event_hooks_quiet", None)


def collect(session):
    """After a flush: note what these rows say. Sent once they are committed."""
    if not _watched or session.info.get("event_hooks_quiet"):
        return
    from .. import ub
    for row in chain(session.new, session.dirty):
        name, extra, user_id = None, {}, getattr(row, "user_id", None)
        if isinstance(row, ub.ReadBook):
            name = {ub.ReadBook.STATUS_FINISHED: "finished",
                    ub.ReadBook.STATUS_IN_PROGRESS: "started"}.get(row.read_status)
            changed = sa.inspect(row).attrs.read_status.history
        elif isinstance(row, ub.BookShelf) and row in session.new and row.ub_shelf:
            name, user_id = "shelf_added", row.ub_shelf.user_id
            extra = {"shelf": row.ub_shelf.name}
            changed = None
        if name and user_id in _watched and (changed is None or (
                changed.has_changes() and list(changed.deleted or ()) != list(changed.added))):
            note(session, name, user_id, row.book_id, **extra)


def note(session, name, user_id, book_id, **extra):
    """For what is saved without its row passing through the session."""
    if user_id in _watched:
        session.info.setdefault("event_hooks", []).append(
            Event(name, datetime.now(timezone.utc), user_id, book_id, extra))


def dispatch(session):
    found = session.info.pop("event_hooks", None)
    if found:
        with _wake:
            _events.extend(found)
            _wake.notify()


def discard(session):
    session.info.pop("event_hooks", None)


# Who wants to know ------------------------------------------------------

def _hooks(session, hook_id=None):
    from .. import ub
    query = session.query(ub.EventHook, ub.User).join(ub.User, ub.User.id == ub.EventHook.user_id)
    query = query.filter(ub.EventHook.id == hook_id) if hook_id else query.filter(ub.EventHook.enabled.is_(True))
    return [as_hook(row, user) for row, user in query if allowed(user)]


def as_hook(row, user):
    events = [name for name in (row.events or "").split() if name in PERSONAL or user.role_admin()]
    return Hook(row.id, user.id, user.name, user.locale, row.kind, row.url, row.token,
                frozenset(events), row.link_base or "")


def start():
    from . import notification_file
    notification_file.load()
    refresh()


def refresh():
    """Read the addresses again: at startup, and after one is changed."""
    global _watched, _polling, _thread
    from . import notification_file
    from .. import ub
    with ub.owned_session() as session:
        hooks = _hooks(session)
    with _wake:
        _watched = frozenset(hook.user_id for hook in hooks if hook.events & set(SAVED))
        _polling = any(hook.events - set(SAVED) for hook in hooks)
        if (hooks or notification_file.waiting) and (_thread is None or not _thread.is_alive()):
            _thread = threading.Thread(target=_run, name="event-hooks", daemon=True)
            _thread.start()
        _wake.notify()


def _run():
    trouble = None
    while True:
        try:
            pause = step(time.monotonic())
            trouble = None
        except Exception as ex:
            if str(ex) != trouble:  # a library that stays away is one line in the log
                log.warning("Notifications: %s", ex, exc_info=True)
            trouble = str(ex)
            pause = POLL_SECONDS
        with _wake:
            if not _events or pause:
                _wake.wait(pause)


def step(now):
    """Do what is due; how long to wait after it, or None when nothing is planned."""
    global _next_poll
    from .. import ub
    if _events:
        age = (datetime.now(timezone.utc) - _events[0].time).total_seconds()
        if age < SETTLE_SECONDS:
            return SETTLE_SECONDS - age
        with _wake:
            events = list(_events)
            _events.clear()
        with ub.owned_session() as session:
            hooks = _hooks(session)
        for hook in hooks:
            _queue(hook, [event for event in events
                          if event.user_id == hook.user_id and event.name in hook.events])
    from . import notification_file
    if (_polling or notification_file.waiting) and now >= _next_poll:
        _next_poll = now + POLL_SECONDS
        if notification_file.waiting and notification_file.retry():
            refresh()
        with ub.owned_session() as session:
            _look(session, now)
    ready = [hook_id for hook_id in _outbox if _due.get(hook_id, (0, 0))[0] <= now]
    for hook_id in ready:
        _deliver(hook_id, now)
    if any(hook_id in _outbox and _due.get(hook_id, (0, 0))[0] <= now for hook_id in ready):
        return 0
    waits = [when - now for hook_id, (when, _n) in _due.items() if hook_id in _outbox]
    if _polling or notification_file.waiting:
        waits.append(_next_poll - now)
    return max(0.1, min(waits)) if waits else None


# What the server did ----------------------------------------------------

def starting_point():
    """How far each source has got. A new address hears what comes after this."""
    from ..cwa_db_loader import load_cwa_db
    results = load_cwa_db().CWA_DB().get_ingest_results(limit=1)
    with _library() as library:
        book = library.session.execute(sa.text("SELECT max(id) FROM books")).scalar()
    # A request is stamped a moment before its row can be read.
    settled = time.time() - 5
    return {"book_added": book or 0, "import_failed": results[0]["id"] if results else 0,
            "request_arrived": settled, "request_waiting": settled}



def _still_growing(source, newest, now):
    """Books arriving one after the other are one message, once they stop."""
    before, since = _newest.get(source, (None, None))
    if before == newest:
        _newest[source] = (newest, None)
        return False
    since = since or now
    held_too_long = now - since > LONGEST_HOLD
    _newest[source] = (newest, None if held_too_long else since)
    return not held_too_long


def _look(session, now):
    from .. import ub
    from . import library_events
    hooks = [hook for hook in _hooks(session) if hook.events - set(SAVED)]
    if not hooks:
        return
    newest = starting_point()
    growing = {source: _still_growing(source, newest[source], now)
               for source in ("book_added", "import_failed")}
    for hook in hooks:
        row = session.get(ub.EventHook, hook.id)
        try:
            seen = json.loads(row.seen or "{}")
        except ValueError:
            seen = {}
        found = []
        for name in sorted(hook.events - set(SAVED)):
            after = seen.get(name)
            if growing.get(name):
                continue
            if after is not None and after <= newest[name]:
                found += library_events.since(session, name, after, newest[name], hook.user_id)
            seen[name] = newest[name]
        row.seen = json.dumps(seen)
        session.commit()
        _queue(hook, found)


# Sending ----------------------------------------------------------------

def _queue(hook, events):
    """One entry for each book, or for a phone one for everything alike."""
    waiting = _outbox.setdefault(hook.id, deque())
    if hook.kind == "json" and not _is_discord(hook.url):
        waiting.extend([event] for event in events)
    else:
        alike = {}
        for event in events:
            alike.setdefault((event.name, event.extra.get("shelf")), []).append(event)
        waiting.extend(alike.values())
    if not waiting:
        del _outbox[hook.id]


def _deliver(hook_id, now):
    from .. import ub
    with ub.owned_session() as session:
        hook = next(iter(_hooks(session, hook_id)), None)
        row = session.get(ub.EventHook, hook_id)
        if hook is None or not row.enabled:
            _outbox.pop(hook_id, None)
            _due.pop(hook_id, None)
            return
        error_before = row.last_error
    # No session is open while the address answers: on a network share, where
    # app.db has no WAL, a read left open keeps everyone from saving.
    waiting = _outbox[hook_id]
    error, again = send(hook, compose(hook, waiting[0]))
    failures = _due.pop(hook_id, (0, 0))[1]
    if error and again and failures < len(RETRY_AFTER):
        _due[hook_id] = (now + RETRY_AFTER[failures], failures + 1)
    elif error and again:
        log.warning("Notifications: %s for %s given up, %d not sent (%s)",
                    urlsplit(hook.url).hostname, hook.user, len(waiting), error)
        waiting.clear()
    else:
        waiting.popleft()
    if not waiting:
        del _outbox[hook_id]
    if error != error_before or not waiting:
        with ub.owned_session() as session:
            row = session.get(ub.EventHook, hook_id)
            if row is not None:
                note_result(session, row, error)


def note_result(session, row, error):
    row.last_error = error
    row.last_at = datetime.now(timezone.utc)
    session.commit()


def _is_discord(url):
    return (urlsplit(url).hostname or "") in ("discord.com", "discordapp.com") and "/api/webhooks/" in url


def send(hook, body):
    """Call the address. What went wrong, or None, and whether trying again can help."""
    url, sent = hook.url, body
    if hook.kind == "ntfy":
        # As JSON to the server's root, so a title can hold any letter.
        parts = urlsplit(url)
        url = "%s://%s/" % (parts.scheme, parts.netloc)
        sent = {"topic": parts.path.strip("/"), "title": body["title"], "message": body["message"]}
        if body["url"]:
            sent["click"] = body["url"]
    elif _is_discord(url):
        sent = {"content": "\n".join(filter(None, ("**%s**" % body["title"], body["message"], body["url"])))[:2000],
                "allowed_mentions": {"parse": []}}
    headers = {"User-Agent": "Calibre-Web-NextGen"}
    if hook.token:
        headers["Authorization"] = "Bearer " + hook.token
    try:
        # Redirects aren't followed: a POST would arrive as an empty GET.
        with requests.post(url, json=sent, headers=headers, timeout=(5, 10),
                           allow_redirects=False, stream=True) as answer:
            status = answer.status_code
    except requests.exceptions.SSLError:
        return "certificate", True
    except requests.exceptions.Timeout:
        return "timeout", True
    except (requests.exceptions.RequestException, ValueError) as ex:
        log.debug("Notifications: %s", ex)
        return "unreachable", True
    if status < 300:
        return None, False
    if status < 400:
        return "redirect", False
    return "http_%d" % status, status in (408, 429) or status >= 500


@contextmanager
def _library():
    from .. import db
    library = db.CalibreDB(expire_on_commit=False, init=True)
    try:
        yield library
    finally:
        library.session.close()


def _books(ids, link_base):
    from .. import db
    ids = [book_id for book_id in ids if book_id]
    if not ids:
        return {}
    with _library() as library:
        rows = library.session.query(db.Books).filter(db.Books.id.in_(ids)).all()
        return {book.id: {
            "id": book.id,
            "title": book.title,
            "authors": [author.name.replace("|", ",") for author in book.authors],
            "series": book.series[0].name if book.series else None,
            "series_index": float(book.series_index) if book.series else None,
            "identifiers": {entry.type: entry.val for entry in book.identifiers},
            "url": link_base + "/app/book/%d" % book.id if link_base else None,
        } for book in rows}


# What the event's own words are called in the JSON.
_FIELD = {("import_failed", "subject"): "file", ("request_waiting", "subject"): "request",
          ("request_arrived", "subject"): "request"}


def compose(hook, events):
    """The message for one entry of the outbox."""
    books = _books([event.book_id for event in events[:SHOWN]], hook.link_base)
    name, extra = events[0].name, events[0].extra
    title, message = words(hook.locale, name, events, books)
    book = books.get(events[0].book_id) if len(events) == 1 else None
    page = {"import_failed": "/app/tasks", "request_waiting": "/app/admin/acquisition"}.get(name, "/app")
    return {
        "event": name,
        "time": events[0].time.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "user": hook.user,
        "book": book,
        **{_FIELD.get((name, key), key): value for key, value in extra.items()},
        "title": title,
        "message": message,
        "url": (book or {}).get("url") or (hook.link_base + page if hook.link_base else None),
    }


def test_message(hook):
    _ = _translator(hook.locale).gettext
    return {"event": "test", "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "user": hook.user, "book": None, "title": _("Test from your library"),
            "message": _("This address works. You'll hear from your library here."),
            "url": hook.link_base + "/app" if hook.link_base else None}


def _translator(locale):
    return Translations.load(constants.TRANSLATIONS_DIR, [locale or "en"])


def words(locale, name, events, books):
    translator = _translator(locale)
    _, ngettext = translator.gettext, translator.ngettext
    n, extra = len(events), events[0].extra
    if name == "finished":
        title = ngettext("Book finished", "%(num)d books finished", n)
    elif name == "started":
        title = ngettext("Book started", "%(num)d books started", n)
    elif name == "rated" and n == 1:
        title = _("Rated %(stars)s of 5")
    elif name == "rated":
        title = ngettext("Book rated", "%(num)d books rated", n)
    elif name == "shelf_added":
        title = ngettext("Added to %(shelf)s", "%(num)d books added to %(shelf)s", n)
    elif name == "request_arrived":
        title = ngettext("Your book has arrived", "%(num)d of your books have arrived", n)
    elif name == "book_added":
        title = ngettext("New book in the library", "%(num)d new books in the library", n)
    elif name == "import_failed":
        title = ngettext("A file wasn't imported", "%(num)d files weren't imported", n)
    else:
        title = ngettext("A request waits for approval", "%(num)d requests wait for approval", n)
    title = title % {"num": n, "shelf": extra.get("shelf"), "stars": "%g" % extra.get("rating", 0)}
    lines = []
    for event in events[:SHOWN]:
        book = books.get(event.book_id)
        if book:
            lines.append(" · ".join(filter(None, (book["title"], ", ".join(book["authors"])))))
        elif event.extra.get("subject"):
            lines.append(" · ".join(filter(None, (event.extra["subject"], event.extra.get("requested_by")))))
    if n > SHOWN:
        lines.append(_("and %(num)d more") % {"num": n - SHOWN})
    return title, "\n".join(lines) or title
