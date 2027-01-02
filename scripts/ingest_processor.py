# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import atexit
import collections
import hashlib
import filecmp
import json
import os
import re
import subprocess
import sys
from calibre_library_target import (library_target, calibredb_command, operation,
                                    offline_library_operation, offline_library_access, offline_child_ownership,
                                    offline_writer_ownership, LibraryBusyError, check_maintenance)
import tempfile
import time
import shutil
import signal
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import app_paths
import ingest_archives
import ingest_results
from ingest_owned_folders import owning_folder
from library_copy import copy_file as _copy_file
import service_user

# Single-instance locking goes through the same primitive the app uses
# (cps/services/file_lock.py): flock on POSIX, msvcrt on Windows. The module
# is dependency-free, so it loads standalone here WITHOUT firing
# cps/__init__.py -- the eager-import ban that _load_optional_cps_modules()
# exists for (CWA #1349) still holds on the fast-exit path.
import importlib.util as _ilutil
_lock_spec = _ilutil.spec_from_file_location(
    "_cwng_ingest_file_lock",
    Path(__file__).resolve().parents[1] / "cps" / "services" / "file_lock.py")
file_lock = _ilutil.module_from_spec(_lock_spec)
_lock_spec.loader.exec_module(file_lock)

# cwa_db / kindle_epub_fixer / audiobook / requests are loaded lazily by
# initialize_runtime() (CWA #1349 by @navels) so the ingest-service can
# fast-exit when there's nothing to process. Globals declared just below
# so _load_runtime_dependencies() can rebind them.

# Fork-original (PR #122 + PR #199) imports — _calibre_plugins and
# metadata_db_write_lock — are loaded lazily by _load_optional_cps_modules()
# so they don't fire cps/__init__.py (and its ProxyFix logger setup) on
# the fast-exit path that @navels designed in CWA #1349. Default to a
# no-op fallback so callsites that reference these names work even if
# the lazy load hasn't happened yet (or fails in a test environment).
_calibre_plugins = None
_normalize_kepub_package = None
_CPS_ROOT = str(app_paths.app_root())

# Anchor for the shared conversion budget (#1094). Bound at import so it
# tracks the same span the service's `timeout` wrapper is measuring, rather
# than restarting per conversion stage. Monotonic, so a clock change during a
# long conversion can't hand back a budget that never expires.
_PROCESS_START_MONOTONIC = time.monotonic()
from contextlib import contextmanager as _contextmanager


@_contextmanager
def _standalone_metadata_db_write_lock(*args, **kwargs):
    # The shared primitive is dependency-free: a failed optional Flask import
    # must not disable coordination with the app or a managed Calibre server.
    with operation(timeout=kwargs.get("timeout", 120)) as fd:
        yield fd


metadata_db_write_lock = _standalone_metadata_db_write_lock


def _load_fork_cps_imports() -> None:
    """Lazy import of fork-PR-introduced cps.services helpers.

    Called from _load_optional_cps_modules() (CWA #1349 path) so the
    cps package isn't loaded at module-import time — preserving
    @navels' fast-exit design. Safe to call multiple times; both
    rebinds are idempotent.
    """
    global _calibre_plugins, metadata_db_write_lock, _normalize_kepub_package

    if _CPS_ROOT not in sys.path:
        sys.path.insert(0, _CPS_ROOT)

    try:
        from cps.services import calibre_user_plugins as _module_plugins
        _calibre_plugins = _module_plugins
    except ImportError:
        _calibre_plugins = None

    try:
        from cps.services.calibre_db_lock import metadata_db_write_lock as _module_lock
        metadata_db_write_lock = _module_lock
    except ImportError:
        metadata_db_write_lock = _standalone_metadata_db_write_lock

    try:
        from cps.services.kepub_package_normalizer import (
            normalize_kepub_package as _module_normalize,
        )
        _normalize_kepub_package = _module_normalize
    except ImportError:
        _normalize_kepub_package = None


# Retry calibredb add on transient "database is locked" / BusyError.
# fork issue #192: the reporter hit four lock failures in a row from
# the same ingest wave because the shell's safety_timeout treated each
# CalledProcessError as terminal. With backoff, transient locks (from
# the metadata-change-detector or cwa-auto-zipper running concurrently)
# recover instead of stranding the book in /processed_books/failed.
_LOCK_PATTERNS = ("database is locked", "busyerror")


def _is_lock_error_stderr(stderr_text):
    if not stderr_text:
        return False
    low = stderr_text.lower()
    return any(p in low for p in _LOCK_PATTERNS)


def _run_calibredb_add_with_retry(cmd, env, max_attempts=4, base_backoff=2.0, **process_options):
    """Run calibredb add with retry+backoff on transient lock errors.

    Returns the successful CompletedProcess. Raises the last
    CalledProcessError if all attempts hit a lock or the first error
    is not a lock-class error (caller handles those normally).
    """
    last_exc = None
    for attempt in range(1, max_attempts + 1):
        try:
            return subprocess.run(
                cmd, env=env, check=True, capture_output=True, text=True,
                **process_options,
            )
        except subprocess.CalledProcessError as e:
            stderr = e.stderr or ""
            if not _is_lock_error_stderr(stderr):
                # Non-lock failure — propagate immediately so the
                # caller can move the book to /failed without
                # burning retries.
                raise
            last_exc = e
            if attempt >= max_attempts:
                print(
                    f"[ingest-processor] calibredb add failed with lock "
                    f"error after {attempt} attempts; giving up.",
                    flush=True,
                )
                raise
            wait = base_backoff * (2 ** (attempt - 1))
            print(
                f"[ingest-processor] calibredb add hit transient lock "
                f"(attempt {attempt}/{max_attempts}); retrying in "
                f"{wait:.1f}s",
                flush=True,
            )
            time.sleep(wait)
    # Unreachable: loop either returns or raises.
    raise last_exc  # pragma: no cover

# Optional: enable GDrive sync and auto-send by importing cps modules when available
_GDRIVE_AVAILABLE = False
_CPS_AVAILABLE = False
_gdriveutils = None
_cps_config = None
fetch_and_apply_metadata = None
TaskAutoSend = None
WorkerThread = None
_ub = None
_uploader = None
comic = None
CWA_DB = None
EPUBFixer = None
audiobook = None
requests = None
backup_destinations = {}
process_lock = None
_runtime_initialized = False
_runtime_init_attempted = False


class PreserveIngestSourceError(RuntimeError):
    """Terminal ingest failure for which the watched source must remain."""


