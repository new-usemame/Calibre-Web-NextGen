# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import stat
import sys
import inspect
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from logging import Formatter, StreamHandler
from logging.handlers import RotatingFileHandler

from . import search_trace
from .constants import CONFIG_DIR as _CONFIG_DIR, log_dir as _log_dir


ACCESS_FORMATTER_GEVENT  = Formatter("%(message)s")
ACCESS_FORMATTER_TORNADO = Formatter("[%(asctime)s] %(message)s")

FORMATTER           = search_trace.Formatter("[%(asctime)s] %(levelname)5s {%(name)s:%(lineno)d} %(message)s")
DEFAULT_LOG_LEVEL   = logging.INFO
_LOG_DIR            = _log_dir()
DEFAULT_LOG_FILE    = os.path.join(_LOG_DIR, "calibre-web.log")
DEFAULT_ACCESS_LOG  = os.path.join(_LOG_DIR, "access.log")
LOG_TO_STDERR       = '/dev/stderr'
LOG_TO_STDOUT       = '/dev/stdout'
_SETUP_LOCK = threading.RLock()

logging.addLevelName(logging.WARNING, "WARN")
logging.addLevelName(logging.CRITICAL, "CRIT")


class _SchedulerRunLevel(logging.Filter):
    """Relabel APScheduler's routine per-run INFO records as DEBUG (#3043).

    The executor logs "Running job" / "executed successfully" with logger.info(),
    and logger.setup() only lets them through at DEBUG. Without this they print
    as INFO even though they exist only at DEBUG, so level-based filtering and
    counting get them wrong. WARNING and above (missed or failed runs) are kept.
    """

    def filter(self, record):
        if record.levelno == logging.INFO:
            record.levelno = logging.DEBUG
            record.levelname = logging.getLevelName(logging.DEBUG)
        return True


class _Logger(logging.Logger):

    # `stacklevel` is keyword-only on purpose: it used to sit in front of
    # `*args`, so `error_or_exception("failed: %s", err)` bound `err` to
    # `stacklevel` and logging blew up on `while stacklevel > 0`, taking the
    # surrounding error handler down with it (fork issue #1556).
    def error_or_exception(self, message, *args, stacklevel=2, **kwargs):
        is_debug = self.getEffectiveLevel() <= logging.DEBUG
        if sys.version_info > (3, 7):
            if is_debug:
                self.exception(message, *args, stacklevel=stacklevel, **kwargs)
            else:
                self.error(message, *args, stacklevel=stacklevel, **kwargs)
        else:
            if is_debug:
                self.exception(message, stack_info=True, *args, **kwargs)
            else:
                self.error(message, *args, **kwargs)

    def debug_no_auth(self, message, *args, **kwargs):
        message = message.strip("\r\n")
        if message.startswith("send: AUTH"):
            self.debug(message[:16], *args, **kwargs)
        else:
            self.debug(message, *args, **kwargs)


def get(name=None):
    return logging.getLogger(name)


def create():
    parent_frame = inspect.stack(0)[1]
    if hasattr(parent_frame, 'frame'):
        parent_frame = parent_frame.frame
    else:
        parent_frame = parent_frame[0]
    parent_module = inspect.getmodule(parent_frame)
    return get(parent_module.__name__)


def is_debug_enabled():
    return logging.root.level <= logging.DEBUG


def is_info_enabled(logger):
    return logging.getLogger(logger).level <= logging.INFO


def get_level_name(level):
    return logging.getLevelName(level)


def is_valid_logfile(file_path):
    if file_path == LOG_TO_STDERR or file_path == LOG_TO_STDOUT:
        return True
    if not file_path:
        return True
    if os.path.isdir(file_path):
        return False
    log_dir = os.path.dirname(file_path)
    return (not log_dir) or os.path.isdir(log_dir)


def _absolute_log_file(log_file, default_log_file):
    if log_file:
        if not os.path.dirname(log_file):
            log_file = os.path.join(_LOG_DIR, log_file)
        log_file = os.path.abspath(log_file)
        # Settings store the default as a full path, so an untouched setting
        # still names the config dir after CWA_LOG_DIR moves the logs (#3121).
        if log_file != os.path.abspath(
                os.path.join(_CONFIG_DIR, os.path.basename(default_log_file))):
            return log_file
    return default_log_file


def get_logfile(log_file):
    return _absolute_log_file(log_file, DEFAULT_LOG_FILE)


