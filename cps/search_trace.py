# SPDX-License-Identifier: GPL-3.0-or-later
"""Ties log lines to the metadata search that caused them (#3026).

Sources are searched in parallel threads, so their lines interleave in the log
with each other and with everything else. While a search runs, each record
created in one of its threads carries the search's ID, and the search keeps the
record so the page can show an admin what happened.

A thread does not inherit the search from the thread that started it: wrap
anything handed to a pool in ``carry``.
"""

import contextvars
import functools
import logging
import re
import uuid
from collections import deque

_current = contextvars.ContextVar("metadata_search_trace", default=None)

# Enough for every source to say a good deal; a source stuck in a retry loop
# must not grow the response without limit.
MAX_RECORDS = 400

# Request errors quote the URL they failed on, and several sources take the API
# key as a URL parameter. People paste these lines into bug reports.
_SECRETS = re.compile(
    r"((?:\b|_)(?:api_?key|key|access_token|token)=|\bBearer\s+)[^&\s'\"]+", re.IGNORECASE)


def _hide_secrets(text):
    return _SECRETS.sub(r"\1<redacted>", text)


class SearchTrace:
    def __init__(self):
        self.id = uuid.uuid4().hex[:8]
        self.records = deque(maxlen=MAX_RECORDS)

    def lines(self):
        line = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S")
        return [_hide_secrets(line.format(record)) for record in list(self.records)]


def current():
    """The search this thread is working for, or None."""
    return _current.get()


def carry(fn):
    """``fn``, still belonging to the current search when a pool thread runs it."""
    trace = _current.get()
    if trace is None:
        return fn

    @functools.wraps(fn, updated=())
    def run(*args, **kwargs):
        token = _current.set(trace)
        try:
            return fn(*args, **kwargs)
        finally:
            _current.reset(token)
    return run


def traced(fn):
    """Give every call of ``fn`` a search of its own."""
    @functools.wraps(fn)
    def run(*args, **kwargs):
        token = _current.set(SearchTrace())
        try:
            return fn(*args, **kwargs)
        finally:
            _current.reset(token)
    return run


class Formatter(logging.Formatter):
    """The app's log line, with the search's ID in front of the message."""

    def format(self, record):
        line = super().format(record)
        return _hide_secrets(line) if getattr(record, "search_id", "") else line

    def formatMessage(self, record):
        search_id = getattr(record, "search_id", "")
        if not search_id:
            return super().formatMessage(record)
        message = record.message
        record.message = "[search %s] %s" % (search_id, message)
        try:
            return super().formatMessage(record)
        finally:
            record.message = message


def _record(*args, **kwargs):
    record = logging.LogRecord(*args, **kwargs)
    trace = _current.get()
    if trace is not None:
        record.search_id = trace.id
        trace.records.append(record)
    return record


def install():
    """Mark records where they are made: once each, in the thread that made
    them, however many handlers write them out."""
    logging.setLogRecordFactory(_record)