class RetryIngestSourceError(RuntimeError):
    """Transient ingest failure for which the watched source must remain."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

DUPLICATE_FULL_SCAN_WAIT_INTERVAL_SECONDS = 2
DUPLICATE_FULL_SCAN_WAIT_TIMEOUT_SECONDS = int(os.environ.get("CWA_DUPLICATE_FULL_SCAN_WAIT_TIMEOUT_SECONDS", "7200"))

class ProcessLock:
    """Process lock using flock for ownership and the PID for diagnostics."""

    def __init__(self, lock_name="ingest_processor"):
        self.lock_name = lock_name
        self.lock_path = os.path.join(tempfile.gettempdir(), f"{lock_name}.lock")
        self.lock_file = None
        self.acquired = False

    def acquire(self, timeout=5):
        """Acquire the lock with timeout. Returns True if successful, False if another process has it."""
        try:
            # Keep one stable inode: truncating or unlinking a contended lock file
            # would let another opener acquire a different inode.
            lock_existed = os.path.exists(self.lock_path)
            lock_writable = True
            try:
                lock_fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o666)
            except PermissionError:
                lock_fd = os.open(self.lock_path, os.O_RDONLY)
                lock_writable = False
            else:
                if not lock_existed:
                    # Mode bits are best-effort on Windows (no os.fchmod
                    # there); the lock itself does not depend on them.
                    try:
                        os.fchmod(lock_fd, 0o666)
                    except (OSError, AttributeError):
                        pass
            self.lock_file = os.fdopen(lock_fd, 'r+' if lock_writable else 'r')

            # Try to acquire an exclusive lock with timeout
            start_time = time.time()
            while time.time() - start_time < timeout:
                if file_lock.acquire(self.lock_file.fileno(), blocking=False):
                    # Successfully acquired lock. Replace the diagnostic PID
                    # only when this user can write the persistent inode.
                    if lock_writable:
                        self.lock_file.seek(0)
                        self.lock_file.truncate()
                        self.lock_file.write(str(os.getpid()))
                        self.lock_file.flush()

                    self.acquired = True
                    print(f"[ingest-processor] Lock acquired successfully (PID: {os.getpid()})")
                    return True

                # Contended. The lock is authoritative; the PID text is only
                # diagnostic, so invalid text cannot make a contended lock stale.
                time.sleep(0.1)  # Brief wait before retry

            # Timeout reached
            holding_pid = self._get_holding_pid()
            print(f"[ingest-processor] CANCELLING... ingest-processor initiated but is already running (PID: {holding_pid})")
            self.release()
            return False

        except Exception as e:
            print(f"[ingest-processor] Error acquiring lock: {e}")
            self.release()
            return False

    def _get_holding_pid(self):
        """Get the PID of the process holding the lock"""
        try:
            if self.lock_file:
                self.lock_file.seek(0)
                pid_str = self.lock_file.read().strip()
                return int(pid_str) if pid_str.isdigit() else "unknown"
        except (OSError, ValueError):
            pass
        return "unknown"

    def release(self):
        """Release the lock"""
        if self.acquired and self.lock_file:
            try:
                file_lock.release(self.lock_file.fileno())
                self.lock_file.close()
                self.lock_file = None

                self.acquired = False
                print(f"[ingest-processor] Lock released (PID: {os.getpid()})")
            except Exception as e:
                print(f"[ingest-processor] Error releasing lock: {e}")
        elif self.lock_file:
            # Clean up even if we didn't successfully acquire
            try:
                self.lock_file.close()
                self.lock_file = None
            except OSError:
                pass

def cleanup_lock():
    """Cleanup function for atexit"""
    if process_lock:
        process_lock.release()


def get_app_db_path() -> str:
    """Resolve app.db path consistently with the main app config.

    Thin wrapper over ``app_paths.app_db_path()`` — this module used to carry
    its own copy of the resolver (#1462). Kept as a function because eight
    call sites in this file use it.
    """
    return str(app_paths.app_db_path())


def _load_cps_configuration_from_app_db() -> None:
    """Populate the CPS config singleton through the application's load path."""
    if not _cps_config:
        return
    app_db_path = get_app_db_path()
    try:
        from cps import cli_param, config_sql, ub

        ub.init_db(app_db_path)
        encrypt_key, error = config_sql.get_encryption_key(
            os.path.dirname(app_db_path)
        )
        config_sql.load_configuration(ub.session, encrypt_key)
        _cps_config.init_config(ub.session, encrypt_key, cli_param)
        if error:
            print(f"[ingest-processor] WARN: {error}", flush=True)
    except Exception as e:
        print(
            f"[ingest-processor] WARN: Could not load CPS configuration "
            f"from app.db ({app_db_path}): {e}",
            flush=True,
        )

def _ensure_project_root_on_path() -> None:
    cps_path = os.path.dirname(os.path.dirname(__file__))
    if cps_path not in sys.path:
        sys.path.append(cps_path)


def _load_runtime_dependencies() -> None:
    global CWA_DB, EPUBFixer, audiobook, requests
    if CWA_DB and EPUBFixer and audiobook and requests:
        return

    from cwa_db import CWA_DB as _CWA_DB
    from kindle_epub_fixer import EPUBFixer as _EPUBFixer
    import audiobook as _audiobook
    import requests as _requests

    CWA_DB = _CWA_DB
    EPUBFixer = _EPUBFixer
    audiobook = _audiobook
    requests = _requests


def _load_optional_cps_modules() -> None:
    global _GDRIVE_AVAILABLE, _CPS_AVAILABLE
    global _gdriveutils, _cps_config, fetch_and_apply_metadata, TaskAutoSend, WorkerThread, _ub, _uploader, comic

    if _GDRIVE_AVAILABLE and _CPS_AVAILABLE:
        return

    try:
        _ensure_project_root_on_path()
        # Fork-PR helpers (PR #122 calibre_user_plugins, PR #199 metadata
        # write-lock) live in cps.services — load them now that we're
        # past @navels' fast-exit gate.
        _load_fork_cps_imports()

        # Import GDrive functionality
        try:
            from cps import gdriveutils as loaded_gdriveutils, config as loaded_cps_config
            _gdriveutils = loaded_gdriveutils
            _cps_config = loaded_cps_config
            _GDRIVE_AVAILABLE = True
            print("[ingest-processor] GDrive functionality available", flush=True)
            _load_cps_configuration_from_app_db()
        except (ImportError, TypeError, AttributeError) as e:
            print(f"[ingest-processor] GDrive functionality not available: {e}", flush=True)
            _gdriveutils = None
            _cps_config = None
            _GDRIVE_AVAILABLE = False

        # Import auto-send and metadata functionality
        try:
            from cps.metadata_helper import fetch_and_apply_metadata as loaded_fetch_and_apply_metadata
            from cps.tasks.auto_send import TaskAutoSend as LoadedTaskAutoSend
            from cps.services.worker import WorkerThread as LoadedWorkerThread
            from cps import ub as loaded_ub
            from cps import uploader as loaded_uploader
            from cps import comic as loaded_comic
            from cps.calibre_init import init_calibre_db_from_app_db
            init_calibre_db_from_app_db(get_app_db_path())
            fetch_and_apply_metadata = loaded_fetch_and_apply_metadata
            TaskAutoSend = LoadedTaskAutoSend
            WorkerThread = LoadedWorkerThread
            _ub = loaded_ub
            _uploader = loaded_uploader
            comic = loaded_comic
            _CPS_AVAILABLE = True
            print("[ingest-processor] Auto-send and metadata functionality available", flush=True)
        except ImportError as e:
            print(f"[ingest-processor] Auto-send/metadata functionality not available: {e}", flush=True)
            fetch_and_apply_metadata = None
            TaskAutoSend = None
            WorkerThread = None
            _ub = None
            _uploader = None
            comic = None
            _CPS_AVAILABLE = False

    except Exception as e:
        print(f"[ingest-processor] WARN: Unexpected error during CPS path setup: {e}", flush=True)
        _GDRIVE_AVAILABLE = False
        _CPS_AVAILABLE = False


def preload() -> None:
    """Load the app's code for ingest_warm.py: only imports, no database and no settings."""
    _ensure_project_root_on_path()
    _load_runtime_dependencies()
    try:
        _load_fork_cps_imports()
        from cps import (calibre_init, comic, config_sql, gdriveutils,  # noqa: F401
                         metadata_helper, ub, uploader)
        from cps.services import worker  # noqa: F401
        from cps.tasks import auto_send  # noqa: F401
        from sqlalchemy.orm import configure_mappers
        configure_mappers()
    except Exception as e:
        # Each import then meets, and reports, the same problem itself.
        print(f"[ingest-processor] WARN: Could not load everything ahead: {e}", flush=True)


def _ensure_processed_books_dirs() -> None:
    """Ensure processed backups directory structure exists so backups never crash on missing folders."""
    try:
        processed_root = str(app_paths.processed_books_dir())
        os.makedirs(processed_root, exist_ok=True)
        for name in ("converted", "imported", "fixed_originals", "failed", "overwritten", "not_added"):
            os.makedirs(os.path.join(processed_root, name), exist_ok=True)
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not ensure processed_books directories: {e}", flush=True)


def conversion_deadline_seconds():
    """In-process conversion deadline, or None when there isn't one.

    The ingest service sets CWA_CONVERSION_DEADLINE_SECONDS just inside the
    hard `timeout` it wraps us in. Owning a deadline of our own is what lets a
    slow conversion end as an ordinary failure — which imports the original
    rather than losing it (#1094) — instead of a SIGTERM that kills us first.
    Absent or unparseable means no deadline, which is the right default for a
    direct invocation with no supervisor holding a stopwatch.

    OverflowError is caught alongside the parse errors: float('inf') parses
    cleanly and only fails at int(), and an unbounded deadline is exactly the
    case where we must not raise out of the caller's timeout= argument.
    """
    raw = os.environ.get("CWA_CONVERSION_DEADLINE_SECONDS")
    if not raw:
        return None
    try:
        value = int(float(raw))
    except (TypeError, ValueError, OverflowError):
        print(f"[ingest-processor] WARN: ignoring unparseable CWA_CONVERSION_DEADLINE_SECONDS={raw!r}", flush=True)
        return None
    return value if value > 0 else None


def conversion_budget_remaining():
    """Seconds left of the whole-process conversion budget, or None if unbounded.

    The budget is one shared allowance, not a fresh timeout per subprocess.
    A kepub ingest of a non-EPUB runs two conversions back to back, and giving
    each the full deadline would let them add up to more than the watchdog
    allows — the second would still be running when SIGTERM arrives, which is
    the book-losing failure #1094 is about. Anchoring to process start also
    matches what the outer `timeout` is actually measuring.

    A budget that is already spent returns a small positive value rather than
    zero or a negative: subprocess.run() treats that as an immediate
    TimeoutExpired, which routes into the ordinary conversion-failure handler
    and imports the original, instead of raising ValueError from a negative.
    """
    total = conversion_deadline_seconds()
    if total is None:
        return None
    return max(0.1, total - (time.monotonic() - _PROCESS_START_MONOTONIC))


def _is_heavy_scan(filepath) -> bool:
    """Whether the file is a PDF that would keep the converter busy for hours (#3070)."""
    if Path(filepath).suffix.lower() != ".pdf":
        return False
    from cps.services import pdf_scan
    return pdf_scan.check(filepath) != pdf_scan.CONVERTIBLE


@_contextmanager
def _conversion_input(filepath, temp_parent=None, env=None):
    """The file to hand to ebook-convert, and the options it needs for a comic."""
    if Path(filepath).suffix.lower() not in (".cbz", ".cbr", ".cb7"):
        yield str(filepath), []
        return
    app_paths.ensure_app_root_on_sys_path()
    from cps.services.comic_page_order import comic_conversion
    with comic_conversion(filepath, temp_parent=temp_parent, env=env) as prepared:
        yield prepared


def failed_backup_dir() -> str:
    """Absolute path of the folder holding files that failed to convert.

    cwa-init creates it, so the scandir in _load_backup_destinations() normally
    finds it. Bare-metal installs derive the fallback from their resolved
    config root instead of silently writing at the filesystem root.
    """
    return backup_destinations.get("failed") or str(
        app_paths.processed_books_dir() / "failed"
    )


def _load_backup_destinations() -> None:
    global backup_destinations
    try:
        backup_destinations = {
            entry.name: entry.path
            for entry in os.scandir(app_paths.processed_books_dir())
            if entry.is_dir()
        }
    except FileNotFoundError:
        # Fallback for test environments where /config might not exist
        backup_destinations = {}
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not scan processed_books: {e}", flush=True)
        backup_destinations = {}


def initialize_runtime() -> bool:
    """Initialize heavy ingest runtime after the target path has passed cheap validation."""
    global process_lock, _runtime_initialized, _runtime_init_attempted

    if _runtime_initialized:
        return True
    if _runtime_init_attempted:
        return False
    _runtime_init_attempted = True

    _ensure_project_root_on_path()
    _load_runtime_dependencies()
    _load_optional_cps_modules()

    process_lock = ProcessLock()
    if not process_lock.acquire(timeout=10):
        return False

    _ensure_processed_books_dirs()
    _load_backup_destinations()
    _runtime_initialized = True
    return True


def _is_missing_ingest_target(filepath: str) -> bool:
    return not os.path.isfile(filepath) and not os.path.isdir(filepath)


def _is_koreader_sync_enabled() -> bool:
    """Lazy proxy for cps.progress_syncing.settings.is_koreader_sync_enabled.

    Used to skip KOReader partial-MD5 generation when sync is disabled —
    matches the gating PR #94 added in ``cps/helper.py``. Fails closed so
    a missing setting can't accidentally trigger writes against a
    not-yet-created table. See fork #219.
    """
    try:
        from cps.progress_syncing.settings import is_koreader_sync_enabled
        return bool(is_koreader_sync_enabled())
    except Exception:
        return False


def gdrive_sync_if_enabled():
    """Sync Calibre library to Google Drive if enabled in app config."""
    if _GDRIVE_AVAILABLE and getattr(_cps_config, "config_use_google_drive", False):
        try:
            _gdriveutils.updateGdriveCalibreFromLocal()
            print("[ingest-processor] GDrive sync completed.", flush=True)
        except Exception as e:
            print(f"[ingest-processor] WARN: GDrive sync failed: {e}", flush=True)

def _acquire_process_lock_or_exit():
    """Single-instance guard. Run only when this module is executed as a
    script — never on import — so pytest-xdist workers (which share /tmp
    across processes) don't take each other out at import time. Triggers
    initialize_runtime() (CWA #1349 by @navels) which instantiates the
    process_lock lazily. If initialize_runtime() fails (e.g. missing
    heavy dependencies in a test environment), bail with exit code 2."""
    atexit.register(cleanup_lock)
    if not initialize_runtime():
        sys.exit(2)
    if process_lock is None or not process_lock.acquire(timeout=10):
        sys.exit(2)


def get_internal_api_url(path):
    """Construct internal API URL, respecting SSL configuration"""
    port = os.getenv('CWA_PORT_OVERRIDE', '8083').strip()
    if not port.isdigit():
        port = '8083'
    
    protocol = "http"
    certfile = None
    keyfile = None
    if _cps_config:
        certfile = getattr(_cps_config, "config_certfile", None)
        keyfile = getattr(_cps_config, "config_keyfile", None)
    if not certfile and not keyfile:
        try:
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute(
                    "SELECT config_certfile, config_keyfile FROM settings LIMIT 1"
                ).fetchone()
                if row:
                    certfile, keyfile = row[0], row[1]
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read TLS settings from app.db ({app_db_path}): {e}", flush=True)

    if certfile and keyfile and os.path.isfile(certfile) and os.path.isfile(keyfile):
        protocol = "https"
            
    if not path.startswith("/"):
        path = "/" + path
        
    return f"{protocol}://127.0.0.1:{port}{path}"


def get_internal_api_headers():
    """Provide headers that satisfy localhost-only internal endpoint checks."""
    return {"X-Forwarded-For": "127.0.0.1"}

def get_ingest_batch_dirty_file() -> str:
    return os.environ.get("CWA_INGEST_BATCH_DIRTY_FILE") or str(
        app_paths.config_dir() / "cwa_ingest_batch_dirty"
    )


def get_ingest_batch_active_file() -> str:
    return os.environ.get("CWA_INGEST_BATCH_ACTIVE_FILE") or str(
        app_paths.config_dir() / "cwa_ingest_batch_active"
    )


def mark_ingest_batch_dirty() -> None:
    dirty_file = get_ingest_batch_dirty_file()
    try:
        dirty_dir = os.path.dirname(dirty_file)
        if dirty_dir:
            os.makedirs(dirty_dir, exist_ok=True)
        with open(dirty_file, "w", encoding="utf-8") as marker:
            marker.write(f"dirty_at={int(time.time())}\n")
        print(f"[ingest-processor] Marked ingest batch follow-up dirty: {dirty_file}", flush=True)
    except Exception as e:
        print(f"[ingest-processor] WARN: Failed to mark ingest batch follow-up dirty: {e}", flush=True)


def mark_ingest_batch_active() -> None:
    active_file = get_ingest_batch_active_file()
    try:
        active_dir = os.path.dirname(active_file)
        if active_dir:
            os.makedirs(active_dir, exist_ok=True)
        with open(active_file, "w", encoding="utf-8") as marker:
            marker.write(f"active_at={int(time.time())}\n")
    except Exception as e:
        print(f"[ingest-processor] WARN: Failed to mark ingest active: {e}", flush=True)


def clear_ingest_batch_active() -> None:
    try:
        os.remove(get_ingest_batch_active_file())
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[ingest-processor] WARN: Failed to clear ingest active marker: {e}", flush=True)


def _post_internal_endpoint(path: str, payload: dict | None = None, timeout: int = 5) -> bool:
    global requests
    if requests is None:
        import requests as loaded_requests
        requests = loaded_requests

    retryable_statuses = (500, 503)
    retryable_exceptions = (requests.exceptions.Timeout, requests.exceptions.ConnectionError)
    max_attempts = 2 if path == "/cwa-internal/reconnect-db" else 1

    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(
                get_internal_api_url(path),
                json=payload,
                headers=get_internal_api_headers(),
                timeout=timeout,
                verify=False,
            )
            if resp.status_code == 200:
                return True
            if resp.status_code in retryable_statuses and attempt < max_attempts:
                print(
                    f"[ingest-processor] WARN: Batch follow-up endpoint {path} returned "
                    f"{resp.status_code}; retrying once",
                    flush=True,
                )
                time.sleep(1)
                continue
            print(
                f"[ingest-processor] WARN: Batch follow-up endpoint {path} returned {resp.status_code}",
                flush=True,
            )
            return False
        except retryable_exceptions as e:
            if attempt < max_attempts:
                print(
                    f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed transiently: "
                    f"{e}; retrying once",
                    flush=True,
                )
                time.sleep(1)
                continue
            print(f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed: {e}", flush=True)
            return False
        except Exception as e:
            print(f"[ingest-processor] WARN: Batch follow-up endpoint {path} failed: {e}", flush=True)
            return False
    return False


def duplicate_full_scan_running() -> bool:
    global requests
    if requests is None:
        import requests as loaded_requests
        requests = loaded_requests

    try:
        resp = requests.post(
            get_internal_api_url("/cwa-internal/duplicate-scan-status"),
            headers=get_internal_api_headers(),
            timeout=5,
            verify=False,
        )
        if resp.status_code != 200:
            print(
                f"[ingest-processor] WARN: Duplicate scan status endpoint returned {resp.status_code}; continuing ingest",
                flush=True,
            )
            return False
        data = resp.json()
        return bool(data.get("full_scan_running"))
    except Exception as e:
        print(f"[ingest-processor] WARN: Could not check duplicate scan status: {e}; continuing ingest", flush=True)
        return False


def wait_for_duplicate_full_scan_to_finish() -> None:
    start_time = time.time()
    logged_wait = False
    while duplicate_full_scan_running():
        elapsed = time.time() - start_time
        if elapsed > DUPLICATE_FULL_SCAN_WAIT_TIMEOUT_SECONDS:
            print(
                "[ingest-processor] WARN: Timed out waiting for duplicate full scan; continuing ingest",
                flush=True,
            )
            return
        if not logged_wait or int(elapsed) % 30 < DUPLICATE_FULL_SCAN_WAIT_INTERVAL_SECONDS:
            print("[ingest-processor] Duplicate full scan is running; waiting before modifying library", flush=True)
            logged_wait = True
        time.sleep(DUPLICATE_FULL_SCAN_WAIT_INTERVAL_SECONDS)


def run_post_batch_follow_up() -> int:
    """Run follow-up work once the ingest service observes a quiet dirty batch.

    After #1353 the per-book incremental duplicate scan happens inline during
    add_book_to_library / add_format_to_book, so the only deferred work left is
    the DB reconnect that flushes the long-lived web process's SQLAlchemy
    session and makes newly-added books visible. /duplicates/invalidate-cache
    and /cwa-internal/queue-duplicate-scan are no longer needed here.
    """
    print("[ingest-processor] Running post-batch follow-up", flush=True)
    checks = [
        _post_internal_endpoint("/cwa-internal/reconnect-db"),
    ]
    if all(checks):
        print("[ingest-processor] Post-batch follow-up completed", flush=True)
        return 0
    print("[ingest-processor] WARN: Post-batch follow-up incomplete", flush=True)
    return 1


def run_duplicate_scan_for_books(book_ids) -> None:
    parsed_book_ids = []
    for book_id in book_ids or []:
        try:
            parsed_book_id = int(book_id)
        except (TypeError, ValueError):
            continue
        if parsed_book_id > 0:
            parsed_book_ids.append(parsed_book_id)

    if not parsed_book_ids:
        return

    if _post_internal_endpoint(
        "/cwa-internal/run-duplicate-scan",
        payload={"book_ids": parsed_book_ids},
        timeout=30,
    ):
        print(
            f"[ingest-processor] Synchronous duplicate scan completed for book IDs: {parsed_book_ids}",
            flush=True,
        )
    else:
        print(
            f"[ingest-processor] WARN: Synchronous duplicate scan failed for book IDs: {parsed_book_ids}",
            flush=True,
        )


# fork #448: format-specific guidance appended to conversion-failure logs.
# An .acsm file is an Adobe fulfillment ticket, not a book — stock Calibre
# has no plugin for it, so ebook-convert dies with the unhelpful
# "No plugin to handle input format: acsm" and the user is left guessing.
# Keys are lowercase extensions; values are templates with a {filename} slot.
_CONVERSION_FAILURE_GUIDANCE = {
    'acsm': (
        "ACSM_NOTICE: '{filename}' is an Adobe ACSM fulfillment ticket, not an ebook — "
        "Ingest can fulfill it when an ACSM-capable import plugin (e.g. the ACSM Input "
        "plugin) is installed. Your options: (1) set CWA_CALIBRE_USER_PLUGINS=true and "
        "place the ACSM Input plugin zip in /config/.config/calibre/plugins (see the "
        "'Calibre plugins' section of the README), or (2) open the .acsm in Adobe "
        "Digital Editions or Calibre desktop to download the actual book, then drop "
        "the downloaded EPUB/PDF into the ingest folder instead. The original file "
        "has been moved to the failed books folder (processed_books/failed)."
    ),
    'lcpl': (
        "LCPL_NOTICE: '{filename}' is a Readium LCP licence file, not an ebook — "
        "fulfilling it requires an LCP-capable Calibre plugin. If Calibre attempted "
        "fulfilment and one is installed, its own output appears above this line and "
        "explains why fulfilment failed. Your "
        "recovery options are: (1) set CWA_CALIBRE_USER_PLUGINS=true and place the "
        "plugin zip in /config/.config/calibre/plugins (see the 'Calibre plugins' "
        "section of the README), or (2) fulfil the licence in an LCP-capable desktop "
        "reader, then drop the resulting EPUB/PDF into the ingest folder instead. "
        "The original file has been moved to the failed books folder "
        "(processed_books/failed)."
    ),
}

# Unlike ACSM's #984 refinement, LCPL has no marker-based branch because no
# real LCP plugin output markers have been measured; add one only with evidence.


# fork #984: the guidance above is right only when no ACSM plugin is present.
# A user whose DeACSM was installed and had run was still told to install one,
# because the message was chosen from the file extension alone while the
# plugin's own explanation ("ADE auth is missing or broken") scrolled past in
# the converter output. These markers are how a plugin announces itself there;
# Calibre's own "No plugin to handle input format: acsm" matches none of them,
# so it still reads as the absence signal it is.
_ACSM_PLUGIN_MARKERS = ('deacsm', 'acsm input')

_ACSM_PLUGIN_RAN_GUIDANCE = (
    "ACSM_NOTICE: '{filename}' is an Adobe ACSM fulfillment ticket, not an ebook. "
    "An ACSM-capable Calibre plugin is installed and did run, so this is not a "
    "missing-plugin problem — the plugin itself reported: \"{reason}\". Fix that "
    "and the ticket will fulfill; a broken or missing activation is the usual "
    "cause, and the plugin needs its own account data copied over (the 'account' "
    "folder inside plugins/ACSMInput, or plugins/DeACSM for the old DeACSM "
    "plugin), not just the plugin zip. Versions before 0.1.1 stop working after "
    "June 2027. Alternatively, open the .acsm in Adobe "
    "Digital Editions or Calibre desktop to download the actual book, then drop "
    "the downloaded EPUB/PDF into the ingest folder instead. The original file "
    "has been moved to the failed books folder (processed_books/failed)."
)


# fork #1228: no import hook turned the ticket into a book and none announced
# itself, so "install the plugin" may tell someone to place a zip they placed.
# @sgreadly measured both causes on a real ADE setup.
_ACSM_TICKET_RETURNED_GUIDANCE = (
    "ACSM_NOTICE: '{filename}' is an Adobe ACSM fulfillment ticket, not an ebook, "
    "and no Calibre import plugin turned it into a book. Check two things: "
    "(1) the plugin is registered, not only copied: the container log should show "
    "'Registered Calibre plugin' for it, and a zip added after the first batch "
    "registered needs: docker exec -e HOME=/config <container> "
    "/opt/calibre/calibre-customize -a \"/config/.config/calibre/plugins/<plugin file>.zip\". "
    "(2) the ACSM Input plugin (formerly DeACSM) has a completed activation: "
    "without one it hands the ticket back unchanged. Create the activation in "
    "Calibre desktop and copy its files into the container's plugins/ACSMInput "
    "folder (plugins/DeACSM for the old DeACSM plugin), then restart. Details: "
    "docs/calibre-plugins.md. The original file has been moved to the failed "
    "books folder (processed_books/failed)."
)

def _distinct_book_ids(book_ids):
    """The distinct integer ids in ``book_ids``, ascending.

    Callers pass whatever calibredb parsing produced: ``None`` entries and
    duplicates are dropped, and a non-integer id is skipped rather than raising.
    """
    ids = set()
    for book_id in book_ids or []:
        try:
            ids.add(int(book_id))
        except (TypeError, ValueError):
            continue
    return sorted(ids)


def stamp_books_with_import_time(connection, book_ids, now=None):
    """Set ``books.timestamp`` to the import time for every freshly added book.

    ``calibredb add`` derives ``timestamp`` from the file's own metadata, which
    for most EPUBs is the publication date and can be years old. Left alone, a
    book imported today lands wherever its publication date falls in "Newest"
    rather than at the top, which is fork #1331 as @Oakwhisper described it: one
    book added that day, sitting in the middle of the list.

    One ``calibredb add`` can report several ids — ``_parse_added_book_ids``
    handles ``Added book ids: 4, 5`` precisely because that happens — so every
    id from the run needs the same correction. Stamping only the last one leaves
    the rest of the batch carrying publication dates, which is what made the
    ordering look arbitrary rather than simply wrong.

    :param connection: Open sqlite3 connection to ``metadata.db`` with the
        ``title_sort`` function registered, since updating ``books`` fires a
        trigger that calls it.
    :param book_ids: The ids ``calibredb add`` reported. ``None`` entries and
        duplicates are ignored; a non-integer id is skipped rather than raising.
    :param now: Timestamp to write, in calibre's stored format. Defaults to the
        current time.
    :return: Number of rows updated.
    """
    ordered = _distinct_book_ids(book_ids)
    if not ordered:
        return 0
    if now is None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S+00:00")
    placeholders = ",".join("?" * len(ordered))
    cur = connection.cursor()
    cur.execute(
        "UPDATE books SET timestamp = ? WHERE id IN ({})".format(placeholders),
        [now, *ordered],
    )
    return cur.rowcount


def derive_title_sort_for_unsorted_imports(connection, book_ids):
    """Re-derive ``books.sort`` for freshly added books whose sort is just their title.

    ``calibredb add`` copies a file's embedded title sort (``calibre:title_sort``,
    or the EPUB 3 ``file-as`` refinement) straight into ``books.sort``; only a
    file without one gets the title-sort rule. Plenty of EPUBs carry a "title
    sort" that is the title again, so "The Donkey" files under T while "The Barn
    Door", which carried none, is derived by the rule and files under B — fork
    #2219 as @bcsteeve reported it. Nothing corrects it afterwards: calibre's
    ``books_update_trg`` re-derives ``sort`` only when the title itself changes.

    A stored sort identical to the title, for a title the configured rule would
    reorder, records no sorting decision, so it is re-derived through the same
    ``title_sort`` function the library uses. A sort that differs from the title
    ("Donkey, The", "Tolkien 01") is somebody's deliberate choice and stays, as
    does every title the rule leaves unchanged.

    :param connection: Open sqlite3 connection to ``metadata.db`` with the
        ``title_sort`` function registered for the configured regex.
    :param book_ids: The ids ``calibredb add`` reported. ``None`` entries and
        duplicates are ignored; a non-integer id is skipped rather than raising.
    :return: Number of books whose sort was re-derived.
    """
    ordered = _distinct_book_ids(book_ids)
    if not ordered:
        return 0
    placeholders = ",".join("?" * len(ordered))
    cur = connection.cursor()
    cur.execute(
        "UPDATE books SET sort = title_sort(title) WHERE id IN ({})"
        " AND sort = title AND title_sort(title) <> title".format(placeholders),
        ordered,
    )
    return cur.rowcount


def apply_library_sort_settings(connection, book_ids, *, as_written, ignore_file_sort, titles_as_written=False):
    """File newly added books the way this library asks for (#3062).

    :param connection: Open sqlite3 connection to ``metadata.db`` with the
        ``title_sort`` function registered.
    :param as_written: Authors file under their name as written. Their other
        books follow, since an author has one sort name.
    :param ignore_file_sort: A sort title or author carried in the file is
        replaced by the library's own.
    :param titles_as_written: The library has no title rule, so calibre's own
        "Hobbit, The" is undone.
    """
    from cps.string_helper import has_same_words, replace_author_sort
    for book_id in _distinct_book_ids(book_ids):
        if ignore_file_sort:
            connection.execute("UPDATE books SET sort = title_sort(title) WHERE id = ?", (book_id,))
        elif titles_as_written:
            title = connection.execute("SELECT title, sort FROM books WHERE id = ?", (book_id,)).fetchone()
            if title and has_same_words(title[1], title[0]):
                connection.execute("UPDATE books SET sort = title WHERE id = ?", (book_id,))
        authors = [(author_id, name.replace('|', ','), sort) for author_id, name, sort in connection.execute(
            "SELECT a.id, a.name, a.sort FROM authors a JOIN books_authors_link l ON l.author = a.id"
            " WHERE l.book = ? ORDER BY l.id", (book_id,)).fetchall()]
        row = connection.execute("SELECT author_sort FROM books WHERE id = ?", (book_id,)).fetchone()
        if not authors or not row:
            continue
        sorts = []
        for author_id, name, sort in authors:
            if as_written and sort != name and has_same_words(sort, name):
                others = connection.execute(
                    "SELECT b.id, b.author_sort FROM books b JOIN books_authors_link l ON l.book = b.id"
                    " WHERE l.author = ?", (author_id,)).fetchall()
                connection.executemany("UPDATE books SET author_sort = ? WHERE id = ?", [
                    (replace_author_sort(author_sort, sort, name), other_id) for other_id, author_sort in others])
                connection.execute("UPDATE authors SET sort = ? WHERE id = ?", (name, author_id))
                sort = name
            sorts.append(sort or name)
        parts = [part.strip() for part in (row[0] or '').split('&')]
        # Calibre's own ordering of the names counts as no decision; a
        # different sort name in the file is kept unless told to ignore it.
        unchosen = len(parts) == len(authors) and all(
            has_same_words(part, name) for part, (_id, name, _sort) in zip(parts, authors))
        if ignore_file_sort or (as_written and unchosen):
            connection.execute("UPDATE books SET author_sort = ? WHERE id = ?", (' & '.join(sorts), book_id))


def add_tag_to_books(connection, book_ids, tag):
    """Link ``tag`` to every book, keeping the tags each already has.

    Reuses an existing tag that differs only in case, as Calibre does, and
    queues each changed book for Calibre's metadata backup.

    :return: Number of books that did not have the tag yet.
    """
    ordered = _distinct_book_ids(book_ids)
    if not ordered:
        return 0
    cur = connection.cursor()
    cur.execute("INSERT OR IGNORE INTO tags(name) VALUES (?)", (tag,))
    tag_id = cur.execute(
        "SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (tag,)
    ).fetchone()[0]
    added = 0
    for book_id in ordered:
        cur.execute("INSERT OR IGNORE INTO books_tags_link(book, tag) VALUES (?, ?)", (book_id, tag_id))
        if cur.rowcount > 0:
            added += 1
            cur.execute("INSERT OR IGNORE INTO metadata_dirtied(book) VALUES (?)", (book_id,))
    return added


def _acsm_plugin_failure_reason(converter_output):
    """The line where an ACSM plugin reported its own failure, or None.

    None means "no evidence a plugin ran" — the caller must then keep the
    install-a-plugin guidance rather than guess.
    """
    reason = None
    for line in (converter_output or '').splitlines():
        stripped = line.strip()
        lowered = stripped.lower()
        if any(marker in lowered for marker in _ACSM_PLUGIN_MARKERS):
            # Last match wins: a plugin narrates its attempt before it
            # reports why the attempt failed, and the failure is the part
            # the user can act on.
            reason = stripped
    return _sanitise_for_log(reason)


# The reason is quoted back into a log line, and it comes from converter
# output — which can carry whatever a crafted file put into a title or a
# plugin diagnostic. Control characters there would let that content forge
# line structure or drive terminal escapes in whatever reads the log, so
# they are dropped and the length is capped before it is interpolated.
_LOG_REASON_MAX_CHARS = 300


def _sanitise_for_log(text):
    """Strip control characters and cap length. None passes through."""
    if text is None:
        return None
    cleaned = ''.join(
        ch for ch in text
        if not (ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f)
    )
    if len(cleaned) > _LOG_REASON_MAX_CHARS:
        cleaned = cleaned[:_LOG_REASON_MAX_CHARS] + '…'
    return cleaned


# How much converter output to keep for diagnosis. The tail is the useful
# end, because a plugin prints its error last. Bounded on both axes: a line
# cap as well as a line count, since 400 unbounded lines is not a bound. The
# retained tail is therefore ~1.6 MB worst case. One pathological line is
# still materialised transiently by the read below — that is inherent to
# reading newline-delimited output, and is not retained.
_CONVERTER_LOG_TAIL_LINES = 400
_CONVERTER_LOG_LINE_CHARS = 4096


def _run_converter_streaming(cmd, env, timeout=None, *, owned_process_group=False):
    """Run a converter, echoing its output live while keeping a bounded tail.

    The converter's output is the only place a Calibre plugin says why it
    failed, so the failure path needs a copy of it (#984). It also has to keep
    streaming as it arrives — a log that goes silent for the length of a
    conversion is indistinguishable from a hang — so this tees rather than
    captures.

    Returns the captured tail. Raises exactly what the callers already handle:
    CalledProcessError (tail on `.output`) for a non-zero exit, TimeoutExpired
    when the deadline passes, OSError when the converter cannot be run.
    """
    proc = subprocess.Popen(
        cmd, env=env, start_new_session=owned_process_group and os.name == "posix",
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        # errors='replace' is load-bearing, not defensive. Under the default
        # strict policy one undecodable byte — a latin-1 title echoed by a
        # plugin, say — raises inside the pump, which stops draining; the pipe
        # then fills, the converter blocks on write, and a conversion that
        # would have exited 0 instead burns the whole budget and fails. The
        # old subprocess.run() inherited the fd and never decoded, so nothing
        # here may reintroduce a decode that can raise.
        text=True, encoding='utf-8', errors='replace', bufsize=1,
    )
    def stop_owned_group():
        if owned_process_group and os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass  # Leader and all ordinary descendants already exited.

    tail = collections.deque(maxlen=_CONVERTER_LOG_TAIL_LINES)

    def _pump():
        try:
            for line in proc.stdout:
                if len(line) > _CONVERTER_LOG_LINE_CHARS:
                    line = line[:_CONVERTER_LOG_LINE_CHARS] + ' …[truncated]\n'
                print(line, end='', flush=True)
                tail.append(line)
        except (ValueError, OSError):
            # The pipe was closed under us by the timeout path below.
            pass

    # Draining on a thread keeps the deadline independent of whether the child
    # ever writes anything. A deadline checked inside the read loop never fires
    # for a converter that hangs silently, which is the case that matters.
    pump = threading.Thread(target=_pump, daemon=True)
    pump.start()
    try:
        returncode = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_owned_group()
        proc.kill()
        proc.wait()
        # Join before reading the tail, not after. This runs before the
        # finally below, so without the join the pump can still be appending
        # while ''.join() iterates the deque — that raises RuntimeError and
        # replaces the TimeoutExpired convert_book() handles, which is what
        # #1094 relies on to rescue the original file. The success path is
        # already safe: it reads the tail after the finally.
        pump.join(timeout=5)
        raise subprocess.TimeoutExpired(cmd, timeout, output=''.join(tail))
    finally:
        stop_owned_group()
        pump.join(timeout=5)
        try:
            if proc.stdout:
                proc.stdout.close()
        except (ValueError, OSError):
            pass

    output = ''.join(tail)
    if returncode != 0:
        raise subprocess.CalledProcessError(returncode, cmd, output=output)
    return output


# fork #1094: formats where a failed conversion means "this was never a book".
# Importing the original rescues a real book whose conversion failed, but for
# these it would file a junk entry — .acsm is an Adobe fulfilment ticket and
# .lcpl a Readium LCP licence; backup("failed") preserves either in that folder.
_NOT_A_BOOK_FORMATS = frozenset({'acsm', 'lcpl'})


# Convert Library's working dirs (PRIVATE_TMP_PREFIX in convert_library.py). It runs
# under its own lock, so a run may be converting a book in one of them right now.
CONVERT_LIBRARY_TMP_PREFIX = ".cwa_convert_library_"


def empty_tmp_conversion_dir(tmp_conversion_dir) -> None:
    """Remove what ingest left in the shared conversion dir, but not Convert Library's dirs."""
    try:
        entries = list(os.scandir(tmp_conversion_dir))
    except FileNotFoundError:
        return
    for entry in entries:
        if entry.name.startswith(CONVERT_LIBRARY_TMP_PREFIX):
            continue
        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path, ignore_errors=True)
        else:
            try:
                os.unlink(entry.path)
            except OSError:
                pass  # as rmtree(ignore_errors=True) did: one stuck file must not stop the rest


def is_a_book_format(input_format) -> bool:
    """False for formats that are tickets/licences rather than books."""
    return (input_format or '').lower() not in _NOT_A_BOOK_FORMATS


def is_rescuable_on_conversion_failure(input_format) -> bool:
    """Whether importing the original is right when its conversion failed.

    True for real book formats: a conversion failure says nothing about
    whether the file is a readable book. False for formats that are not
    books at all, where the original is a ticket or container.
    """
    return is_a_book_format(input_format)


def conversion_failure_guidance(input_format, filename, converter_output=None):
    """Return user-facing guidance for a failed conversion of input_format,
    or None when no format-specific advice exists.

    input_format may be None or any case; filename is interpolated into
    the returned message verbatim.

    converter_output is the converter's own output for this attempt. For
    .acsm it decides which of two opposite messages is true: telling a user
    to install a plugin they already have is the #984 complaint, so when the
    output shows a plugin ran, its own reported reason is surfaced instead.
    Without that evidence the original install-a-plugin guidance stands —
    the new branch fires only on positive proof, never on a guess.
    """
    fmt = (input_format or '').lower()
    template = _CONVERSION_FAILURE_GUIDANCE.get(fmt)
    if template is None:
        return None
    if fmt == 'acsm':
        reason = _acsm_plugin_failure_reason(converter_output)
        if reason:
            return _ACSM_PLUGIN_RAN_GUIDANCE.format(
                filename=filename, reason=reason)
        from calibre_ticket_fulfillment import TICKET_RETURNED
        if TICKET_RETURNED in (converter_output or ''):
            return _ACSM_TICKET_RETURNED_GUIDANCE.format(filename=filename)
    return template.format(filename=filename)


def _unused_copy_path(folder, name, source) -> Path:
    """Where to keep a copy of ``source`` under ``name``.

    Two different files can share a name, and the copy may be the only one left
    of the first, so a later one gets a number. The same bytes again share one
    copy (#3177).
    """
    name = Path(name)
    target = Path(folder) / name.name
    number = 2
    while target.exists() and not filecmp.cmp(source, target, shallow=False):
        target = Path(folder) / f"{name.stem} ({number}){name.suffix}"
        number += 1
    return target


def _fail_not_a_book_input(processor, filepath) -> None:
    """Preserve a ticket/licence and explain why it was not imported."""
    guidance = conversion_failure_guidance(
        processor.input_format, processor.filename
    )
    if guidance:
        print(f"\n[ingest-processor]: {guidance}\n", flush=True)
    saved_to = processor.backup(filepath, backup_type="failed")
    if not saved_to:
        raise PreserveIngestSourceError(
            f"{processor.filename} is not a book and no copy could be saved; original retained")
    _remove_completed_import_manifest(filepath)
    processor.ingest_result = {
        "result": ingest_results.FAILED, "detail": guidance, "saved_to": saved_to,
    }


def _unsupported_reason(filename: str) -> str:
    """Name the format, unless what follows the last dot is just part of the
    title, as in "A. Author - Titlepdf" (#3177)."""
    extension = Path(filename).suffix[1:]
    if not extension.isalnum():
        return "The file name has no extension, such as .epub or .pdf, so its format is unknown"
    return f"{extension.upper()} files are not supported"


def _set_aside_as_failed(processor, reason: str) -> None:
    """Keep a copy of a file that cannot be imported, or keep the file itself.

    main() deletes the dropped file when this returns, so a copy that could
    not be made has to stop that (#2802).
    """
    saved_to = processor.backup(processor.filepath, backup_type="failed")
    if not saved_to:
        raise PreserveIngestSourceError(f"{reason}; no copy could be saved, so the original is retained")
    processor.ingest_result = {
        "result": ingest_results.FAILED,
        "detail": reason,
        "saved_to": saved_to,
    }


def _keep_unconverted_input(processor) -> None:
    """Copy a file that failed to convert to the failed folder.

    A book is still imported in its own format afterwards. For a ticket or
    licence this is the end, so the copy is its result.
    """
    if is_a_book_format(processor.input_format):
        processor.unconverted_copy = processor.backup(processor.filepath, backup_type="failed") or None
        return
    _set_aside_as_failed(processor, f"The {processor.input_format.upper()} file could not be turned into a book")
    _remove_completed_import_manifest(processor.filepath)


def _unpack_archive(processor, filepath) -> None:
    """Put an archive's books in its folder; the watcher imports each of them."""
    manifest = Path(f"{filepath}.cwa.json")

    def hand_over_upload(book) -> None:
        # Each book of an uploaded archive belongs to its uploader and gets the tags.
        if not manifest.exists():
            return
        details = json.loads(manifest.read_text(encoding="utf-8"))
        details["original_filename"] = book.name
        Path(f"{book}.cwa.json").write_text(json.dumps(details), encoding="utf-8")

    formats = ((processor.supported_book_formats | processor.supported_audiobook_formats | set(processor.extra_formats))
               - set(processor.ingest_ignored_formats) - set(ingest_archives.ARCHIVE_FORMATS))
    try:
        books, some_left_out = ingest_archives.unpack(
            filepath, formats, processor.staging_dir, before_landing=hand_over_upload,
            target=processor.target_format if processor.auto_convert_on else None,
            convert_ignored=processor.convert_ignored_formats)
    except ingest_archives.ArchiveError as error:
        print(f"[ingest-processor]: {processor.filename}: {error}", flush=True)
        _set_aside_as_failed(processor, str(error))
        return
    saved_to = None
    if some_left_out and processor.cwa_settings.get("auto_backup_imports"):
        saved_to = processor.backup(filepath, backup_type="imported") or None
    print(f"[ingest-processor]: Unpacked {processor.filename}: {', '.join(book.name for book in books)}", flush=True)
    processor.ingest_result = {"result": ingest_results.UNPACKED, "saved_to": saved_to,
                               "detail": ", ".join(book.name for book in books)}


def _record_ingest_result(processor) -> None:
    """Store what became of the file. Runs during cleanup, so it never raises."""
    result = getattr(processor, "ingest_result", None)
    # Book sources has its own page for the books it fetched.
    if not result or getattr(processor, "acquisition_required", False):
        return
    try:
        ingest_results.record(
            processor.db, processor.filepath, filename=processor.original_filename,
            uploader_user_id=processor.uploader_user_id, **result)
    except AttributeError as error:
        print(f"[ingest-processor] WARN: could not record the result: {error}", flush=True)


def _remove_completed_import_manifest(filepath) -> None:
    """Remove only a successfully handled browser-upload import sidecar."""
    manifest_path = filepath + ".cwa.json"
    try:
        with open(manifest_path, 'r', encoding='utf-8') as manifest_file:
            manifest = json.load(manifest_file)
        if isinstance(manifest, dict) and manifest.get("action") == "import":
            os.remove(manifest_path)
    except (FileNotFoundError, OSError, ValueError, TypeError):
        pass


class NewBookProcessor:
    # What became of the file, for the record main() writes. None until known.
    ingest_result: dict | None = None

    def __init__(self, filepath: str):
        def _normalize_format(value: str) -> str:
            if value is None:
                return ""
            value = str(value).strip()
            if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
                value = value[1:-1]
            return value.strip().lower()

        def _normalize_format_list(values):
            if values is None:
                return []
            if isinstance(values, str):
                values = values.split(',') if values else []
            return [
                _normalize_format(v) for v in values
                if v is not None and str(v).strip() != ""
            ]

        # Settings / DB
        self.db = CWA_DB()
        self.cwa_settings = self.db.cwa_settings

        # Core ingest settings
        self.auto_convert_on = self.cwa_settings['auto_convert']
        self.target_format = _normalize_format(self.cwa_settings['auto_convert_target_format'])
        self.ingest_ignored_formats = _normalize_format_list(self.cwa_settings['auto_ingest_ignored_formats'])

        # Add known temporary / partial extensions
        for tmp_ext in ("crdownload", "download", "part", "uploading", "temp"):
            if tmp_ext not in self.ingest_ignored_formats:
                self.ingest_ignored_formats.append(tmp_ext)

        _ensure_project_root_on_path()
        from cps.services.ingest_extra_formats import EXTRA_FORMATS_SETTING, parse_extra_formats
        self.extra_formats = parse_extra_formats(self.cwa_settings.get(EXTRA_FORMATS_SETTING, ""))[0]

        self.convert_ignored_formats = _normalize_format_list(self.cwa_settings['auto_convert_ignored_formats'])
        self.convert_retained_formats = _normalize_format_list(self.cwa_settings.get('auto_convert_retained_formats', []))
        self.is_kindle_epub_fixer = self.cwa_settings['kindle_epub_fixer']
        self.is_comic_flatten_comicinfo = self.cwa_settings.get('comic_flatten_comicinfo', 0)

        # Formats
        self.supported_book_formats = {
            'acsm','lcpl','azw','azw3','azw4','cbz','cbr','cb7','cbc','chm','djvu','docx','epub','fb2','fbz','html','htmlz','kepub','kfx','kfx-zip','lit','lrf','mobi','odt','pdf','prc','pdb','pml','rb','rtf','snb','tcr','txtz','txt'
        }
        self.hierarchy_of_success = {
            'epub','kepub','lit','mobi','azw','azw3','fb2','fbz','azw4','prc','odt','lrf','pdb','cbz','pml','rb','cbr','cb7','cbc','chm','djvu','snb','tcr','pdf','docx','rtf','html','htmlz','txtz','txt'
        }
        self.supported_audiobook_formats = {'m4b', 'm4a', 'mp4'}

        # Directories
        self.ingest_folder, self.library_dir, self.tmp_conversion_dir = self.get_dirs(str(app_paths.dirs_json()))
        self.ingest_folder = os.path.normpath(self.ingest_folder)
        # Ensure library_dir is consistent with the main app's config
        app_db_path = get_app_db_path()
        with sqlite3.connect(app_db_path, timeout=30) as con:
            cur = con.cursor()
            try:
                db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
                if db_path:
                    self.library_dir = db_path
            except Exception as e:
                print(f"[ingest-processor] WARN: Could not read config_calibre_dir from app.db ({app_db_path}), using default. Error: {e}", flush=True)

        Path(self.tmp_conversion_dir).mkdir(exist_ok=True)
        self.staging_dir = os.path.join(self.tmp_conversion_dir, "staging")
        Path(self.staging_dir).mkdir(exist_ok=True)

        # Current file
        self.filepath = filepath
        self.filename = os.path.basename(filepath)
        # As-imported basename, snapshotted before any conversion/rename can
        # touch it — recorded into app.db after a successful add so users can
        # recognize misidentified auto-matches (fork #346).
        self.original_filename = Path(filepath).name
        # Browser/API imports set this from the sidecar. Watch-folder imports
        # remain global-only because they have no authenticated uploader.
        self.uploader_user_id = None
        self.uploader_was_personal_library = False
        self.upload_tags: list[str] = []
        self.can_convert, self.input_format = self.can_convert_check()
        # Determine if the file is already in the desired target format using normalized extensions
        self.is_target_format = (self.input_format.lower() == str(self.target_format).lower())

        # Calibre subprocess environment. HOME is only redirected to
        # /config when the operator opts in via CWA_CALIBRE_USER_PLUGINS;
        # otherwise the subprocess inherits the parent's HOME and any
        # third-party plugin .zip files in /config/.config/calibre/plugins
        # are NOT loaded. Closes upstream CWA #243 — see
        # cps.services.calibre_user_plugins.
        self.calibre_env = os.environ.copy()
        if _calibre_plugins is not None:
            _calibre_plugins.apply_to_env(self.calibre_env)

        self.metadata_db = os.path.join(self.library_dir, "metadata.db")
        # Split library support
        self.split_library = self.get_split_library()
        if self.split_library:
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = self.metadata_db
            self.library_dir = self.split_library["split_path"]

        # Track the last added Calibre book id(s) from calibredb output
        self.last_added_book_id: int | None = None
        self.last_added_book_ids: list[int] = []
        self._title_sort_regex = self._get_title_sort_regex()

    @staticmethod
    def _get_title_sort_regex() -> str:
        default_regex = (
            r'^(A|The|An|Der|Die|Das|Den|Ein|Eine|Einen|Dem|Des|Einem|Eines|Le|La|Les|L\'|Un|Une)\s+'
        )
        try:
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute(
                    "SELECT config_title_regex FROM settings LIMIT 1"
                ).fetchone()
                # Empty is a choice: titles sort as written (#3062).
                if row and row[0] is not None:
                    return row[0]
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read config_title_regex from app.db ({app_db_path}): {e}", flush=True)
        return default_regex

    @staticmethod
    def _get_sort_settings() -> tuple[bool, bool]:
        try:
            with sqlite3.connect(get_app_db_path(), timeout=30) as con:
                row = con.execute(
                    "SELECT config_author_sort_as_written, config_ignore_file_sort FROM settings LIMIT 1").fetchone()
            return (bool(row[0]), bool(row[1])) if row else (False, False)
        except sqlite3.Error as e:
            print(f"[ingest-processor] WARN: Could not read the sort settings: {e}", flush=True)
            return False, False

    @staticmethod
    def _parse_added_book_ids(output: str) -> list[int]:
        """Parse calibredb stdout for the 'Added/Merged/Updated book ids: X[, Y, ...]' line and return IDs.

        Handles variations like 'Added book id: 4' or 'Merged book ids: 4, 5'.
        """
        try:
            import re
            m = re.search(r"(?:Added|Merged|Updated) book id[s]?:\s*([0-9,\s]+)", output, flags=re.IGNORECASE)
            if not m:
                return []
            nums = m.group(1)
            ids = [int(x.strip()) for x in nums.split(',') if x.strip().isdigit()]
            return ids
        except Exception:
            return []

    def _register_title_sort_function(self, connection: sqlite3.Connection) -> bool:
        """Register title_sort SQL function on a raw SQLite connection."""
        try:
            import re
            title_pat = re.compile(self._title_sort_regex, re.IGNORECASE)

            def _title_sort(title):
                if title is None:
                    title = ""
                match = title_pat.search(title) if title_pat.groups else None
                if match:
                    prep = match.group(1)
                    title = title[len(prep):] + ', ' + prep
                return " ".join(str(title).split())

            connection.create_function("title_sort", 1, _title_sort)
            return True
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not register title_sort function: {e}", flush=True)
            return False

    def _calibre_may_make_up_cover(self) -> bool:
        """Whether a book without a cover may get the one Calibre invents (#1664)."""
        try:
            if _CPS_ROOT not in sys.path:
                sys.path.insert(0, _CPS_ROOT)
            from cps.services import cover_generator
            return cover_generator.settings_from_app_db(str(app_paths.app_db_path())).calibre_may_make_up_covers
        except Exception as error:
            print(f"[ingest-processor] WARN: could not read the cover settings: {error}", flush=True)
            return True

    def generate_missing_cover_if_enabled(self, book_id) -> bool:
        """Design a cover for an imported book that arrived without one.

        Opt-in (Admin -> Basic Configuration -> "Design a cover for books that
        arrive without one"). Best-effort throughout: an import must not fail
        because a cover could not be drawn, and a book that already has a cover
        is never touched — ``generate_cover_file`` refuses to overwrite, so a
        re-run over the same library is a no-op rather than a rewrite. If the
        flag commit fails, only this call's unchanged generated file is removed
        so a later explicit enabled pass can generate again.
        """
        if book_id is None:
            return False
        try:
            if _CPS_ROOT not in sys.path:
                sys.path.insert(0, _CPS_ROOT)
            from cps.services import cover_generator
        except ImportError as error:
            print(f"[ingest-processor] WARN: cover generator unavailable: {error}", flush=True)
            return False

        try:
            settings = cover_generator.settings_from_app_db(str(app_paths.app_db_path()))
            if not settings.auto_enabled:
                return False
            with sqlite3.connect(Path(self.metadata_db).resolve().as_uri() + "?mode=ro", uri=True, timeout=30) as connection:
                row = connection.execute("SELECT path, has_cover FROM books WHERE id = ?", (int(book_id),)).fetchone()
                if not row or row[1] or os.path.lexists(os.path.join(self.library_dir, row[0], "cover.jpg")):
                    return False
            with offline_library_access(), metadata_db_write_lock():
                with sqlite3.connect(self.metadata_db, timeout=30) as connection:
                    row = connection.execute(
                        "SELECT path, title, has_cover, series_index FROM books WHERE id = ?",
                        (int(book_id),),
                    ).fetchone()
                    if not row:
                        return False
                    book_path, title, has_cover, series_index = row
                    destination = os.path.join(self.library_dir, book_path, "cover.jpg")
                    if has_cover or os.path.lexists(destination):
                        return False
                    authors = [name for (name,) in connection.execute(
                        "SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
                        "WHERE l.book = ? ORDER BY l.id", (int(book_id),))]
                    series_row = connection.execute(
                        "SELECT s.name FROM series s JOIN books_series_link l ON l.series = s.id "
                        "WHERE l.book = ? LIMIT 1", (int(book_id),)).fetchone()

                created = []
                written = cover_generator.generate_cover_file(
                    destination,
                    cover_generator.BookCoverMeta(
                        title=title or "",
                        authors=authors,
                        series=series_row[0] if series_row else None,
                        series_index=series_index,
                    ),
                    preset=settings.default_preset, on_created=created.append,
                )
                if not written:
                    return False
                cover_generator.commit_generated_cover_flag(
                    self.metadata_db, book_id, destination, created[0] if created else None, timeout=30)
            print(f"[ingest-processor] INFO: Designed a cover for book {book_id} "
                  f"({settings.default_preset}) — it was imported without one.", flush=True)
            return True
        except Exception as error:
            print(f"[ingest-processor] WARN: Could not design a cover for book "
                  f"{book_id}: {error}", flush=True)
            return False

    def _fix_unicode_path(self, book_id: int) -> None:
        """Rename the path calibredb add generated with ascii_filename() to the
        CWA-canonical form produced by get_valid_filename_shared().

        calibredb always uses its internal ascii_filename() UDF when constructing
        on-disk paths, which transliterates Unicode (e.g. CJK characters) to
        romanized ASCII regardless of any preference. For example, a book by
        小野不由美 lands at Xiao Ye Bu You Mei/... on disk even when the library
        is configured for Unicode filenames.

        CWA's web-UI edit/save path already calls get_valid_filename_shared() and
        preserves Unicode. This method applies the same logic immediately after
        calibredb add so ingest and the web UI produce consistent paths.

        It is also what renames a book after a metadata fetch changed its title
        or author (#3287).
        """
        try:
            _ensure_project_root_on_path()
            from cps.utils.filename_sanitizer import get_valid_filename_shared
        except ImportError as e:
            print(f"[ingest-processor] WARN: filename_sanitizer unavailable; skipping path fix: {e}", flush=True)
            return

        try:
            with sqlite3.connect(get_app_db_path(), timeout=30) as con:
                row = con.execute(
                    "SELECT config_unicode_filename FROM settings LIMIT 1"
                ).fetchone()
            unicode_filename = bool(row[0]) if row and row[0] is not None else False
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read unicode_filename setting; skipping path fix: {e}", flush=True)
            return

        if unicode_filename and book_id != getattr(self, "metadata_fetched_book_id", None):
            return  # user wants ASCII filenames; calibredb already produced them

        try:
            with offline_library_access(), metadata_db_write_lock(), sqlite3.connect(self.metadata_db, timeout=30) as con:
                if not self._register_title_sort_function(con):
                    print(f"[ingest-processor] INFO: Skipping path fix for book {book_id} (title_sort unavailable).", flush=True)
                    return
                cur = con.cursor()
                row = cur.execute(
                    """SELECT b.title, b.path,
                              (SELECT a.name FROM authors a
                               JOIN books_authors_link l ON a.id = l.author
                               WHERE l.book = b.id ORDER BY l.id ASC LIMIT 1)
                       FROM books b WHERE b.id = ?""",
                    (book_id,),
                ).fetchone()
                if not row:
                    return
                title, old_path, first_author = row
                first_author = first_author or "Unknown"

                try:
                    author_dir = get_valid_filename_shared(first_author, chars=96, unicode_filename=unicode_filename)
                    title_dir  = get_valid_filename_shared(title, chars=96, unicode_filename=unicode_filename)
                    new_name   = (get_valid_filename_shared(title, chars=42, unicode_filename=unicode_filename)
                                  + " - "
                                  + get_valid_filename_shared(first_author, chars=42, unicode_filename=unicode_filename))
                except ValueError as e:
                    print(f"[ingest-processor] WARN: Skipping path fix for book {book_id}: invalid filename: {e}", flush=True)
                    return

                new_path = f"{author_dir}/{title_dir} ({book_id})"
                if old_path == new_path:
                    return  # already correct (ASCII-only title/author, or already fixed)

                data_rows = cur.execute(
                    "SELECT id, name, format FROM data WHERE book = ?", (book_id,)
                ).fetchall()

                old_abs = os.path.join(self.library_dir, old_path)
                new_abs = os.path.join(self.library_dir, new_path)

                if os.path.exists(old_abs):
                    os.makedirs(os.path.dirname(new_abs), exist_ok=True)
                    shutil.move(old_abs, new_abs)
                    try:
                        os.rmdir(os.path.dirname(old_abs))
                    except OSError:
                        pass  # other books are still in the old author's folder
                elif not os.path.exists(new_abs):
                    print(f"[ingest-processor] WARN: Path fix skipped for book {book_id}: directory not found at {old_abs!r}", flush=True)
                    return

                for data_id, old_name, fmt in data_rows:
                    ext = fmt.lower()
                    src = os.path.join(new_abs, f"{old_name}.{ext}")
                    dst = os.path.join(new_abs, f"{new_name}.{ext}")
                    if src != dst and os.path.exists(src):
                        shutil.move(src, dst)
                    cur.execute("UPDATE data SET name = ? WHERE id = ?", (new_name, data_id))

                cur.execute("UPDATE books SET path = ? WHERE id = ?", (new_path, book_id))
                print(
                    f"[ingest-processor] INFO: Fixed path for book {book_id}: "
                    f"{old_path!r} → {new_path!r}",
                    flush=True,
                )
        except Exception as e:
            print(f"[ingest-processor] WARN: Failed to fix path for book {book_id}: {e}", flush=True)

    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        app_db_path = get_app_db_path()
        with sqlite3.connect(app_db_path, timeout=30) as con:
            cur = con.cursor()
            split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

            if split_library:
                split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
                db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
                return {
                    "split_path": split_path,
                    "db_path": db_path,
                }
            else:
                return None


    def get_dirs(self, dirs_json_path: str) -> tuple[str, str, str]:
        ingest_folder = f"{app_paths.ingest_folder(dirs_json_path)}/"
        library_dir = f"{app_paths.calibre_library_dir(dirs_json_path)}/"
        tmp_conversion_dir = f"{app_paths.tmp_conversion_dir(dirs_json_path)}/"

        return ingest_folder, library_dir, tmp_conversion_dir


    def _folder_label_metadata(self) -> dict | None:
        """Build the selected folder-label operation from the original path."""
        _ensure_project_root_on_path()
        from cps.services.ingest_folder_labels import (
            IngestFolderLabelError,
            TARGET_DISABLED,
            TARGET_SETTING,
            NESTED_SETTING,
            folder_label_values,
        )

        target = self.cwa_settings.get(TARGET_SETTING, TARGET_DISABLED)
        if target == TARGET_DISABLED:
            return None
        if not isinstance(target, str) or (target != "tags" and not target.startswith("#")):
            raise PreserveIngestSourceError(
                "Invalid ingest folder-label target; original file retained"
            )
        try:
            values = folder_label_values(
                self.filepath,
                self.ingest_folder,
                nested=bool(self.cwa_settings.get(NESTED_SETTING, False)),
            )
        except IngestFolderLabelError as exc:
            raise PreserveIngestSourceError(
                f"Cannot derive configured ingest folder labels: {exc}; original retained"
            ) from exc
        if values is None:
            return None
        return {"target": target, "values": values}


    def can_convert_check(self) -> tuple[bool, str]:
        """When the current filepath isn't of the target format, this function will check if the file is able to be converted to the target format,
        returning a can_convert bool with the answer"""
        can_convert = False
        input_format = Path(self.filepath).suffix[1:].lower()
        if input_format in self.supported_book_formats:
            can_convert = True
        return can_convert, input_format

    def is_supported_audiobook(self) -> bool:
        input_format = Path(self.filepath).suffix[1:].lower()
        if input_format in self.supported_audiobook_formats:
            return True
        else:
            return False


    def _load_acquisition_intent(self, manifest):
        from cps.services.acquisition import ingest, runtime
        with runtime.open_ingest_repository(get_app_db_path()) as repo:
            self.acquisition_intent = ingest.load_intent(
                repo, self.filepath, self.ingest_folder, manifest
            )
        self.acquisition_acknowledged = False

    def _finish_acquisition(self, result):
        from cps.services.acquisition import ingest, runtime
        try:
            with runtime.open_ingest_repository(get_app_db_path()) as repo:
                ingest.finalize(repo, self.acquisition_intent, result, self.metadata_db, self.library_dir)
            self.acquisition_acknowledged = True
            # Receipt-only cleanup still runs when acquisition has been paused
            # and its download scheduler is no longer registered.
            try:
                from cps.services.acquisition.staging import cleanup_completed
                with runtime.open_ingest_repository(get_app_db_path()) as repo:
                    cleanup_completed(repo, Path(get_app_db_path()).parent / "acquisition-staging",
                                      self.acquisition_intent.job_id)
            except Exception:
                print("[ingest-processor] WARN: Completed acquisition staging cleanup deferred", flush=True)
        except Exception:
            raise RetryIngestSourceError("Acquisition acknowledgment failed; original retained") from None

    def _after_acquisition_import(self, staged_path, book_path):
        # Only a fresh new edition runs normal best-effort enrichment. Receipt
        # recovery/retained editions never repeat notifications or rewrite a
        # user's existing metadata. Failures cannot undo an acknowledged import.
        operations = [
            lambda: self.backup(str(staged_path), backup_type="imported") if self.cwa_settings.get("auto_backup_imports") else None,
            lambda: self.db.import_add_entry(staged_path.stem, str(self.cwa_settings.get("auto_backup_imports", False))),
            lambda: gdrive_sync_if_enabled(),
            lambda: self.apply_clean_up_rules(self.last_added_book_ids),
            lambda: self.fetch_metadata_if_enabled(book_id=self.last_added_book_id),
            lambda: self._fix_unicode_path(self.last_added_book_id),
            lambda: self.trigger_auto_send_if_enabled(book_id=self.last_added_book_id, book_path=book_path),
            lambda: self.generate_book_checksums_if_enabled(staged_path.stem, book_id=self.last_added_book_id),
            lambda: run_duplicate_scan_for_books(self.last_added_book_ids),
        ]
        for operation in operations:
            try:
                operation()
            except Exception:
                print("[ingest-processor] WARN: Acquisition post-import follow-up failed", flush=True)
        try:
            with offline_library_access(), metadata_db_write_lock(), sqlite3.connect(self.metadata_db, timeout=30) as con:
                if self._register_title_sort_function(con):
                    stamp_books_with_import_time(con, self.last_added_book_ids,
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S+00:00"))
        except Exception:
            print("[ingest-processor] WARN: Acquisition import timestamp update failed", flush=True)

    def _acquisition_result(self, source_digest):
        from cps.services.acquisition import ingest
        outcome = ingest.read_result(self.metadata_db, source_digest, self.library_dir)
        if outcome is None:
            return None
        return {"status": "already_imported", "source_sha256": outcome.source_sha256,
                "imported_sha256": outcome.imported_sha256,
                "book_ids": list(outcome.book_ids), "disposition": outcome.disposition}

    def record_original_filename(self, added: bool = True) -> None:
        """Persist the as-imported filename for every book id this add
        produced (fork #346) — the one stable reference for recognizing
        misidentified auto-matches after ingest renames the file.

        Direct sqlite write to app.db with a busy timeout. Note: the
        processor's other app.db access is read-only; this is its first
        WRITE — kept safe by app.db's WAL mode (writers don't block the web
        app's readers), the 30s busy timeout, and the best-effort except.
        ON CONFLICT(book_id) DO NOTHING: the CREATING import wins; format
        additions to an existing book never overwrite the original. Best
        effort: a failure (e.g. table missing on a first boot where the web
        app hasn't run its migrations yet) must never block the import.
        """
        # getattr defaults: tests (and any future code path) construct
        # NewBookProcessor via object.__new__ without running __init__ —
        # a missing attribute must mean "nothing to record", never an
        # AttributeError that trips the import's failure branch.
        book_ids = getattr(self, 'last_added_book_ids', None) or (
            [self.last_added_book_id]
            if getattr(self, 'last_added_book_id', None) else [])
        if not book_ids:
            return
        try:
            with sqlite3.connect(get_app_db_path(), timeout=30) as con:
                for bid in book_ids:
                    # A file the library turned away did not create this book,
                    # but its uploader still gets to see the copy that was kept.
                    if added and getattr(self, 'original_filename', None):
                        con.execute(
                            "INSERT INTO book_original_filename "
                            "(book_id, filename, created_at) "
                            "VALUES (?, ?, datetime('now')) "
                            "ON CONFLICT(book_id) DO NOTHING",
                            (int(bid), self.original_filename),
                        )
                    uploader_id = getattr(self, 'uploader_user_id', None)
                    if uploader_id is not None:
                        # A personal-library uploader must see a successful
                        # import. Whole-library accounts already see it, and
                        # therefore do not need a dormant membership row.
                        con.execute(
                            "INSERT INTO user_library_book "
                            "(user_id, book_id, added_at) "
                            "SELECT id, ?, datetime('now') FROM user "
                            "WHERE id = ? AND (? = 1 OR has_own_library = 1) "
                            "ON CONFLICT(user_id, book_id) DO NOTHING",
                            (int(bid), int(uploader_id), int(bool(getattr(
                                self, 'uploader_was_personal_library', False
                            )))),
                        )
        except (sqlite3.Error, ValueError, TypeError) as e:
            print(f"[ingest-processor] WARN: could not record original "
                  f"filename for {book_ids}: {e}", flush=True)
        finally:
            # A browser upload's explicit import manifest has served its purpose
            # once the add succeeded. Watch-folder imports have no sidecar.
            manifest_path = self.filepath + ".cwa.json"
            try:
                if os.path.exists(manifest_path):
                    with open(manifest_path, 'r', encoding='utf-8') as mf:
                        manifest = json.load(mf)
                    if manifest.get("action") == "import":
                        os.remove(manifest_path)
            except (OSError, ValueError, TypeError):
                pass

    def tag_upload(self, new_book_ids) -> None:
        """Add the tags the upload's manifest asks for (#3028, #3104) to the books
        it created. A file merged into a book that was already there leaves that
        book's tags alone. Runs after the metadata fetch, which may replace a
        book's tags. Best effort: a missing tag must never cost anyone their book."""
        tags = getattr(self, 'upload_tags', None)
        if not tags or not new_book_ids:
            return
        try:
            with offline_library_access(), metadata_db_write_lock(), sqlite3.connect(self.metadata_db, timeout=30) as con:
                for tag in tags:
                    add_tag_to_books(con, new_book_ids, tag)
            print(f"[ingest-processor] INFO: Tagged {new_book_ids} with {tags}.", flush=True)
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not tag {new_book_ids} with {tags}: {e}", flush=True)

    def _report_not_added(self, result: str, book_ids: list[int], reason: str) -> None:
        """Say plainly that the library did not take this file, and where a copy is."""
        saved_to = None
        if self.cwa_settings.get("auto_backup_imports"):
            # Named after the file people dropped. An earlier one of the same
            # name may be a different edition, so it is not overwritten.
            folder = backup_destinations.get("not_added") or str(app_paths.processed_books_dir() / "not_added")
            presented = Path(self._presented_name(self.filepath))
            try:
                os.makedirs(folder, exist_ok=True)
                target = _unused_copy_path(folder, presented.name, self.filepath)
                if not target.exists():
                    _copy_file(self.filepath, target)
                saved_to = str(target)
            except OSError as error:
                raise PreserveIngestSourceError(
                    f"{self.filename} was not added ({reason}) and no copy could be saved, "
                    f"so the original is retained: {error}") from error
        self.ingest_result = {
            "result": result, "book_id": book_ids[-1] if book_ids else None, "saved_to": saved_to,
        }
        kept = f"A copy is in {saved_to}." if saved_to else "No copy was kept, because import backups are off."
        print(f"[ingest-processor] NOT ADDED: {self._presented_name(self.filepath)}: {reason}. {kept}",
              flush=True)

    def backup(self, input_file, backup_type):
        """Copy a file to one of the processed_books folders.

        Returns the path of the copy, or False when there is none.
        """
        output_path = destination = None
        try:
            output_path = backup_destinations.get(backup_type)
            if not output_path:
                raise KeyError(f"No backup destination for type '{backup_type}'")
            # Ensure destination directory exists
            os.makedirs(output_path, exist_ok=True)
            destination = _unused_copy_path(output_path, os.path.basename(input_file), input_file)
            if not destination.exists():
                try:
                    _copy_file(input_file, destination)
                except BaseException:
                    # Half a copy is no copy, and would look like a different file.
                    destination.unlink(missing_ok=True)
                    raise
            os.utime(destination, None)
            # Name the absolute directory: "moved to failed backup" on its own
            # left users with nowhere to look (#1094).
            print(f"[ingest-processor]: Saved a copy of {os.path.basename(input_file)} to {destination}", flush=True)
            return str(destination)
        except Exception as e:
            # Never let backups crash ingest; just log the problem
            print(f"[ingest-processor]: ERROR - Failed to backup '{input_file}' to '{output_path}': {e}")
            return False


    def ingest_acsm(self) -> None:
        """Fulfill once through import hooks, then use guarded ordinary ingest."""
        from calibre_ticket_fulfillment import RESULT_PREFIX, load_result

        ticket = Path(self.filepath)
        source_digest = _sha256_file(ticket)
        acquisition = getattr(self, "acquisition_intent", None)
        previous = self._acquisition_result(source_digest) if acquisition else None
        existing = previous["book_ids"] if previous else (
            [] if acquisition else self._content_marker_book_ids(source_digest)
        )
        destination = app_paths.processed_books_dir() / 'acsm_fulfilled' / source_digest
        if existing:
            # This path reuses the normal durable receipt acknowledgement; it
            # returns before metadata hooks and never fulfills the ticket again.
            self.add_book_to_library(str(ticket), identity_path=str(ticket))
            if self.last_added_book_ids:
                shutil.rmtree(destination, ignore_errors=True)
            return

        try:
            recovered = load_result(destination, source_digest)
        except ValueError as error:
            print(f"[ingest-processor] {error}; original retained for manual recovery", flush=True)
            raise PreserveIngestSourceError(str(error)) from error
        helper = Path(__file__).with_name("calibre_ticket_fulfillment.py")
        try:
            if recovered:
                print(f"[ingest-processor] Reusing validated ACSM book: {recovered['path']}", flush=True)
                result = recovered
            else:
                print(f"[ingest-processor] Fulfilling ACSM through Calibre import hooks: {self.filename}", flush=True)
                output = _run_converter_streaming(
                    ["calibre-debug", "-e", str(helper), "--", "--source", str(ticket),
                     "--destination", str(destination)],
                    env=self.calibre_env, timeout=conversion_budget_remaining(), owned_process_group=True,
                )
                result = next(json.loads(line[len(RESULT_PREFIX):]) for line in reversed(output.splitlines())
                              if line.startswith(RESULT_PREFIX))
                if result != load_result(destination, source_digest):
                    raise ValueError("Fulfillment acknowledgement did not match its durable result")
            fulfilled = Path(result['path'])
            fulfilled_format = result['format']
            if _sha256_file(ticket) != source_digest:
                raise ValueError("Fulfillment changed the ticket identity")
        except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
            print(f"[ingest-processor] ACSM fulfillment failed: {type(error).__name__}", flush=True)
            if destination.exists():
                print(f"[ingest-processor] Retained ACSM recovery entry at {destination}", flush=True)
                raise PreserveIngestSourceError("ACSM fulfillment interrupted; original and recovery entry retained") from error
            guidance = conversion_failure_guidance("acsm", self.filename,
                converter_output=getattr(error, "output", None))
            if guidance:
                print(guidance, flush=True)
            saved_to = self.backup(str(ticket), backup_type="failed")
            if not saved_to:
                raise PreserveIngestSourceError("ACSM fulfillment failed; original retained")
            if acquisition:
                raise PreserveIngestSourceError("ACSM fulfillment failed; acquisition original retained")
            _remove_completed_import_manifest(str(ticket))
            self.ingest_result = {
                "result": ingest_results.FAILED,
                "detail": guidance or "The ACSM ticket could not be turned into a book",
                "saved_to": saved_to,
            }
            return

        import_path = str(fulfilled)
        # Auto-Convert governs the resulting book, not whether the ticket must
        # be fulfilled. Its ignore list applies to the actual EPUB/PDF format.
        if (self.auto_convert_on and fulfilled_format != self.target_format
                and fulfilled_format not in self.convert_ignored_formats):
            old_path, old_format = self.filepath, self.input_format
            try:
                self.filepath, self.input_format = str(fulfilled), fulfilled_format
                successful, converted = (self.convert_to_kepub() if self.target_format == "kepub"
                                         else self.convert_book())
                if successful:
                    import_path = converted
                else:
                    print("[ingest-processor] Importing the fulfilled book after optional conversion failed", flush=True)
            finally:
                self.filepath, self.input_format = old_path, old_format
        self.add_book_to_library(import_path, identity_path=str(ticket))
        kept_existing = (self.ingest_result or {}).get("result") == ingest_results.KEPT_EXISTING
        if not self.last_added_book_ids and not kept_existing:
            print(f"[ingest-processor] Fulfilled ACSM import incomplete; book retained at {fulfilled}", flush=True)
            raise PreserveIngestSourceError("Fulfilled ACSM book import incomplete; original and fulfilled book retained")
        shutil.rmtree(destination, ignore_errors=True)

    # Both upload routes stage a browser upload as
    # "<new|format>_<id>_<YYYYmmdd>_<HHMMSS>_<ffffff>_<name>" so that parallel
    # uploads never collide (cps.editbooks._get_ingest_path), and record the
    # browser's own file name in the .cwa.json sidecar.
    _UPLOAD_STAGING_PREFIX = re.compile(r"^(?:new|format)_\d+_\d{8}_\d{6}_\d{6}_")

    def _presented_name(self, path) -> str:
        """The file name ebook-convert and calibredb should see for ``path``.

        Calibre takes the title from the file name when the file carries none,
        so an upload staged as "new_1_20261113_112627_417824_Rig_Doc.docx" was
        imported titled "new 1 20261113 112627 417824 Rig_Doc". The staged name
        is also sanitised (spaces become underscores, a non-ASCII stem becomes
        "book", #2701), so when the sidecar names the original file, present
        its stem with the staged extension (the upload gate may have changed
        it, e.g. .fb2.zip to .fbz). A watch-folder drop has no sidecar and
        keeps its own name.
        """
        name = Path(path).name
        original = getattr(self, "original_filename", name)
        if original == Path(self.filepath).name:
            return name
        match = self._UPLOAD_STAGING_PREFIX.match(name)
        if not match:
            return name
        fallback = name[match.end():] or name
        suffix = Path(name).suffix
        stem = Path(str(original).replace("\\", "/")).name
        if suffix and stem.lower().endswith(suffix.lower()):
            stem = stem[:-len(suffix)]
        elif suffix.lower() == ".fbz" and stem.lower().endswith(".fb2.zip"):
            stem = stem[:-len(".fb2.zip")]
        else:
            stem = Path(stem).stem
        stem = "".join(ch for ch in stem if ch.isprintable()).strip().lstrip(".").strip()
        # Leave room under NAME_MAX for the suffix and any temp-name decoration.
        while len(stem.encode("utf-8")) > 200:
            stem = stem[:-1]
        stem = stem.rstrip()
        if not stem:
            return fallback
        return stem + suffix

    def convert_book(self, end_format=None) -> tuple[bool, str]:
        """Uses the following terminal command to convert the books provided using the calibre converter tool:\n\n--- ebook-convert myfile.input_format myfile.output_format\n\nAnd then saves the resulting files to the calibre-web import folder."""
        print(f"[ingest-processor]: Starting conversion process for {self.filename}...", flush=True)
        print(f"[ingest-processor]: Converting file from {self.input_format} to {self.target_format} format...\n", flush=True)
        print(f"\n[ingest-processor]: START_CON: Converting {self.filename}...\n", flush=True)

        if end_format == None:
            end_format = self.target_format # If end_format isn't given, the file is converted to the target format specified in the CWA Settings page

        original_filepath = Path(self.filepath)
        presented = self._presented_name(self.filepath)
        input_path = self.filepath
        if presented != original_filepath.name:
            # Show the converter the uploaded name without renaming the watched
            # source, which delete and backup still look for under its own name.
            # tmp_conversion_dir is emptied after every ingest run.
            # If that copy cannot be made, convert under the staging name as
            # before rather than fail the book.
            try:
                presented_dir = tempfile.mkdtemp(prefix="presented-", dir=self.tmp_conversion_dir)
                input_path = os.path.join(presented_dir, presented)
                try:
                    os.link(self.filepath, input_path)
                except OSError:
                    _copy_file(self.filepath, input_path)
            except OSError as e:
                print(f"[ingest-processor] WARN: could not present {self.filename} under its "
                      f"uploaded name, converting it as staged: {e}", flush=True)
                input_path = self.filepath
        target_filepath = f"{self.tmp_conversion_dir}{Path(presented).stem}.{end_format}"
        try:
            t_convert_book_start = time.time()
            with _conversion_input(input_path, self.tmp_conversion_dir, self.calibre_env) as (conv_input, options):
                command = ['ebook-convert', conv_input, target_filepath, *options]
                if end_format == "epub" and not self._calibre_may_make_up_cover():
                    command.append('--no-default-epub-cover')
                _run_converter_streaming(command,
                                         env=self.calibre_env,
                                         timeout=conversion_budget_remaining())
            t_convert_book_end = time.time()
            time_book_conversion = t_convert_book_end - t_convert_book_start
            print(f"\n[ingest-processor]: END_CON: Conversion of {self.filename} complete in {time_book_conversion:.2f} seconds.\n", flush=True)

            if self.cwa_settings['auto_backup_conversions']:
                self.backup(self.filepath, backup_type="converted")

            self.db.conversion_add_entry(Path(presented).stem,
                                        self.input_format,
                                        self.target_format,
                                        str(self.cwa_settings["auto_backup_conversions"]))

            return True, target_filepath

        except subprocess.CalledProcessError as e:
            # The tee already streamed ebook-convert's output to the service
            # log, so this line still points at it rather than repeating it.
            # The captured copy on e.output is not for display — it is what
            # lets the guidance below tell "no ACSM plugin installed" apart
            # from "a plugin ran and failed for its own reason" (#984).
            error_detail = e.stderr if e.stderr else "(see ebook-convert output above)"
            print(f"\n[ingest-processor]: CON_ERROR: {self.filename} could not be converted to {end_format} due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{error_detail}", flush=True)
            guidance = conversion_failure_guidance(self.input_format, self.filename,
                                                   converter_output=getattr(e, 'output', None))
            if guidance:
                print(f"\n[ingest-processor]: {guidance}\n", flush=True)
            _keep_unconverted_input(self)
            return False, ""

        except subprocess.TimeoutExpired:
            # Ran past our own deadline. Returning a normal failure hands control
            # back to main(), which imports the original — the alternative is the
            # supervisor's SIGTERM killing us mid-conversion, taking the book with
            # it, which is what #1094 reported.
            print(f"\n[ingest-processor]: CON_ERROR: {self.filename} could not be converted to {end_format} within its "
                  f"{conversion_deadline_seconds()}s conversion budget, which covers this whole ingest run — including "
                  f"the wait for the file to finish copying in, so a slow copy leaves less time to convert.\n"
                  f"A large or image-heavy book can legitimately need longer — raise 'Ingest Timeout' in CWA Settings "
                  f"to allow more time.", flush=True)
            _keep_unconverted_input(self)
            return False, ""

        except OSError as e:
            # ebook-convert missing or not executable. Still a conversion
            # failure, so it must not fall through as an unhandled exception.
            print(f"\n[ingest-processor]: CON_ERROR: could not run the converter for {self.filename}: {e}", flush=True)
            _keep_unconverted_input(self)
            return False, ""


    def _backup_failed_kepub_inputs(self, converted_filepath) -> None:
        """Keep the original alongside any intermediate epub.

        The kepub path may convert the original to epub first, and the old
        failure handler backed up only that intermediate — so for a non-epub
        input the failed folder never held the file the user actually dropped
        in, which is the one they would retry (#1094).
        """
        _keep_unconverted_input(self)
        if converted_filepath and str(converted_filepath) != str(self.filepath):
            self.backup(str(converted_filepath), backup_type="failed")


    # Kepubify can only convert EPUBs to Kepubs
    def convert_to_kepub(self) -> tuple[bool,str]:
        """Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other
        supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal
        so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results"""
        if self.input_format == "epub":
            print(f"[ingest-processor]: File in epub format, converting directly to kepub...", flush=True)
            converted_filepath = self.filepath
            convert_successful = True
        else:
            print("\n[ingest-processor]: *** NOTICE TO USER: Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other"
            "supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal"
            "so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results***\n", flush=True)
            convert_successful, converted_filepath = self.convert_book(end_format="epub") # type: ignore

        if convert_successful:
            converted_filepath = Path(converted_filepath)
            target_filepath = f"{self.tmp_conversion_dir}{converted_filepath.stem}.kepub"
            try:
                subprocess.run(['kepubify', '--inplace', '--calibre', '--output', self.tmp_conversion_dir, converted_filepath], check=True,
                               timeout=conversion_budget_remaining())
                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(self.filepath, backup_type="converted")

                self.db.conversion_add_entry(converted_filepath.stem,
                                            self.input_format,
                                            self.target_format,
                                            str(self.cwa_settings["auto_backup_conversions"]))

                return True, target_filepath

            except subprocess.CalledProcessError as e:
                error_detail = e.stderr if e.stderr else "(see kepubify output above)"
                print(f"[ingest-processor]: CON_ERROR: {self.filename} could not be converted to kepub due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{error_detail}", flush=True)
                self._backup_failed_kepub_inputs(converted_filepath)
                return False, ""
            except subprocess.TimeoutExpired:
                print(f"[ingest-processor]: CON_ERROR: {self.filename} could not be converted to kepub within "
                      f"{conversion_deadline_seconds()} seconds.\nRaise 'Ingest Timeout' in CWA Settings to allow more time.", flush=True)
                self._backup_failed_kepub_inputs(converted_filepath)
                return False, ""
            except Exception as e:
                # Must return a pair: main() unpacks this call, so falling
                # through returned None and raised TypeError, skipping the
                # failure fallback and dropping the book entirely (#1094).
                print(f"[ingest-processor] ingest-processor ran into the following error:\n{e}", flush=True)
                self._backup_failed_kepub_inputs(converted_filepath)
                return False, ""
        else:
            print(f"[ingest-processor]: An error occurred when converting the original {self.input_format} to epub. Cancelling kepub conversion...", flush=True)
            return False, ""


    def _keep_ingest_label_folders(self, parent_dir: str) -> bool:
        """Whether pruning this subtree could remove a reusable label folder."""
        folder = Path(os.path.abspath(parent_dir))
        ingest_root = Path(os.path.abspath(self.ingest_folder))
        if not folder.is_relative_to(ingest_root):
            return False

        _ensure_project_root_on_path()
        from cps.services.ingest_folder_labels import NESTED_SETTING, TARGET_DISABLED, TARGET_SETTING

        if self.cwa_settings.get(TARGET_SETTING, TARGET_DISABLED) == TARGET_DISABLED:
            return False
        if self.cwa_settings.get(NESTED_SETTING, False):
            # Even a blank folder name can contain reusable nested labels.
            return True
        return folder.parent == ingest_root and bool(folder.name.strip())


    def delete_current_file(self) -> None:
        """Deletes file just processed from ingest folder"""
        try:
            ext = Path(self.filename).suffix.replace('.', '')
            if ext in self.ingest_ignored_formats or self.filename.endswith(".cwa.json") or self.filename.endswith(".cwa.failed.json"):
                print(f"[ingest-processor] Skipping delete for ignored/temporary file: {self.filename}", flush=True)
                return
            if os.path.exists(self.filepath):
                os.remove(self.filepath) # Removes processed file
            else:
                # Likely a transient/temporary file (.uploading) that was renamed before we processed cleanup
                print(f"[ingest-processor] Skipping delete; file already gone: {self.filepath}", flush=True)
                return

            parent_dir = os.path.dirname(self.filepath)
            try:
                if (os.path.isdir(parent_dir) and os.path.exists(self.ingest_folder)
                        and os.path.normpath(parent_dir) != self.ingest_folder
                        and not self._keep_ingest_label_folders(parent_dir)):
                    subprocess.run(["find", parent_dir, "-type", "d", "-empty", "-delete"], check=False)
            except Exception as e:
                print(f"[ingest-processor] WARN: Failed pruning empty folders for {parent_dir}: {e}", flush=True)
        except Exception as e:
            print(f"[ingest-processor] WARN: Failed to delete processed file {self.filepath}: {e}", flush=True)

    def is_file_in_use(self, timeout: float = None) -> bool:
        """Wait until the file is no longer in use (write handle is closed) or timeout is reached.
        Returns True if file is ready, False if timed out or file vanished."""

        # Use configured timeout from CWA settings (default 15 minutes if not configured)
        if timeout is None:
            timeout_minutes = self.cwa_settings.get('ingest_timeout_minutes', 15)
            timeout = timeout_minutes * 60  # Convert to seconds
            if os.environ.get('CWA_INGEST_READINESS_TIMEOUT_SECONDS') == '0':
                timeout = 0  # Retry queues get one immediate writer probe.

        from ingest_budget import wait_for_file_ready
        return wait_for_file_ready(self.filepath, timeout)


    _COMIC_INGEST_EXTENSIONS = {'.cbz', '.cbt', '.cbr', '.cb7'}

    def _comic_calibredb_metadata_args(self, staged_path) -> list:
        """Read embedded ComicInfo.xml/CBI metadata so a tagged comic imports
        with its real title/series/authors instead of calibredb's bare
        filename guess. The ingest watcher never called cps.uploader.process
        (the same reader the manual web-upload path already uses), so a
        comic tagged by ComicTagger/Kapowarr/Mylar3 lost that metadata on
        auto-ingest even though the identical file uploaded by hand kept it.

        strict=True (see uploader.process docstring) means an untagged
        comic gets no calibredb flags here and falls through to the
        existing filename/web-lookup behavior, unchanged.
        """
        if Path(staged_path).suffix.lower() not in self._COMIC_INGEST_EXTENSIONS:
            return []
        if not _CPS_AVAILABLE or _uploader is None:
            return []

        try:
            rar_executable = getattr(_cps_config, 'config_rarfile_location', '') if _cps_config else ''
            meta = _uploader.process(
                str(staged_path),
                Path(staged_path).stem,
                Path(staged_path).suffix,
                rar_executable,
                no_cover=True,
                strict=True,
            )
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not read embedded comic metadata from "
                  f"{staged_path}: {e}", flush=True)
            return []

        args = []
        if meta.title:
            args += ["--title", meta.title]
        if meta.author:
            args += ["--authors", meta.author]
        if meta.series:
            args += ["--series", meta.series]
            # Issue numbers ("1A", "Annual 1", "½") aren't always numeric;
            # calibredb --series-index requires a number, so drop a value
            # it would reject rather than fail the whole import over it.
            if meta.series_id:
                try:
                    float(meta.series_id)
                    args += ["--series-index", str(meta.series_id)]
                except ValueError:
                    pass
        if meta.languages:
            args += ["--languages", meta.languages]
        return args


    def _metadata_from_filename(self) -> dict:
        """Title, author and ISBN from the file name, for the formats an admin
        chose (#3215). It is the format that arrived which counts, not the one
        it was converted to."""
        name = Path(str(getattr(self, "original_filename", None) or self.filepath).replace("\\", "/")).name
        stem, extension = os.path.splitext(name)
        chosen = self.cwa_settings.get("auto_ingest_filename_formats") or []
        if extension.lstrip(".").lower() not in chosen:
            return {}
        from cps.services.filename_metadata import from_filename
        return from_filename(stem, self.cwa_settings.get("auto_ingest_filename_order"))

    @staticmethod
    def _metadata_args_to_override(metadata_args) -> dict:
        result = {}
        metadata_args = list(metadata_args or [])
        mapping = {
            "--title": "title", "--authors": "authors", "--tags": "tags",
            "--series": "series", "--series-index": "series_index",
            "--languages": "languages", "--cover": "cover",
        }
        index = 0
        identifiers = {}
        while index < len(metadata_args):
            option = metadata_args[index]
            value = metadata_args[index + 1] if index + 1 < len(metadata_args) else ""
            if option == "--identifier" and ":" in str(value):
                key, identifier_value = str(value).split(":", 1)
                identifiers[key] = identifier_value
            elif option in mapping:
                result[mapping[option]] = value
            index += 2
        if identifiers:
            result["identifiers"] = identifiers
        return result

    def _calibre_transaction_command(
        self,
        staged_path: Path,
        staged_identity_path: Path,
        imported_digest: str,
        source_digest: str,
        metadata_override: dict,
        action: str,
    ) -> list[str]:
        helper = Path(__file__).with_name("calibre_ingest_transaction.py")
        command = [
            "calibre-debug", "-e", str(helper), "--",
            "--action", action,
            "--library-path", self.library_dir,
            "--path", str(staged_path),
            "--identity-path", str(staged_identity_path),
            "--expected-import-sha256", imported_digest,
            "--expected-source-sha256", source_digest,
            "--automerge", self.cwa_settings["auto_ingest_automerge"],
            "--metadata-json", json.dumps(metadata_override),
        ]
        if getattr(self, "acquisition_intent", None):
            command.append("--acquisition")
        if not self._calibre_may_make_up_cover():
            command.append("--no-made-up-cover")
        database_override = self.calibre_env.get("CALIBRE_OVERRIDE_DATABASE_PATH")
        if database_override:
            command.extend(["--database-path", database_override])
        return command

    @staticmethod
    def _parse_calibre_transaction_result(completed: subprocess.CompletedProcess) -> dict:
        for line in reversed((completed.stdout or "").splitlines()):
            if line.startswith("CWNG_INGEST_RESULT="):
                return json.loads(line.split("=", 1)[1])
        raise RuntimeError("Calibre ingest helper returned no result record")

    def _run_calibre_transaction(
        self,
        staged_path: Path,
        staged_identity_path: Path,
        imported_digest: str,
        source_digest: str,
        metadata_override: dict,
        action: str,
    ) -> dict:
        completed = _run_calibredb_add_with_retry(
            self._calibre_transaction_command(
                staged_path,
                staged_identity_path,
                imported_digest,
                source_digest,
                metadata_override,
                action,
            ),
            self.calibre_env,
            **offline_child_ownership(),
        )
        return self._parse_calibre_transaction_result(completed)

    def _content_marker_book_ids(self, digest: str) -> list[int]:
        marker_type = f"cwng_ingest_sha256_{digest}"
        with sqlite3.connect(self.metadata_db, timeout=30) as connection:
            rows = connection.execute(
                "SELECT book FROM identifiers WHERE type = ? AND val = ?",
                (marker_type, digest),
            ).fetchall()
        return sorted(int(row[0]) for row in rows)


    def _incoming_file_is_sane(self, staged_path: Path, text: bool = True) -> bool:
        """Fail closed unless the incoming replacement is actually readable.

        Metadata readability alone is not enough: DRM EPUBs and truncated
        books can expose title/author while their content is unusable. A full
        throwaway conversion exercises the input plugin and content pipeline.
        Audiobooks use Mutagen in a bounded child process because ebook-convert
        is not their validator and the production image does not ship ffprobe.
        """
        try:
            raw_timeout = os.environ.get("CWA_INGEST_OVERWRITE_SANITY_TIMEOUT_SECONDS", "90")
            try:
                sanity_timeout = float(raw_timeout)
                if sanity_timeout <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                sanity_timeout = 90.0
            with tempfile.TemporaryDirectory(
                prefix="overwrite-sanity-", dir=self.tmp_conversion_dir
            ) as sanity_dir:
                if text:
                    output_path = Path(sanity_dir) / "validated.epub"
                    subprocess.run(
                        ["ebook-convert", str(staged_path), str(output_path)],
                        env=self.calibre_env,
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=sanity_timeout,
                    )
                    return output_path.is_file() and output_path.stat().st_size > 0

                probe = (
                    "import sys, mutagen; "
                    "audio = mutagen.File(sys.argv[1]); "
                    "duration = getattr(getattr(audio, 'info', None), 'length', 0) or 0; "
                    "print(duration); "
                    "raise SystemExit(0 if audio is not None and duration > 0 else 1)"
                )
                result = subprocess.run(
                    [sys.executable, "-c", probe, str(staged_path)],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=sanity_timeout,
                )
                return bool(result.stdout.strip())
        except (OSError, subprocess.SubprocessError) as error:
            print(
                f"[ingest-processor] ERROR: Refusing destructive automerge for "
                f"{staged_path.name}; incoming sanity check failed: {error}",
                flush=True,
            )
            return False


    @staticmethod
    def _fsync_directory(path: Path) -> None:
        directory_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    @staticmethod
    def _overwrite_recovery_limit() -> int:
        try:
            value = int(os.environ.get("CWA_INGEST_OVERWRITE_RECOVERY_MAX_SETS", "100"))
            return value if value > 0 else 100
        except (TypeError, ValueError):
            return 100

    def _prune_overwrite_recovery_sets(self, recovery_root: Path, keep: int) -> None:
        recovery_sets = sorted(
            (item for item in recovery_root.iterdir() if item.is_dir()),
            key=lambda item: (item.stat().st_mtime_ns, item.name),
        )
        stale_sets = recovery_sets if keep == 0 else recovery_sets[:-keep]
        for stale in stale_sets if len(recovery_sets) > keep else ():
            shutil.rmtree(stale)
        if len(recovery_sets) > keep:
            self._fsync_directory(recovery_root)

    def _preserve_overwritten_formats(
        self, existing_paths: list[Path], staged_path: Path
    ) -> bool:
        """Copy every format Calibre may replace into a unique recovery set."""
        self._overwrite_recovery_pairs = []
        recovery_root = backup_destinations.get("overwritten") or str(
            app_paths.processed_books_dir() / "overwritten"
        )
        try:
            recovery_root = Path(recovery_root)
            recovery_root_existed = recovery_root.exists()
            recovery_root.mkdir(parents=True, exist_ok=True)
            if not recovery_root_existed:
                self._fsync_directory(recovery_root.parent)
            # Make room before creating a new set. Failure is fatal: silently
            # allowing this directory to grow without bound is not recovery.
            self._prune_overwrite_recovery_sets(
                recovery_root, max(0, self._overwrite_recovery_limit() - 1)
            )
            recovery_dir = Path(
                tempfile.mkdtemp(
                    prefix=f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{staged_path.stem}_",
                    dir=str(recovery_root),
                )
            )
            self._fsync_directory(recovery_root)
            for index, existing_path in enumerate(existing_paths, start=1):
                destination = recovery_dir / f"{index}_{existing_path.name}"
                source_digest = _sha256_file(existing_path)
                _copy_file(existing_path, destination)
                if _sha256_file(destination) != source_digest:
                    raise OSError(f"digest mismatch preserving {existing_path}")
                with destination.open("rb") as preserved_file:
                    os.fsync(preserved_file.fileno())
                self._overwrite_recovery_pairs.append((existing_path, destination))
            self._fsync_directory(recovery_dir)
            print(
                f"[ingest-processor] Preserved {len(existing_paths)} existing "
                f"format(s) before overwrite in {recovery_dir}",
                flush=True,
            )
            return True
        except Exception as error:
            print(
                f"[ingest-processor] ERROR: Refusing destructive automerge; "
                f"could not preserve every existing format: {error}",
                flush=True,
            )
            return False


    def _restore_overwritten_formats(
        self, recovery_pairs: list[tuple[Path, Path]]
    ) -> bool:
        """Restore each verified format after an uncommitted helper failure."""
        try:
            for existing_path, preserved_path in recovery_pairs:
                expected_digest = _sha256_file(preserved_path)
                restore_fd, restore_name = tempfile.mkstemp(
                    prefix=f".{existing_path.name}.restore.",
                    dir=str(existing_path.parent),
                )
                os.close(restore_fd)
                restore_path = Path(restore_name)
                try:
                    _copy_file(preserved_path, restore_path)
                    if _sha256_file(restore_path) != expected_digest:
                        raise OSError(f"digest mismatch restoring {existing_path}")
                    with restore_path.open("rb") as restored_file:
                        os.fsync(restored_file.fileno())
                    os.replace(restore_path, existing_path)
                    self._fsync_directory(existing_path.parent)
                finally:
                    restore_path.unlink(missing_ok=True)
            if recovery_pairs:
                print(
                    f"[ingest-processor] Restored {len(recovery_pairs)} previous "
                    "format(s) after an uncommitted Calibre helper failure",
                    flush=True,
                )
            return True
        except Exception as error:
            print(
                f"[ingest-processor] ERROR: could not restore previous format "
                f"after an uncommitted Calibre helper failure: {error}",
                flush=True,
            )
            return False


    def _quarantine_or_preserve_source(self, staged_path: Path, reason: str) -> bool:
        print(f"[ingest-processor] ERROR: {reason}", flush=True)
        saved_to = self.backup(str(staged_path), backup_type="failed")
        if saved_to:
            self.ingest_result = {
                "result": ingest_results.FAILED, "detail": reason,
                "saved_to": saved_to,
            }
            return False
        raise PreserveIngestSourceError(
            f"quarantine failed; source retained for operator recovery: {self.filepath}"
        )

    def _prepare_destructive_overwrite(
        self, staged_path: Path, existing_paths: list[Path], *, text: bool
    ) -> bool:
        """Validate an actual same-format overwrite outside the metadata lock."""
        if not existing_paths:
            return True
        if not self._incoming_file_is_sane(staged_path, text=text):
            return self._quarantine_or_preserve_source(
                staged_path, "Refusing destructive automerge; incoming file failed sanity validation"
            )
        return True

    @offline_library_operation
    def _current_overwrite_candidates(
        self,
        staged_path: Path,
        staged_identity_path: Path,
        imported_digest: str,
        source_digest: str,
        metadata_override: dict,
    ) -> list[Path]:
        if getattr(self, "acquisition_intent", None) or self.cwa_settings.get("auto_ingest_automerge") != "overwrite":
            return []
        if metadata_override.get("ingest_folder_labels"):
            if self._content_marker_book_ids(source_digest):
                # The surrounding caller holds metadata_db_write_lock for the
                # transactional retry. A prior source marker makes format
                # inspection unnecessary: this path only adds label values.
                self._folder_label_marker_replay = True
                return []
        inspection = self._run_calibre_transaction(
            staged_path,
            staged_identity_path,
            imported_digest,
            source_digest,
            metadata_override,
            "inspect",
        )
        return [Path(item["path"]) for item in inspection.get("formats", [])]

    def _import_unless_replacing(
        self,
        staged_path: Path,
        staged_identity_path: Path,
        imported_digest: str,
        source_digest: str,
        metadata_override: dict,
    ) -> dict | None:
        """Import in one library open when overwrite mode has nothing to replace.

        Opening a large library takes seconds, and most imports are new books
        (#2907). The helper checks and imports under the same lock, and changes
        nothing when a matching format exists: the result then has the status
        "inspect" and lists those formats, for the caller to validate and
        preserve before importing. None means nothing was learned and the caller
        has to inspect. That also covers any failure here, so failures are still
        judged in one place.
        """
        if (getattr(self, "acquisition_intent", None)
                or self.cwa_settings.get("auto_ingest_automerge") != "overwrite"
                # Folder labels already inspect once, under the lock.
                or metadata_override.get("ingest_folder_labels")):
            return None
        try:
            with offline_library_access(), metadata_db_write_lock() as transaction_fd, offline_writer_ownership(transaction_fd):
                return self._run_calibre_transaction(
                    staged_path,
                    staged_identity_path,
                    imported_digest,
                    source_digest,
                    metadata_override,
                    "import-unless-replacing",
                )
        except (LibraryBusyError, TimeoutError):
            raise
        except Exception as error:
            print(f"[ingest-processor] Direct import did not complete, checking the "
                  f"library first: {error}", flush=True)
            return None

    def _preserve_current_overwrite_candidates(
        self, staged_path: Path, existing_paths: list[Path]
    ) -> bool:
        if existing_paths and not self._preserve_overwritten_formats(existing_paths, staged_path):
            return self._quarantine_or_preserve_source(
                staged_path, "Refusing destructive automerge; previous format preservation failed"
            )
        return True


    def add_book_to_library(
        self,
        book_path: str,
        text: bool = True,
        format: str = "text",
        identity_path: str | None = None,
    ) -> None:
        folder_label_data = self._folder_label_metadata()
        # A converter may emit different package bytes on each run. Its durable
        # retry identity is therefore the staged source that generated the
        # package, while the imported package gets a separate integrity hash.
        identity_source_path = Path(identity_path or book_path)
        acquisition = getattr(self, "acquisition_intent", None)
        if acquisition:
            # Processing may modify its input. Always leave the published source
            # untouched until the durable app.db receipt acknowledges Calibre.
            identity_source_path = acquisition.source_path
            processing_dir = Path(tempfile.mkdtemp(prefix="acquisition-process-", dir=self.tmp_conversion_dir))
            processing_path = processing_dir / Path(book_path).name
            _copy_file(book_path, processing_path)
            book_path = str(processing_path)
        # Normalize a KEPUB before it enters the library (#1715). Every ingest
        # route lands here -- kepubify output, a file already in the target
        # format, and a format the user told CWA not to convert -- and none of
        # them normalized, so a Kobo would derive each chapter's id from the TOC
        # entry verbatim, fragment included, and file every highlight made there
        # under an id no spine row carries. The repair task cannot cover for this:
        # it is one-shot per REPAIR_VERSION.
        # This is a new-book boundary, so it explicitly opts into spine
        # splitting. Existing-library repair keeps the default disabled.
        # Non-fatal by design: normalize_kepub_package logs and returns None with
        # the archive untouched, and importing an un-normalized KEPUB beats
        # refusing the ingest.
        if os.path.splitext(book_path)[1].lower() == ".kepub":
            if _normalize_kepub_package is None:
                _load_optional_cps_modules()
            if _normalize_kepub_package is not None:
                try:
                    _normalize_kepub_package(book_path, split_chapters=True)
                except Exception as e:
                    print(f"[ingest-processor] WARN: could not normalize KEPUB "
                          f"{book_path}: {e}", flush=True)

        # If kindle-epub-fixer is on, run it first and import the *fixed* file.
        if str(book_path).lower().endswith(".epub") and self.target_format == "epub" and self.is_kindle_epub_fixer:
            fixed_epub_path = Path(self.tmp_conversion_dir) / os.path.basename(book_path)
            self.run_kindle_epub_fixer(book_path, dest=self.tmp_conversion_dir)
            try:
                # Use the fixed path only if the fixer succeeded and created a non-empty file
                if fixed_epub_path.exists() and fixed_epub_path.stat().st_size > 0:
                    book_path = str(fixed_epub_path)
                else:
                    print(f"[ingest-processor] WARN: Kindle EPUB fixer did not produce a valid output file. Importing original.", flush=True)
            except OSError as e:
                if e.errno == 36: # Filename too long
                    print(f"[ingest-processor] Skipping file due to OS path length error: {book_path}", flush=True)
                    _set_aside_as_failed(self, "The file name is too long for this system")
                    return
                else:
                    print(f"[ingest-processor] An error occurred while checking the fixed EPUB path on {book_path}:\n{e}", flush=True)
                    raise

        print("[ingest-processor]: Importing new book to CWA...")
        source_path = Path(book_path)
        if not source_path.exists() or source_path.stat().st_size == 0:
            print(f"[ingest-processor] ERROR: Import file is missing or empty, skipping: {book_path}", flush=True)
            _set_aside_as_failed(self, "The file to import is missing or empty")
            return

        # Stage file for import
        staged_path = Path(self.staging_dir) / self._presented_name(source_path)
        try:
            try:
                _copy_file(source_path, staged_path)
            except OSError as e:
                if staged_path.name == source_path.name:
                    raise
                # Some filesystems (SMB, exFAT) refuse characters a browser
                # name may carry, such as ':' or '?'. Import under the staged
                # name rather than fail the book.
                print(f"[ingest-processor] WARN: could not stage {source_path.name} as "
                      f"{staged_path.name!r}, importing it under its sanitised name: {e}", flush=True)
                if staged_path.exists():
                    os.remove(staged_path)
                staged_path = Path(self.staging_dir) / (
                    self._UPLOAD_STAGING_PREFIX.sub("", source_path.name, count=1) or source_path.name
                )
                _copy_file(source_path, staged_path)
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to stage file for import: {e}", flush=True)
            _set_aside_as_failed(self, f"The file could not be copied for import: {e}")
            return

        staged_identity_path = staged_path
        if identity_source_path.resolve() != source_path.resolve():
            try:
                identity_fd, identity_name = tempfile.mkstemp(
                    prefix="source-identity-",
                    suffix=identity_source_path.suffix,
                    dir=self.staging_dir,
                )
                os.close(identity_fd)
                staged_identity_path = Path(identity_name)
                _copy_file(identity_source_path, staged_identity_path)
            except Exception as e:
                print(f"[ingest-processor] ERROR: Failed to stage source identity: {e}", flush=True)
                if staged_path.exists():
                    os.remove(staged_path)
                _set_aside_as_failed(self, f"The file could not be copied for import: {e}")
                return

        if getattr(self, "is_comic_flatten_comicinfo", False) and comic is not None and staged_path.suffix.lower() == ".cbz":
            try:
                if comic.flatten_comicinfo_to_root(str(staged_path)):
                    print(f"[ingest-processor] Moved a misplaced ComicInfo.xml to the "
                          f"archive root: {staged_path.name}", flush=True)
            except Exception as e:
                print(f"[ingest-processor] WARN: Could not flatten ComicInfo.xml for "
                      f"{staged_path.name}, importing as-is: {e}", flush=True)

        try:
            mark_ingest_batch_active()
            wait_for_duplicate_full_scan_to_finish()
            # Verify both staged snapshots. The source digest is the durable
            # retry marker; the imported digest catches changes to the exact
            # package Calibre will copy. The helper rehashes both paths.
            imported_digest = _sha256_file(staged_path)
            source_digest = _sha256_file(staged_identity_path)
            if acquisition and source_digest != acquisition.source_sha256:
                raise PreserveIngestSourceError("Acquisition source identity changed; original retained")
            prior_acquisition = self._acquisition_result(source_digest) if acquisition else None
            already_imported_ids = (prior_acquisition["book_ids"] if prior_acquisition else []) if acquisition else self._content_marker_book_ids(source_digest)
            if already_imported_ids:
                self.last_added_book_ids = already_imported_ids
                self.last_added_book_id = already_imported_ids[-1]
                if folder_label_data is None:
                    if acquisition:
                        self._finish_acquisition(prior_acquisition)
                        print(
                            f"[ingest-processor] Content already imported; skipping duplicate add: {staged_path.name}",
                            flush=True,
                        )
                        return
                    self.record_original_filename()
                    self._report_not_added(
                        ingest_results.ALREADY_IMPORTED, already_imported_ids,
                        f"this exact file was already imported, as book {already_imported_ids[-1]}")
                    return
                # A known duplicate only needs a narrow metadata update. Do
                # not run overwrite inspection or format recovery for it:
                # those Calibre opens can fail independently of this safe
                # additive tag operation, and no format should be replaced.
                with offline_library_access(), metadata_db_write_lock() as transaction_fd, offline_writer_ownership(transaction_fd):
                    replay_result = self._run_calibre_transaction(
                        staged_path,
                        staged_identity_path,
                        imported_digest,
                        source_digest,
                        {"ingest_folder_labels": folder_label_data},
                        "apply-folder-labels",
                    )
                replay_ids = [int(value) for value in replay_result.get("book_ids", [])]
                if replay_ids:
                    self.last_added_book_ids = replay_ids
                    self.last_added_book_id = replay_ids[-1]
                if acquisition:
                    self._finish_acquisition(replay_result)
                mark_ingest_batch_dirty()
                print(
                    f"[ingest-processor] Applied folder labels to already imported book: {staged_path.name}",
                    flush=True,
                )
                if not acquisition:
                    self.record_original_filename()
                    self._report_not_added(
                        ingest_results.ALREADY_IMPORTED, self.last_added_book_ids,
                        f"this exact file was already imported, as book {self.last_added_book_id}")
                return

            if text:
                comic_meta_args = self._comic_calibredb_metadata_args(staged_path)
                metadata_override = self._metadata_args_to_override(comic_meta_args)
            else:  # audiobook path
                meta = audiobook.get_audio_file_info(str(staged_path), format, os.path.basename(str(staged_path)), False)

                # Coalesce metadata to safe strings
                _title = str(meta[2]) if meta[2] else Path(staged_path).stem
                _authors = str(meta[3]) if meta[3] else ""
                _tags = str(meta[6]) if meta[6] else ""
                _series = str(meta[7]) if meta[7] else ""
                _series_index = str(meta[8]) if meta[8] is not None and meta[8] != "" else None
                _languages = str(meta[9]) if meta[9] else ""
                _cover = meta[4] if meta[4] and isinstance(meta[4], str) else None

                metadata_override = {
                    "title": _title,
                    "authors": _authors,
                    "tags": _tags,
                    "series": _series,
                    "series_index": _series_index,
                    "languages": _languages,
                    "cover": _cover if _cover and os.path.exists(_cover) else None,
                }
                try:
                    identifiers_list = meta[12] if isinstance(meta[12], (list, tuple)) else []
                except Exception:
                    identifiers_list = []
                identifiers = {}
                for ident in identifiers_list:
                    if isinstance(ident, str) and ":" in ident and ident.strip():
                        key, identifier_value = ident.strip().split(":", 1)
                        identifiers[key] = identifier_value
                if identifiers:
                    metadata_override["identifiers"] = identifiers

            if not acquisition:
                metadata_override.update(self._metadata_from_filename())

            if folder_label_data is not None:
                metadata_override["ingest_folder_labels"] = folder_label_data

            overwrite_validated = False
            self._folder_label_marker_replay = False
            transaction_result = self._import_unless_replacing(
                staged_path,
                staged_identity_path,
                imported_digest,
                source_digest,
                metadata_override,
            )
            known_candidates = None
            if transaction_result and transaction_result.get("status") == "inspect":
                known_candidates = [
                    Path(item["path"]) for item in transaction_result.get("formats", [])
                ]
                transaction_result = None
            try:
                # Folder-label imports defer overwrite inspection until the
                # shared writer lock is held. Same-content imports can then
                # observe the marker from the preceding process and skip the
                # fragile, format-oriented Calibre inspection entirely.
                if known_candidates is not None:
                    candidates = known_candidates
                elif transaction_result is None and folder_label_data is None:
                    candidates = self._current_overwrite_candidates(
                        staged_path,
                        staged_identity_path,
                        imported_digest,
                        source_digest,
                        metadata_override,
                    )
                else:
                    candidates = []
            except (LibraryBusyError, TimeoutError):
                raise
            except Exception as error:
                self._quarantine_or_preserve_source(
                    staged_path,
                    f"Refusing destructive automerge; could not identify formats at risk: {error}",
                )
                return

            # Only an actual same-format match can be destructive. Validate it
            # outside the metadata lock; unrelated new books skip this work.
            if candidates:
                if not self._prepare_destructive_overwrite(
                    staged_path, candidates, text=text
                ):
                    return
                overwrite_validated = True

            while transaction_result is None:
                needs_validation = False
                # Reinspect under the cooperating-writer lock. If a matching
                # format appeared after the unlocked inspection, release the
                # lock and validate before trying again.
                with offline_library_access(), metadata_db_write_lock() as transaction_fd, offline_writer_ownership(transaction_fd):
                    try:
                        candidates = self._current_overwrite_candidates(
                            staged_path,
                            staged_identity_path,
                            imported_digest,
                            source_digest,
                            metadata_override,
                        )
                    except (LibraryBusyError, TimeoutError):
                        raise
                    except Exception as error:
                        self._quarantine_or_preserve_source(
                            staged_path,
                            f"Refusing destructive automerge; could not identify formats at risk: {error}",
                        )
                        return
                    if candidates and not overwrite_validated:
                        needs_validation = True
                    else:
                        if not self._preserve_current_overwrite_candidates(
                            staged_path, candidates
                        ):
                            return
                        recovery_pairs = list(
                            getattr(self, "_overwrite_recovery_pairs", ())
                        )
                        try:
                            transaction_action = (
                                "apply-folder-labels"
                                if self._folder_label_marker_replay
                                else "import"
                            )
                            transaction_result = self._run_calibre_transaction(
                                staged_path,
                                staged_identity_path,
                                imported_digest,
                                source_digest,
                                metadata_override,
                                transaction_action,
                            )
                        except Exception:
                            # A helper can fail after Calibre replaced the format
                            # but before its database transaction committed.  If
                            # the marker is absent, restore the verified old bytes
                            # while the cooperating-writer lock is still held.  A
                            # present marker means the commit won the crash race,
                            # so restoring would corrupt a successful import.
                            try:
                                committed_ids = self._content_marker_book_ids(source_digest)
                            except Exception as marker_error:
                                raise PreserveIngestSourceError(
                                    "Calibre helper failed and commit state could not be "
                                    f"determined; source and recovery retained: {marker_error}"
                                ) from marker_error
                            # An identity marker may predate this folder-label
                            # attempt. It cannot prove that the current helper
                            # transaction applied the newly derived labels.
                            if (committed_ids and not already_imported_ids
                                    and not self._folder_label_marker_replay):
                                transaction_result = {
                                    "status": "already_imported",
                                    "book_ids": committed_ids,
                                }
                            else:
                                if not self._restore_overwritten_formats(recovery_pairs):
                                    raise PreserveIngestSourceError(
                                        "Calibre helper did not commit but previous format "
                                        "could not be restored; source and recovery retained"
                                    )
                                raise
                if not needs_validation:
                    break
                if not self._prepare_destructive_overwrite(
                    staged_path, candidates, text=text
                ):
                    return
                overwrite_validated = True

            if transaction_result.get("status") == "already_imported":
                imported_ids = [int(value) for value in transaction_result.get("book_ids", [])]
                if imported_ids:
                    self.last_added_book_ids = imported_ids
                    self.last_added_book_id = imported_ids[-1]
                if acquisition:
                    self._finish_acquisition(transaction_result)
                print(
                    f"[ingest-processor] Concurrent import already committed; skipping duplicate add: {staged_path.name}",
                    flush=True,
                )
                if not acquisition:
                    self.record_original_filename()
                return

            if transaction_result.get("status") == "kept_existing":
                # Nothing in the library changed: the book that was already
                # there gets no import entry, metadata fetch, e-mail or new
                # "date added", and the file's other format is not attached.
                kept_ids = [int(value) for value in transaction_result.get("book_ids", [])]
                self.last_added_book_ids = kept_ids
                self.last_added_book_id = kept_ids[-1] if kept_ids else None
                self.record_original_filename(added=False)
                self.last_added_book_ids, self.last_added_book_id = [], None
                if folder_label_data is not None:
                    mark_ingest_batch_dirty()
                self._report_not_added(
                    ingest_results.KEPT_EXISTING, kept_ids,
                    f"the library already has this book (book "
                    f"{', '.join(map(str, kept_ids))}), and duplicates are set to "
                    f"\"{self.cwa_settings.get('auto_ingest_automerge')}\"")
                return

            imported_ids = [int(value) for value in transaction_result.get("book_ids", [])]
            if imported_ids:
                self.last_added_book_ids = imported_ids
                self.last_added_book_id = imported_ids[-1]
            elif acquisition:
                raise PreserveIngestSourceError("Acquisition returned no authoritative book IDs")
            else:
                # Never guess which book this was (#2544): the newest row can be a book
                # someone else just edited, and it would receive this import's metadata,
                # cover, path fix, auto-send and timestamp.
                raise PreserveIngestSourceError(
                    f"Calibre reported no book id for {staged_path.name}; refusing to guess "
                    "which book was added, so no post-import step ran and the source is kept"
                )
            if acquisition:
                self._finish_acquisition(transaction_result)
                mark_ingest_batch_dirty()
                if transaction_result.get("disposition") == "imported":
                    self._after_acquisition_import(staged_path, book_path)
                return
            print(f"[ingest-processor] Added {staged_path.stem} to Calibre database", flush=True)
            self.record_original_filename()

            if self.cwa_settings['auto_backup_imports']:
                self.backup(str(staged_path), backup_type="imported")

            self.db.import_add_entry(staged_path.stem,
                                    str(self.cwa_settings["auto_backup_imports"]))

            mark_ingest_batch_dirty()

            # Optional post-import GDrive sync
            gdrive_sync_if_enabled()

            # The file's tags as the admin's clean-up rules want them (#2438),
            # before the fetch adds its own. Only for books this import added:
            # an existing book's tags are the clean-up page's to change.
            self.apply_clean_up_rules(transaction_result.get("added_ids"))

            # Fetch metadata if enabled, for the exact book Calibre reported
            self.fetch_metadata_if_enabled(book_id=self.last_added_book_id)
            self.tag_upload(transaction_result.get("added_ids") or [])

            # Fix paths garbled by calibredb add's ascii_filename() transliteration.
            # Runs after fetch_metadata so any author-name update is already in the DB.
            if self.last_added_book_id is not None:
                self._fix_unicode_path(self.last_added_book_id)

            # A book that still has no cover here has none to be had: metadata
            # fetch has already run and any embedded cover was taken during the
            # import. Design one from its own title and author instead of
            # leaving it as another grey placeholder in the grid.
            for imported_id in (self.last_added_book_ids or
                                ([self.last_added_book_id] if self.last_added_book_id is not None else [])):
                self.generate_missing_cover_if_enabled(imported_id)

            # Trigger auto-send for users who have it enabled
            self.trigger_auto_send_if_enabled(book_id=self.last_added_book_id, book_path=book_path)

            # Generate KOReader sync checksums for the imported book.
            # Gated on is_koreader_sync_enabled() so disabled-sync instances
            # skip the (slow) partial-MD5 work entirely — see PR #94 for the
            # same pattern in cps/helper.py, and fork #219 for the root cause.
            if _is_koreader_sync_enabled():
                self.generate_book_checksums(staged_path.stem, book_id=self.last_added_book_id)

            # Ensure newly imported books have their timestamp set to the current time
            # so they appear at the top of "Recently Added" views.
            # calibredb sets timestamp from EPUB metadata (publication date), which can be
            # years in the past, making new imports invisible in recently-added sorting.
            # Every id from this add, not just the last: one add can report
            # several (see _parse_added_book_ids), and any id left unstamped
            # keeps the publication date calibredb gave it (fork #1331).
            imported_ids = self.last_added_book_ids or (
                [self.last_added_book_id] if self.last_added_book_id is not None else []
            )
            if imported_ids:
                try:
                    with offline_library_access(), metadata_db_write_lock(), sqlite3.connect(self.metadata_db, timeout=30) as con:
                        if not self._register_title_sort_function(con):
                            print("[ingest-processor] INFO: Skipping timestamp adjust (title_sort SQL function unavailable).", flush=True)
                        else:
                            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S+00:00")
                            affected = stamp_books_with_import_time(con, imported_ids, now)
                            print(f"[ingest-processor] INFO: Set timestamp to {now} for {affected} newly imported book(s): {imported_ids}.", flush=True)
                            # Its own failure must not roll back the stamp above,
                            # which shares this connection's transaction.
                            try:
                                resorted = derive_title_sort_for_unsorted_imports(con, imported_ids)
                                if resorted:
                                    print(f"[ingest-processor] INFO: Derived title sort for {resorted} imported book(s) whose embedded sort was the bare title (fork #2219).", flush=True)
                            except sqlite3.Error as e:
                                print(f"[ingest-processor] WARN: Could not derive title sort for imported book(s) {imported_ids}: {e}", flush=True)
                            as_written, ignore_file_sort = self._get_sort_settings()
                            titles_as_written = self._title_sort_regex == ''
                            if as_written or ignore_file_sort or titles_as_written:
                                con.execute("SAVEPOINT library_sort")
                                try:
                                    apply_library_sort_settings(
                                        con, transaction_result.get("added_ids"),
                                        as_written=as_written, ignore_file_sort=ignore_file_sort,
                                        titles_as_written=titles_as_written)
                                except Exception as e:
                                    con.execute("ROLLBACK TO library_sort")
                                    print(f"[ingest-processor] WARN: Could not apply the sort settings to {imported_ids}: {e}", flush=True)
                                con.execute("RELEASE library_sort")
                except Exception as e:
                    print(f"[ingest-processor] WARN: Failed to set timestamp for new book: {e}", flush=True)

            run_duplicate_scan_for_books(self.last_added_book_ids or [self.last_added_book_id])

        except subprocess.CalledProcessError as e:
            message = (
                f"{staged_path.stem} was not able to be added to the Calibre Library; "
                f"Calibre helper exit {e.returncode}: {e.stderr}"
            )
            print(f"[ingest-processor] ERROR: {message}", flush=True)
            raise RetryIngestSourceError(message) from e
        except (PreserveIngestSourceError, RetryIngestSourceError, LibraryBusyError, TimeoutError):
            raise
        except Exception as e:
            print(f"[ingest-processor] ingest-processor ran into the following error:\n{e}", flush=True)
            raise RetryIngestSourceError(str(e)) from e
        finally:
            clear_ingest_batch_active()
            if staged_identity_path != staged_path and staged_identity_path.exists():
                os.remove(staged_identity_path)
            if staged_path.exists():
                os.remove(staged_path)

    def _validate_book_exists(self, book_id: int) -> bool:
        """Check if a book with the given ID exists in the Calibre library"""
        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                row = cur.execute("SELECT id FROM books WHERE id = ?", (book_id,)).fetchone()
                return row is not None
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to validate book_id {book_id}: {e}", flush=True)
            return False

    def add_format_to_book(self, book_id:int, book_path:str) -> None:
        """Attach a new format file to an existing Calibre book using calibredb add_format"""
        source_path = Path(book_path)
        if not source_path.exists() or source_path.stat().st_size == 0:
            print(f"[ingest-processor] ERROR: Source file for add_format is missing or empty, skipping: {book_path}", flush=True)
            _set_aside_as_failed(self, "The file to add is missing or empty")
            return

        # Validate that the book exists before attempting to add format
        if not self._validate_book_exists(book_id):
            print(f"[ingest-processor] ERROR: Book ID {book_id} not found in library, cannot add format: {os.path.basename(book_path)}", flush=True)
            _set_aside_as_failed(self, f"Book {book_id} is not in the library")
            return

        # Stage file for import
        staged_path = Path(self.staging_dir) / source_path.name
        try:
            _copy_file(source_path, staged_path)
        except Exception as e:
            print(f"[ingest-processor] ERROR: Failed to stage file for add_format: {e}", flush=True)
            _set_aside_as_failed(self, f"The file could not be copied for import: {e}")
            return

        try:
            mark_ingest_batch_active()
            wait_for_duplicate_full_scan_to_finish()
            with operation():
                target = library_target(self.library_dir)
                result = subprocess.run(calibredb_command([
                    "calibredb", "add_format", str(book_id), str(staged_path), *target.args
                ], target), env=self.calibre_env, check=True, capture_output=True, text=True, input=target.stdin)
            print(f"[ingest-processor] Added new format for book id {book_id}: {os.path.basename(str(staged_path))}", flush=True)
            mark_ingest_batch_dirty()
            run_duplicate_scan_for_books([book_id])
            if self.cwa_settings['auto_backup_imports']:
                self.backup(str(staged_path), backup_type="imported")
            # Optional post-add-format GDrive sync
            gdrive_sync_if_enabled()
        except subprocess.CalledProcessError as e:
            stderr_output = e.stderr if e.stderr else "No error details available"
            print(f"[ingest-processor] Failed to add format for book id {book_id}: {os.path.basename(str(staged_path))}\nCALIBREDB EXIT/ERROR CODE: {e.returncode}\nError details: {stderr_output}", flush=True)
            self.backup(str(staged_path), backup_type="failed")
            raise RetryIngestSourceError("Calibre did not commit the new format") from e
        except (LibraryBusyError, TimeoutError):
            raise
        except Exception as e:
            print(f"[ingest-processor] Unexpected error while adding format for book id {book_id}: {e}", flush=True)
            raise RetryIngestSourceError(str(e)) from e
        finally:
            clear_ingest_batch_active()
            if staged_path.exists():
                os.remove(staged_path)


    def run_kindle_epub_fixer(self, filepath:str, dest=None) -> None:
        try:
            EPUBFixer().process(input_path=filepath, output_path=dest)
            print(f"[ingest-processor] {os.path.basename(filepath)} successfully processed with the cwa-kindle-epub-fixer!")
        except Exception as e:
            print(f"[ingest-processor] An error occurred while processing {os.path.basename(filepath)} with the kindle-epub-fixer. See the following error:\n{e}")


    def apply_clean_up_rules(self, book_ids) -> None:
        """Run the admin's tag and publisher clean-up rules over books just imported (#2438).

        Best effort: rules that cannot be read must not fail an import.
        """
        book_ids = _distinct_book_ids(book_ids)
        if not book_ids or not _CPS_AVAILABLE:
            return
        try:
            from types import SimpleNamespace
            from cps import helper
            from cps.services.value_map import tidy_new_books
            with offline_library_access(), metadata_db_write_lock(), \
                    sqlite3.connect(self.metadata_db, timeout=30) as con:
                changed = sorted({book_id for field in ("tags", "publishers") for book_id in
                                  tidy_new_books(con, field, book_ids, self.cwa_settings, _ub.session)})
                books = [SimpleNamespace(
                    id=book_id,
                    title=con.execute("SELECT title FROM books WHERE id = ?", (book_id,)).fetchone()[0],
                    authors=[SimpleNamespace(name=name) for (name,) in con.execute(
                        "SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
                        "WHERE l.book = ? ORDER BY l.id", (book_id,))]) for book_id in changed]
            for book in books:
                print(f"[ingest-processor] Applied the clean-up rules to: {book.title}", flush=True)
                # As after a clean-up run or a fetch, the file takes the new values too.
                helper.log_metadata_change(book, {"metadata": True})
        except Exception as e:
            print(f"[ingest-processor] WARN: Could not apply the clean-up rules: {e}", flush=True)

    def fetch_metadata_if_enabled(self, book_title: str | None = None, book_id: int | None = None) -> None:
        """Fetch and apply metadata for newly ingested books if enabled"""
        if not _CPS_AVAILABLE:
            print("[ingest-processor] CPS modules not available, skipping metadata fetch", flush=True)
            return

        if fetch_and_apply_metadata is None:
            print("[ingest-processor] Metadata helper not available, skipping metadata fetch", flush=True)
            return

        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                if book_id is None:
                    # Never the newest book instead (#2544): it can be someone else's.
                    print(f"[ingest-processor] No book id for metadata fetch, skipping: {book_title}", flush=True)
                    return
                cur.execute("SELECT id, title FROM books WHERE id = ?", (int(book_id),))
                result = cur.fetchone()

            if not result:
                print(f"[ingest-processor] Could not find book ID for metadata fetch: {book_title}", flush=True)
                return
                
            book_id = int(result[0])
            actual_title = result[1]

            print(f"[ingest-processor] Attempting to fetch metadata for: {actual_title}", flush=True)

            # Fetch and apply metadata (now admin-controlled only)
            if fetch_and_apply_metadata(book_id):
                self.metadata_fetched_book_id = book_id
                print(f"[ingest-processor] Successfully fetched and applied metadata for: {actual_title}", flush=True)
            else:
                print(f"[ingest-processor] No metadata improvements found for: {actual_title}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error fetching metadata: {e}", flush=True)


    def trigger_auto_send_if_enabled(self, book_title: str | None = None, book_path: str | None = None, book_id: int | None = None) -> None:
        """Trigger auto-send for users who have it enabled"""
        if not _CPS_AVAILABLE:
            print("[ingest-processor] CPS modules not available, skipping auto-send", flush=True)
            return

        if TaskAutoSend is None or WorkerThread is None:
            print("[ingest-processor] Auto-send functionality not available, skipping auto-send", flush=True)
            return

        try:
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()
                if book_id is None:
                    # Never the newest book instead (#2544): it can be someone else's.
                    print(f"[ingest-processor] No book id for auto-send, skipping: {book_title}", flush=True)
                    return
                cur.execute("SELECT id, title FROM books WHERE id = ?", (int(book_id),))
                result = cur.fetchone()

            if not result:
                print(f"[ingest-processor] Could not find book ID for auto-send: {book_title}", flush=True)
                return
                
            book_id = int(result[0])
            actual_title = result[1]

            # Get users with auto-send enabled
            app_db_path = get_app_db_path()
            with sqlite3.connect(app_db_path, timeout=30) as con:
                cur = con.cursor()
                cur.execute("""
                    SELECT id, name, kindle_mail
                    FROM user
                    WHERE auto_send_enabled = 1
                    AND kindle_mail IS NOT NULL
                    AND kindle_mail != ''
                """)
                auto_send_users = cur.fetchall()

            # Subfolder routing: if the file was ingested from a subfolder,
            # only send to the user whose name matches that subfolder.
            target_username = None
            try:
                relative = os.path.relpath(self.filepath, self.ingest_folder)
                parts = relative.split(os.sep)
                if len(parts) > 1:
                    target_username = parts[0]
            except (ValueError, TypeError):
                pass

            if target_username:
                auto_send_users = [
                    u for u in auto_send_users
                    if u[1].lower() == target_username.lower()
                ]
                if not auto_send_users:
                    print(f"[ingest-processor] No CWA user matches subfolder '{target_username}', skipping auto-send", flush=True)
                    return

            if not auto_send_users:
                print(f"[ingest-processor] No users with auto-send enabled found", flush=True)
                return
                
            # Queue or schedule auto-send tasks for each user
            for user_id, username, kindle_mail in auto_send_users:
                try:
                    delay_minutes = self.cwa_settings.get('auto_send_delay_minutes', 5)

                    # Prefer to schedule in the long-lived web process so it shows in UI
                    scheduled_via_api = False
                    try:
                        url = get_internal_api_url("/cwa-internal/schedule-auto-send")
                        payload = {
                            'book_id': int(book_id),
                            'user_id': int(user_id),
                            'delay_minutes': int(delay_minutes) if isinstance(delay_minutes, (int, float, str)) else 5,
                            'username': username,
                            'title': actual_title,
                        }
                        resp = requests.post(
                            url,
                            json=payload,
                            headers=get_internal_api_headers(),
                            timeout=5,
                            verify=False,
                        )
                        if resp.status_code == 200:
                            try:
                                run_at = resp.json().get('run_at', 'soon')
                            except Exception:
                                run_at = 'soon'
                            print(f"[ingest-processor] Scheduled auto-send at {run_at} for '{actual_title}' to user {username} ({kindle_mail}) via web process", flush=True)
                            scheduled_via_api = True
                        else:
                            print(f"[ingest-processor] WARN: Web scheduling returned {resp.status_code}, falling back to immediate queue", flush=True)
                    except Exception as api_err:
                        print(f"[ingest-processor] WARN: Failed to schedule via web API: {api_err}. Falling back to immediate queue.", flush=True)

                    if not scheduled_via_api:
                        # Fallback: queue immediately in this process (task does not sleep)
                        task_message = f"Auto-sending '{actual_title}' to {username}'s eReader(s)"
                        task = TaskAutoSend(task_message, book_id, user_id, delay_minutes)
                        WorkerThread.add(username, task)
                        print(f"[ingest-processor] Queued auto-send immediately for '{actual_title}' to user {username} ({kindle_mail})", flush=True)
                except Exception as e:
                    print(f"[ingest-processor] Error queuing auto-send for user {username}: {e}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error in auto-send trigger: {e}", flush=True)


    def generate_book_checksums_if_enabled(self, book_title: str, book_id: int | None = None) -> None:
        """Run the checksum work only when KOReader sync is on.

        The post-import operation list already states intent this way with
        ``fetch_metadata_if_enabled`` and ``trigger_auto_send_if_enabled``: the
        gate lives with the operation, not at the call site, so a new caller
        cannot forget it. The acquisition import path originally inlined the
        gate as a trailing ``... if _is_koreader_sync_enabled() else None``,
        which is correct but puts the condition after the call -- unreadable in
        a list of lambdas, and invisible to the source pin that exists to prove
        every call site is gated (fork issue #219, PR #94).

        Disabled instances skip the slow partial-MD5 work entirely.
        """
        if not _is_koreader_sync_enabled():
            return
        self.generate_book_checksums(book_title, book_id=book_id)


    def generate_book_checksums(self, book_title: str, book_id: int | None = None) -> None:
        """Generate and store partial MD5 checksums for all formats of a newly imported book

        This creates KOReader-compatible checksums that allow reading progress to sync
        between KOReader devices and Calibre-Web.

        Args:
            book_title: Title of the book (used to find the book in Calibre database)
            book_id: Optional ID of the book (more reliable than title lookup)
        """
        try:
            import sqlite3
            # Use the centralized two-channel writer: binary partial-MD5 plus
            # filename MD5.  New books are imported after the boot backfill,
            # so storing only the binary channel here left KOReader clients in
            # filename matching mode unresolved until the book was downloaded.
            sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
            from cps.progress_syncing.checksums import (
                calculate_and_store_checksum,
                CHECKSUM_VERSION,
            )

            # self.metadata_db, never library_dir + "metadata.db": on a split
            # library __init__ repoints library_dir at book storage, and
            # sqlite3.connect() on that path creates an empty metadata.db
            # there before failing with "no such table: books" (#2371).
            with sqlite3.connect(self.metadata_db, timeout=30) as con:
                cur = con.cursor()

                book_row = None
                if book_id is not None:
                    # Find by ID (preferred)
                    book_row = cur.execute(
                        'SELECT id, path FROM books WHERE id = ?',
                        (book_id,)
                    ).fetchone()

                if not book_row:
                    # Fallback: Find the book ID by title (most recently added if multiple matches)
                    book_row = cur.execute(
                        'SELECT id, path FROM books WHERE title = ? ORDER BY timestamp DESC LIMIT 1',
                        (book_title,)
                    ).fetchone()

                if not book_row:
                    print(f"[ingest-processor] Could not find book '{book_title}' (ID: {book_id}) in database for checksum generation", flush=True)
                    return

                book_id, book_path = book_row

                # Get all formats for this book
                formats = cur.execute(
                    'SELECT format, name FROM data WHERE book = ?',
                    (book_id,)
                ).fetchall()

                if not formats:
                    print(f"[ingest-processor] No formats found for book ID {book_id}", flush=True)
                    return

                print(f"[ingest-processor] Generating KOReader sync checksums v{CHECKSUM_VERSION} for book ID {book_id}...", flush=True)

                for format_ext, format_name in formats:
                    # Construct full file path
                    file_path = os.path.join(self.library_dir, book_path, f"{format_name}.{format_ext.lower()}")

                    if not os.path.exists(file_path):
                        print(f"[ingest-processor] WARN: File not found: {file_path}", flush=True)
                        continue

                    checksum = calculate_and_store_checksum(
                        book_id=book_id,
                        book_format=format_ext.upper(),
                        file_path=file_path,
                        db_connection=con,
                    )

                    if checksum:
                        print(f"[ingest-processor] Generated checksum {checksum} (v{CHECKSUM_VERSION}) for {format_ext.upper()} format", flush=True)
                    else:
                        print(f"[ingest-processor] WARN: Failed to generate checksum for {file_path}", flush=True)

                con.commit()
                print(f"[ingest-processor] Checksum generation complete for book ID {book_id}", flush=True)

        except Exception as e:
            print(f"[ingest-processor] Error generating book checksums: {e}", flush=True)
            # Don't fail the import if checksum generation fails

    def set_library_permissions(self):
        service_user.chown_to_service_user(self.library_dir, "[ingest-processor]", skip_matching=True)


def _truncate_overlong_ingest_name(filepath, max_length=150):
    """Rename an over-long ingest filename to fit, moving its add_format sidecar
    manifest with it so the file<->manifest pairing survives (#690).

    Most filesystems cap a single path component at 255 bytes and the pipeline
    appends suffixes, so a very long name is truncated here. The bug: when the
    book file was renamed for length but its ``<name>.cwa.json`` sidecar was left
    behind, the manifest lookup in main() missed and the upload was imported as a
    NEW book instead of a format on the existing one — the reported duplicate.
    Returns the (possibly unchanged) path.
    """
    directory = os.path.dirname(filepath)
    name, ext = os.path.splitext(os.path.basename(filepath))
    allowed_len = max_length - len(ext)
    if len(name) <= allowed_len:
        return filepath
    new_path = os.path.join(directory, name[:allowed_len] + ext)
    os.rename(filepath, new_path)
    old_manifest = filepath + ".cwa.json"
    if os.path.exists(old_manifest):
        try:
            os.rename(old_manifest, new_path + ".cwa.json")
        except OSError as e:
            print(f"[ingest-processor] WARN: could not move sidecar manifest for "
                  f"renamed file {os.path.basename(new_path)}: {e}", flush=True)
    return new_path


def main(filepath=None):
    """Checks if filepath is a directory. If it is, main will be ran on every file in the given directory
    Inotifywait won't detect files inside folders if the folder was moved rather than copied"""

    if filepath is None:
        if len(sys.argv) < 2:
            print("[ingest-processor] ERROR: No file path provided", flush=True)
            print("[ingest-processor] Usage: python ingest_processor.py <filepath>", flush=True)
            sys.exit(1)
        filepath = sys.argv[1]

    if filepath == "--post-batch-follow-up":
        # Post-batch follow-up triggers the per-batch refresh + duplicate
        # scan that used to happen per-book. Acquire the lock since this
        # may take a moment and shouldn't race with another follow-up.
        _acquire_process_lock_or_exit()
        return run_post_batch_follow_up()

    # Fast-exit path: stale ingest events that target an already-moved
    # or deleted file should skip the lock + heavy startup entirely.
    # CWA #1349 by @navels — prevents polling-fallback / NFS watchers
    # from re-emitting the same path indefinitely.
    if _is_missing_ingest_target(filepath):
        print(f"[ingest-processor] Skipping missing ingest target: {filepath}", flush=True)
        return 0

    # Also for a direct call, such as a manual library refresh, which does not
    # pass the watcher's own check (#2482).
    if not os.path.isdir(filepath):
        owner = owning_folder(filepath)
        if owner:
            print(f"[ingest-processor] Leaving {filepath} alone: it belongs to {owner}, "
                  f"which lies inside the ingest folder", flush=True)
            return 0

    _acquire_process_lock_or_exit()

    nbp = None
    skip_delete = False
    try:
        ##############################################################################################
        # Truncates the filename if it is too long
        MAX_LENGTH = 150
        filename = os.path.basename(filepath)
        name, ext = os.path.splitext(filename)
        allowed_len = MAX_LENGTH - len(ext)

        # Ignore sidecar manifests entirely (handled when the real file is processed)
        if filename.endswith(".cwa.json") or filename.endswith(".cwa.failed.json"):
            print(f"[ingest-processor] Skipping sidecar manifest file: {filename}", flush=True)
            return 0

        # Note: missing-target fast-exit already happened earlier in main()
        # before the lock acquisition. Reaching here means the file
        # existed at function entry; intentionally do NOT re-check.

        filepath = _truncate_overlong_ingest_name(filepath, MAX_LENGTH)
        ###############################################################################################
        if os.path.isdir(filepath) and Path(filepath).exists():
            # print(os.listdir(filepath))
            exit_code = 0
            for filename in os.listdir(filepath):
                f = os.path.join(filepath, filename)
                if Path(f).exists():
                    child_exit = main(f)
                    if child_exit:
                        exit_code = int(child_exit)
            return exit_code

        check_maintenance()
        if not initialize_runtime():
            return 2

        nbp = NewBookProcessor(filepath)

        # If this file is not an ignored temporary, wait briefly for stability to avoid importing a still-growing file
        ext_tmp_check = Path(nbp.filename).suffix.replace('.', '')
        if ext_tmp_check not in nbp.ingest_ignored_formats:
            timeout_minutes = nbp.cwa_settings.get('ingest_timeout_minutes', 15)
            if os.environ.get('CWA_INGEST_READINESS_TIMEOUT_SECONDS') == '0':
                timeout_minutes = 0
            print(f"[ingest-processor] Checking if file is ready (timeout: {timeout_minutes} minutes): {nbp.filename}", flush=True)
            ready = nbp.is_file_in_use()
            if not ready:
                print(f"[ingest-processor] WARN: File did not become ready in time or vanished (after {timeout_minutes} minutes): {nbp.filename}", flush=True)
                skip_delete = True
                # A writer can reopen after PDF preflight. Preserve and queue
                # an existing source instead of marking it successfully done.
                return 2 if Path(filepath).exists() else 0

        # Sidecar manifest handling for explicit actions (e.g., add_format)
        manifest_path = filepath + ".cwa.json"
        nbp.acquisition_required = Path(filepath).name.startswith("cwng-acquisition-")
        try:
            if Path(manifest_path).exists():
                if nbp.acquisition_required and (Path(manifest_path).is_symlink() or Path(manifest_path).stat().st_size > 16384):
                    raise PreserveIngestSourceError("Invalid acquisition manifest file")
                with open(manifest_path, 'r', encoding='utf-8') as mf:
                    manifest = json.load(mf)
                action = manifest.get("action")
                if action == "acquisition_import" or nbp.acquisition_required:
                    nbp.acquisition_required = True
                    nbp._load_acquisition_intent(manifest)
                if action == "import" and not nbp.acquisition_required:
                    original_filename = manifest.get("original_filename")
                    if isinstance(original_filename, str) and original_filename:
                        nbp.original_filename = Path(original_filename).name
                    try:
                        uploader_user_id = int(manifest.get("uploader_user_id"))
                    except (TypeError, ValueError):
                        uploader_user_id = 0
                    if uploader_user_id > 0:
                        nbp.uploader_user_id = uploader_user_id
                        nbp.uploader_was_personal_library = bool(
                            manifest.get("uploader_personal_library", False)
                        )
                    tags = manifest.get("tags")
                    if isinstance(tags, list):
                        nbp.upload_tags = [tag.strip() for tag in tags
                                           if isinstance(tag, str) and tag.strip() and "," not in tag]
                if action == "add_format":
                    success = False
                    try:
                        book_id = int(manifest.get("book_id", -1))
                    except Exception:
                        book_id = -1
                    
                    if book_id > -1:
                        # Validate book exists before attempting add_format
                        if nbp._validate_book_exists(book_id):
                            if is_a_book_format(nbp.input_format):
                                nbp.add_format_to_book(book_id, filepath)
                                success = getattr(nbp, "ingest_result", None) is None
                                if success:
                                    nbp.ingest_result = {"result": ingest_results.FORMAT_ADDED, "book_id": book_id}
                            else:
                                _fail_not_a_book_input(nbp, filepath)
                        else:
                            print(f"[ingest-processor] ERROR: Book ID {book_id} not found in library for {os.path.basename(filepath)}", flush=True)
                            _set_aside_as_failed(nbp, f"Book {book_id} is not in the library")
                    else:
                        print(f"[ingest-processor] ERROR: Invalid book_id in manifest for {os.path.basename(filepath)}", flush=True)
                        _set_aside_as_failed(nbp, "The upload does not say which book it belongs to")
                    
                    # Cleanup manifest: delete on success, preserve on failure for debugging
                    try:
                        if success:
                            os.remove(manifest_path)
                        else:
                            failed_manifest_path = manifest_path.replace(".cwa.json", ".cwa.failed.json")
                            os.rename(manifest_path, failed_manifest_path)
                            print(f"[ingest-processor] Preserved failed manifest: {os.path.basename(failed_manifest_path)}", flush=True)
                    except Exception as e:
                        print(f"[ingest-processor] WARN: Failed to handle manifest cleanup: {e}", flush=True)
                    
                    nbp.set_library_permissions()
                    nbp.delete_current_file()
                    return 0
            if nbp.acquisition_required and not getattr(nbp, "acquisition_intent", None):
                raise PreserveIngestSourceError("Acquisition manifest missing; original retained")
        except (PreserveIngestSourceError, RetryIngestSourceError, LibraryBusyError, TimeoutError, PermissionError):
            raise
        except Exception as e:
            if getattr(nbp, "acquisition_required", False):
                raise PreserveIngestSourceError("Acquisition intent unavailable or invalid; original retained") from None
            print(f"[ingest-processor] Error processing manifest file: {e}", flush=True)
            # Continue with normal processing if manifest handling fails

        # Check if the user has chosen to exclude files of this type from the ingest process
        # Remove . (dot), check is against exclude whitout dot
        ext = Path(nbp.filename).suffix.replace('.', '')
        if ext in nbp.ingest_ignored_formats:
            # Do NOT delete ignored temporary files; they may be renamed shortly (e.g. .uploading -> .epub)
            print(f"[ingest-processor] Skipping ignored/temporary file (no action taken): {nbp.filename}", flush=True)
            skip_delete = True
            return 0

        is_archive = nbp.input_format in ingest_archives.ARCHIVE_FORMATS and not nbp.acquisition_required
        if is_archive and nbp.cwa_settings.get("auto_ingest_unpack_archives"):
            _unpack_archive(nbp, filepath)
        elif is_archive and nbp.input_format not in getattr(nbp, "extra_formats", ()):
            # The watcher can hold on to the setting for a while after it was switched off.
            print(f"[ingest-processor]: Unpacking archives is off, leaving {nbp.filename} where it is", flush=True)
            skip_delete = True
            return 0
        elif nbp.input_format == "acsm":
            try:
                nbp.ingest_acsm()
            except (PreserveIngestSourceError, RetryIngestSourceError,
                    LibraryBusyError, TimeoutError, PermissionError):
                # Preserve the busy exit status used by the service retry timer,
                # alongside the ACSM source/recovery preservation classifications.
                raise
            except Exception:
                # Receipt lookup or unexpected hook/import failures must not
                # delete a potentially consumable ticket in the outer cleanup.
                raise RetryIngestSourceError("ACSM processing incomplete; original retained") from None
        elif nbp.is_target_format: # File can just be imported
            if is_a_book_format(nbp.input_format):
                print(f"\n[ingest-processor]: No conversion needed for {nbp.filename}, importing now...", flush=True)
                nbp.add_book_to_library(filepath)
            else:
                _fail_not_a_book_input(nbp, filepath)
        elif nbp.is_supported_audiobook():
            print(f"\n[ingest-processor]: No conversion needed for {nbp.filename}, is audiobook, importing now...", flush=True)
            nbp.add_book_to_library(filepath, False, Path(nbp.filename).suffix)
        elif not nbp.can_convert and nbp.input_format in getattr(nbp, "extra_formats", ()):
            print(f"\n[ingest-processor]: {nbp.input_format.upper()} is one of your extra file extensions, importing {nbp.filename} unchanged...", flush=True)
            nbp.add_book_to_library(filepath)
        else:
            fulfilment_ticket = not is_a_book_format(nbp.input_format)
            if nbp.can_convert and (nbp.auto_convert_on or fulfilment_ticket): # File can be converted, or must be fulfilled because the original is not a book

                # Tracks whether a conversion was actually run. The ignore-list
                # branch below reports convert_successful=False having already
                # imported the original, so the failure fallback must not treat
                # it as a failed conversion and import a second copy.
                conversion_attempted = False

                if fulfilment_ticket and not nbp.auto_convert_on:
                    print(f"\n[ingest-processor]: {nbp.filename} is an {nbp.input_format.upper()} fulfilment ticket, not a book; running its fulfilment plugin even though CWA Auto-Convert is deactivated...", flush=True)
                elif fulfilment_ticket and nbp.input_format in nbp.convert_ignored_formats:
                    print(f"\n[ingest-processor]: {nbp.filename} is an {nbp.input_format.upper()} fulfilment ticket, not a book; running its fulfilment plugin even though this format is on the Auto-Convert ignore list...", flush=True)

                if nbp.input_format in nbp.convert_ignored_formats and not fulfilment_ticket: # User has specified that this book format should not be converted
                    print(f"\n[ingest-processor]: {nbp.filename} not in target format but user has told CWA not to convert this format so importing the file anyway...", flush=True)
                    nbp.add_book_to_library(filepath)
                    convert_successful = False
                elif _is_heavy_scan(filepath):
                    print(f"\n[ingest-processor]: {nbp.filename} is a scan whose page images are too large to convert in a reasonable time, so it is imported as a PDF.", flush=True)
                    nbp.add_book_to_library(filepath)
                    if getattr(nbp, "ingest_result", None) is None and getattr(nbp, "last_added_book_ids", None):
                        nbp.ingest_result = {
                            "result": ingest_results.IMPORTED_LARGE_SCAN, "book_id": nbp.last_added_book_ids[-1],
                        }
                    convert_successful = False
                elif nbp.target_format == "kepub": # File is not in the convert ignore list and target is kepub, so we start the kepub conversion process
                    # A ticket takes this route too: convert_to_kepub() first fulfils
                    # non-EPUB input to an EPUB, then gives that book to kepubify.
                    conversion_attempted = True
                    convert_successful, converted_filepath = nbp.convert_to_kepub()
                else: # File is not in the convert ignore list and target is not kepub, so we start the regular conversion process
                    conversion_attempted = True
                    convert_successful, converted_filepath = nbp.convert_book()

                if convert_successful: # If previous conversion process was successful, remove tmp files and import into library
                    # The converted package may contain timestamps or other
                    # nondeterministic bytes. Retry identity remains the staged
                    # persistent source that generated it.
                    nbp.add_book_to_library(converted_filepath, identity_path=filepath) # type: ignore

                    # If the original format should be retained, also add it as an additional format
                    if (
                        not getattr(nbp, "acquisition_required", False)
                        and is_a_book_format(nbp.input_format)
                        and nbp.input_format in nbp.convert_retained_formats
                        and nbp.input_format not in nbp.ingest_ignored_formats
                    ):
                        print(f"[ingest-processor]: Retaining original format ({nbp.input_format}) for {nbp.filename}...", flush=True)
                        # Find the book that was just added to get its ID
                        try:
                            # Only the exact id this import added. With none (the import
                            # was skipped or quarantined), the newest book is someone
                            # else's and must not get this file (#2544).
                            target_book_id = nbp.last_added_book_id

                            if target_book_id is not None:
                                if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                                    nbp.add_format_to_book(int(target_book_id), filepath)
                                else:
                                    print(f"[ingest-processor] Original file no longer exists or is empty, cannot retain format: {filepath}", flush=True)
                            else:
                                print(f"[ingest-processor] Could not find book ID to add retained format for: {nbp.filename}", flush=True)
                        except (LibraryBusyError, TimeoutError):
                            raise
                        except Exception as e:
                            print(f"[ingest-processor] Error adding retained format: {e}", flush=True)
                            raise RetryIngestSourceError("Original format was not retained") from e

                elif conversion_attempted and is_rescuable_on_conversion_failure(nbp.input_format): # Conversion failed. Import the original anyway — a failed conversion is no reason to drop the book (#1094)
                    print(f"\n[ingest-processor]: {nbp.filename} could not be converted to {nbp.target_format}, importing the original {nbp.input_format} instead so the book still lands in your library...", flush=True)
                    unconverted_copy = getattr(nbp, "unconverted_copy", None)
                    if unconverted_copy:
                        print(f"[ingest-processor]: The file that failed to convert was also copied to {unconverted_copy} if you want to retry it by hand.", flush=True)
                    nbp.add_book_to_library(filepath)
                    if getattr(nbp, "ingest_result", None) is None and getattr(nbp, "last_added_book_ids", None):
                        nbp.ingest_result = {
                            "result": ingest_results.IMPORTED_UNCONVERTED, "book_id": nbp.last_added_book_ids[-1],
                            "saved_to": unconverted_copy,
                        }

            elif nbp.can_convert and not nbp.auto_convert_on: # Books not in target format but Auto-Converter is off so files are imported anyway
                if is_a_book_format(nbp.input_format):
                    print(f"\n[ingest-processor]: {nbp.filename} not in target format but CWA Auto-Convert is deactivated so importing the file anyway...", flush=True)
                    nbp.add_book_to_library(filepath)
                else:
                    _fail_not_a_book_input(nbp, filepath)
            else:
                if is_a_book_format(nbp.input_format):
                    print(f"[ingest-processor]: Cannot convert {nbp.filepath}. {nbp.input_format} is currently unsupported / is not a known ebook format.", flush=True)
                    _set_aside_as_failed(nbp, _unsupported_reason(nbp.filename))
                else:
                    _fail_not_a_book_input(nbp, filepath)

        if getattr(nbp, "acquisition_required", False) and not getattr(nbp, "acquisition_acknowledged", False):
            raise RetryIngestSourceError("Acquisition import incomplete; original retained")
        if getattr(nbp, "ingest_result", None) is None and getattr(nbp, "last_added_book_ids", None):
            nbp.ingest_result = {"result": ingest_results.IMPORTED, "book_id": nbp.last_added_book_ids[-1]}
        return 0

    except PreserveIngestSourceError as error:
        skip_delete = True
        if nbp:
            nbp.ingest_result = {"result": ingest_results.RETAINED, "detail": error}
        print(f"[ingest-processor] TERMINAL: {error}", flush=True)
        return 3
    except RetryIngestSourceError as error:
        skip_delete = True
        if nbp:
            nbp.ingest_result = {"result": ingest_results.RETRYING, "detail": error}
        print(f"[ingest-processor] RETRY: {error}", flush=True)
        return 1
    except (LibraryBusyError, TimeoutError, PermissionError) as error:
        skip_delete = True
        print(f"[ingest-processor] BUSY: {error}; original retained", flush=True)
        return 2
    except Exception as e:
        skip_delete = True
        if nbp:
            nbp.ingest_result = {"result": ingest_results.RETRYING, "detail": e}
        print(f"[ingest-processor] Unexpected error during processing: {e}", flush=True)
        raise
    finally:
        # Ensure cleanup always happens, even if an exception occurred
        if nbp:
            try:
                nbp.set_library_permissions()
            except Exception as e:
                print(f"[ingest-processor] Error setting library permissions during cleanup: {e}", flush=True)

            _record_ingest_result(nbp)

            try:
                if getattr(nbp, "acquisition_required", False):
                    if not getattr(nbp, "acquisition_acknowledged", False):
                        skip_delete = True
                    else:
                        # Keep capability until source removal succeeds, so a
                        # crash cannot leave an unacknowledgeable retry file.
                        nbp.delete_current_file()
                        if not os.path.exists(nbp.filepath):
                            Path(nbp.filepath + ".cwa.json").unlink(missing_ok=True)
                        skip_delete = True
                if skip_delete:
                    print(f"[ingest-processor] Skipping delete for ignored/temporary file: {nbp.filename}", flush=True)
                else:
                    nbp.delete_current_file()
                    if not os.path.exists(nbp.filepath):
                        # An upload's sidecar is of no use without its file.
                        _remove_completed_import_manifest(nbp.filepath)
            except Exception as e:
                print(f"[ingest-processor] Error deleting current file during cleanup: {e}", flush=True)

            try:
                # Cleanup the temp conversion folder, which now contains the staging dir
                empty_tmp_conversion_dir(nbp.tmp_conversion_dir)
            except Exception as e:
                print(f"[ingest-processor] Error cleaning up temp conversion directory: {e}", flush=True)

            try:
                del nbp # New in Version 2.0.0, should drastically reduce memory usage with large ingests
            except Exception:
                pass  # Ignore errors in cleanup

if __name__ == "__main__":
    sys.exit(main())