def get_accesslogfile(log_file):
    return _absolute_log_file(log_file, DEFAULT_ACCESS_LOG)


# Default rotation: 5 MiB × 5 backups = up to 30 MiB of retained logs.
# The previous values (100 KB × 2) rotated within seconds on a busy
# instance and made the admin → View Logs page useless for diagnosing
# fork issue #312-class bugs (silent KOReader sync rejections).
ROTATION_MAX_BYTES = 5 * 1024 * 1024
ROTATION_BACKUP_COUNT = 5
ACCESS_ROTATION_MAX_BYTES = 2 * 1024 * 1024
ACCESS_ROTATION_BACKUP_COUNT = 3


class _ResilientRotatingFileHandler(RotatingFileHandler):
    def emit(self, record):
        """A failed rename must not discard a record we can still append."""
        try:
            if self.shouldRollover(record):
                try:
                    self.doRollover()
                except OSError:
                    # Preserve the usual stderr diagnostic, then try the
                    # active file without attempting another rollover.
                    self.handleError(record)
                    self._emit_to_active_file(record)
                    return
            self._emit_to_active_file(record)
        except OSError:
            self.handleError(record)
            # A partially completed rollover may leave no active path that
            # this service can create, including on subsequent records.
            # Proven shared stdout still holds an open descriptor to its log.
            try:
                stdout = getattr(self, '_shared_stdout_stream', None)
                identity = getattr(self, '_shared_stdout_identity', None)
                if identity is not None and _regular_file_identity(stdout) == identity:
                    stdout.write(self.format(record) + self.terminator)
                    stdout.flush()
            except Exception:
                self.handleError(record)
        except Exception:
            self.handleError(record)

    def _emit_to_active_file(self, record):
        # Open here rather than inside FileHandler.emit: since CPython
        # 3.13.16 that method reports an open failure itself and drops the
        # record, so the shared-stdout fallback above would never run.
        if self.stream is None:
            self.stream = self._open()
        logging.FileHandler.emit(self, record)


def _make_file_handler(log_file, max_bytes=ROTATION_MAX_BYTES,
                       backup_count=ROTATION_BACKUP_COUNT,
                       default_path=DEFAULT_LOG_FILE):
    """Build a RotatingFileHandler at the requested path, falling back
    to the default location on IO/permission error (matches legacy
    fallback contract)."""
    try:
        h = _ResilientRotatingFileHandler(log_file, maxBytes=max_bytes,
                                backupCount=backup_count, encoding='utf-8')
        return h, log_file
    except (IOError, PermissionError):
        if log_file == default_path:
            raise
        h = _ResilientRotatingFileHandler(default_path, maxBytes=max_bytes,
                                backupCount=backup_count, encoding='utf-8')
        return h, ""


def _make_stream_handler(stream, token):
    h = StreamHandler(stream)
    h.baseFilename = token
    return h


def _regular_file_identity(stream):
    """Identify an open regular file without guessing from its path."""
    try:
        opened = os.fstat(stream.fileno())
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    if stat.S_ISREG(opened.st_mode):
        return opened.st_dev, opened.st_ino
    return None


def _shares_rotating_sink(stdout, file_handler, previous_handlers):
    """Retain a proven shared sink through rollover and settings reloads."""
    stdout_identity = _regular_file_identity(stdout)
    file_identity = _regular_file_identity(file_handler.stream)
    if stdout_identity is None or file_identity is None:
        return False
    shared = stdout_identity == file_identity
    if not shared:
        # Rollover leaves inherited stdout on an old inode. Carry that
        # relationship only while stdout and the rotating target remain
        # the same open sinks; changing either must restore dual output.
        shared = any(
            isinstance(previous, RotatingFileHandler)
            and getattr(previous, '_shared_stdout_stream', None) is stdout
            and getattr(previous, '_shared_stdout_identity', None) == stdout_identity
            and _regular_file_identity(previous.stream) == file_identity
            for previous in previous_handlers
        )
    if shared:
        file_handler._shared_stdout_stream = stdout
        file_handler._shared_stdout_identity = stdout_identity
    return shared


# Reproduce mode (#3429): DEBUG for a fixed time, held here in memory only. The
# saved log level is never written, so a restart always ends it. It lives inside
# setup() because every config.load() calls setup() with the saved level.
REPRODUCE_MINUTES = 15
_requested = (LOG_TO_STDERR, None)  # what setup() was last asked for
_reproduce_deadline = None          # time.monotonic(), None when off
_reproduce_timer = None
_reproduce_record = {"ends_at_utc": None, "last_started_utc": None,
                     "last_ended_utc": None, "ended_by": None}


def setup(log_file, log_level=None):
    """Configure output, at DEBUG while reproduce mode is on."""
    global _requested
    with _SETUP_LOCK:
        _requested = (log_file, log_level)
        if _reproduce_deadline is not None and time.monotonic() >= _reproduce_deadline:
            _finish_reproduce("timer")
        return _apply()


def _apply():
    log_file, log_level = _requested
    if _reproduce_deadline is None:
        return _configure(log_file, log_level)
    result = _configure(log_file, logging.DEBUG)
    # As when DEBUG is the saved level: libraries stay at INFO.
    logging.root.setLevel(logging.INFO)
    return result


def _utc(moment):
    return moment.isoformat(timespec="seconds")


def start_reproduce():
    """Log at DEBUG for REPRODUCE_MINUTES. Starting again does not extend it.
    False when the level in use is already DEBUG."""
    global _reproduce_deadline, _reproduce_timer
    with _SETUP_LOCK:
        if _reproduce_deadline is not None:
            return True
        if (_requested[1] or DEFAULT_LOG_LEVEL) <= logging.DEBUG:
            return False
        seconds = REPRODUCE_MINUTES * 60
        _reproduce_deadline = time.monotonic() + seconds
        now = datetime.now(timezone.utc)
        _reproduce_record.update(
            ends_at_utc=_utc(now + timedelta(seconds=seconds)),
            last_started_utc=_utc(now), last_ended_utc=None, ended_by=None)
        _apply()
        get(__name__).warning("Reproduce mode started: logging at DEBUG for %s minutes",
                              REPRODUCE_MINUTES)
        _reproduce_timer = threading.Timer(seconds, _expire_reproduce, args=(_reproduce_deadline,))
        _reproduce_timer.daemon = True
        _reproduce_timer.start()
        return True


def stop_reproduce():
    with _SETUP_LOCK:
        if _reproduce_deadline is not None:
            _finish_reproduce("admin")
            _apply()


def _expire_reproduce(deadline):
    with _SETUP_LOCK:
        # A timer left over from an earlier window must not end a later one.
        if _reproduce_deadline == deadline:
            _finish_reproduce("timer")
            _apply()


def _finish_reproduce(ended_by):
    global _reproduce_deadline, _reproduce_timer
    # Logged while still at DEBUG, so a saved level of ERROR cannot hide it.
    get(__name__).warning("Reproduce mode ended (%s): back to the saved log level", ended_by)
    _reproduce_deadline = None
    if _reproduce_timer is not None:
        _reproduce_timer.cancel()
        _reproduce_timer = None
    _reproduce_record.update(ends_at_utc=None, ended_by=ended_by,
                             last_ended_utc=_utc(datetime.now(timezone.utc)))


def reproduce_status():
    with _SETUP_LOCK:
        if _reproduce_deadline is not None and time.monotonic() >= _reproduce_deadline:
            _expire_reproduce(_reproduce_deadline)
        active = _reproduce_deadline is not None
        return {
            "active": active,
            "available": not active and (_requested[1] or DEFAULT_LOG_LEVEL) > logging.DEBUG,
            "minutes": REPRODUCE_MINUTES,
            **_reproduce_record,
        }


def _configure(log_file, log_level=None):
    """Configure output without racing an existing rotating writer."""
    with _SETUP_LOCK:
        previous_files = [handler for handler in logging.root.handlers
                          if isinstance(handler, RotatingFileHandler)]
        for handler in previous_files:
            handler.acquire()
        try:
            return _setup(log_file, log_level)
        finally:
            for handler in reversed(previous_files):
                handler.release()


def _setup(log_file, log_level=None):
    """
    Configure the logging output.
    May be called multiple times.

    Attach stdout and a rotating file so Docker and admin View Logs both
    receive records. If redirected stdout already names that same file,
    keep only the rotating handler: two handlers duplicate every record,
    and the inherited stdout descriptor would follow the old inode when
    the file rotates. Explicit stream-only tokens retain their behavior.
    """
    log_level = log_level or DEFAULT_LOG_LEVEL
    logging.setLoggerClass(_Logger)
    logging.getLogger(__package__).setLevel(log_level)

    r = logging.root
    if log_level >= logging.INFO or os.environ.get('FLASK_DEBUG'):
        # avoid spamming the log with debug messages from libraries
        r.setLevel(log_level)

    # APScheduler logs "Running job" / "executed successfully" at INFO on every
    # run, and the acquisition queue runs every 5 seconds (#2673). Failed and
    # missed runs log at ERROR/WARNING. At DEBUG the per-run lines come back,
    # set on this logger itself because the root level is left alone below INFO.
    # They are relabelled DEBUG so the label matches when they appear (#3043).
    executor_logger = logging.getLogger('apscheduler.executors.default')
    executor_logger.setLevel(
        max(logging.WARNING, log_level) if log_level >= logging.INFO else log_level)
    if not any(isinstance(f, _SchedulerRunLevel) for f in executor_logger.filters):
        executor_logger.addFilter(_SchedulerRunLevel())

    # Decide whether to also attach a file handler. The legacy
    # stream-only tokens disable file logging; anything else resolves
    # to a real path (default: DEFAULT_LOG_FILE).
    if log_file == LOG_TO_STDERR:
        file_path = None
        stream_token = LOG_TO_STDERR
    elif log_file == LOG_TO_STDOUT:
        file_path = None
        stream_token = LOG_TO_STDOUT
    else:
        file_path = _absolute_log_file(log_file, DEFAULT_LOG_FILE)
        stream_token = LOG_TO_STDOUT

    new_handlers = []
    return_value = stream_token

    if stream_token == LOG_TO_STDERR:
        new_handlers.append(_make_stream_handler(sys.stderr, LOG_TO_STDERR))
    else:
        new_handlers.append(_make_stream_handler(sys.stdout, LOG_TO_STDOUT))

    if file_path is not None:
        try:
            fh, used_path = _make_file_handler(file_path)
            # Reuse the same rotating writer for an unchanged destination.
            # A thread may already have selected it before setup took its
            # lock; replacing/closing it could let that late emit rotate
            # underneath a newly opened handler after the lock is released.
            previous = next((handler for handler in r.handlers
                             if isinstance(handler, RotatingFileHandler)
                             and handler.baseFilename == fh.baseFilename
                             and _regular_file_identity(handler.stream) is not None
                             and _regular_file_identity(handler.stream)
                             == _regular_file_identity(fh.stream)), None)
            if previous is not None:
                fh.close()
                fh = previous
            if _shares_rotating_sink(sys.stdout, fh, r.handlers):
                new_handlers[0].close()
                new_handlers.clear()
            new_handlers.append(fh)
            return_value = used_path if used_path else ""
        except (IOError, PermissionError):
            # File handler unavailable (e.g. /config read-only). The
            # stdout handler alone still keeps the app observable.
            return_value = ""

    for h in new_handlers:
        h.setFormatter(FORMATTER)

    # A logger walking the old list finishes against that list, while new
    # records see the complete replacement. Retained file handlers stay open.
    previous_handlers = r.handlers
    r.handlers = new_handlers
    for h in previous_handlers:
        if h in new_handlers:
            continue
        try:
            h.close()
        except Exception:
            pass
    logging.captureWarnings(True)

    if return_value == DEFAULT_LOG_FILE:
        return ""
    return return_value


def create_access_log(log_file, log_name, formatter):
    """
    One-time configuration for the web server's access log.
    """
    log_file = _absolute_log_file(log_file, DEFAULT_ACCESS_LOG)
    logging.debug("access log: %s", log_file)

    access_log = logging.getLogger(log_name)
    access_log.propagate = False
    access_log.setLevel(logging.INFO)
    file_handler, used_path = _make_file_handler(
        log_file,
        max_bytes=ACCESS_ROTATION_MAX_BYTES,
        backup_count=ACCESS_ROTATION_BACKUP_COUNT,
        default_path=DEFAULT_ACCESS_LOG,
    )

    file_handler.setFormatter(formatter)
    access_log.addHandler(file_handler)
    return access_log, used_path if used_path else ""


# Enable logging of smtp lib debug output
class StderrLogger(object):
    def __init__(self, name=None):
        self.log = get(name or self.__class__.__name__)
        self.buffer = ''

    def write(self, message):
        try:
            if message == '\n':
                self.log.debug(self.buffer.replace('\n', '\\n'))
                self.buffer = ''
            else:
                self.buffer += message
        except Exception:
            self.log.debug("Logging Error")


search_trace.install()

# default configuration, before application settings are applied
setup(LOG_TO_STDERR, logging.DEBUG if os.environ.get('FLASK_DEBUG') else DEFAULT_LOG_LEVEL)
