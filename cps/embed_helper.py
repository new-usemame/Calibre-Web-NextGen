# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from uuid import uuid4
import os
import signal
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

try:  # pragma: no cover - selected by the production runtime
    from gevent.threadpool import ThreadPool as _GeventThreadPool
    from gevent.lock import BoundedSemaphore as _GeventBoundedSemaphore
    _HAVE_GEVENT_POOL = True
except ImportError:  # pragma: no cover - unit/minimal environments
    _GeventThreadPool = None
    _GeventBoundedSemaphore = None
    _HAVE_GEVENT_POOL = False

from .file_helper import get_temp_dir
from .services.calibre_db_lock import metadata_db_write_lock
from .subproc_wrapper import process_open
from .calibre_library_target import calibredb_command
from . import logger, config, content_server
from .constants import SUPPORTED_CALIBRE_BINARIES

log = logger.create()

DEFAULT_EMBED_TIMEOUT = 90
_EXPORT_POOL_SIZE = 2
if _HAVE_GEVENT_POOL:
    _EXPORT_POOL = _GeventThreadPool(_EXPORT_POOL_SIZE)
    _EXPORT_SLOTS = _GeventBoundedSemaphore(_EXPORT_POOL_SIZE)
else:
    _EXPORT_POOL = ThreadPoolExecutor(
        max_workers=_EXPORT_POOL_SIZE,
        thread_name_prefix="calibre-export",
    )
    _EXPORT_SLOTS = threading.BoundedSemaphore(_EXPORT_POOL_SIZE)


def _embed_timeout():
    """Seconds to wait for `calibredb export` before killing it.

    Optional override via CWA_EMBED_TIMEOUT; malformed or non-positive
    values fall back to the default rather than crashing a download.
    """
    try:
        timeout = int(os.environ.get("CWA_EMBED_TIMEOUT", DEFAULT_EMBED_TIMEOUT))
    except (TypeError, ValueError):
        return DEFAULT_EMBED_TIMEOUT
    return timeout if timeout > 0 else DEFAULT_EMBED_TIMEOUT


def _remove_export_cover_sidecar(directory, stem, book_format):
    """Delete the unused cover image Calibre writes next to an export.

    Older Calibre builds only embed the current library cover when export
    is allowed to save that sidecar. The download needs the book file, not
    the extra JPEG, so remove it after a successful export. A JPEG book is
    left alone.
    """
    if not directory or not stem:
        return
    fmt = str(book_format).lower()
    if fmt in ("jpg", "jpeg"):
        return
    sidecar = os.path.join(directory, stem + ".jpg")
    book_path = os.path.join(directory, stem + "." + fmt)
    if os.path.abspath(sidecar) == os.path.abspath(book_path):
        return
    try:
        os.remove(sidecar)
    except FileNotFoundError:
        pass
    except OSError as ex:
        log.warning("Could not remove exported cover sidecar %s: %s", sidecar, ex)


def _kill_export_tree(p):
    """Kill a timed-out export and its children (calibre-parallel)."""
    try:
        if os.name == "nt":
            # p.kill() stops only calibredb there. taskkill finds the children
            # through their parent, so it has to run while calibredb is alive.
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=True)
        else:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        # The group is already gone, or taskkill could not do it
        try:
            p.kill()
        except OSError:
            pass
    try:
        p.communicate(timeout=10)
    except Exception:
        pass


def _do_calibre_export_blocking(book_id, book_format):
    """Run and reap one calibre export on an OS worker thread."""
    try:
        tmp_dir = get_temp_dir()
        calibredb_binarypath = get_calibre_binarypath("calibredb")
        temp_file_name = str(uuid4())
        my_env = os.environ.copy()
        # Operator-opt-in: route HOME to /config so any user-installed
        # Calibre plugins under /config/.config/calibre/plugins are picked
        # up during the export. Closes upstream CWA #243.
        from .services import calibre_user_plugins
        calibre_user_plugins.apply_to_env(my_env)
        if config.config_calibre_split:
            my_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(config.config_calibre_dir, "metadata.db")
        library_path = config.get_book_path()
        embed_timeout = _embed_timeout()
        # Calibre takes an exclusive library lock even for export. Coordinate
        # with other exports and ingest/metadata writers, on this OS worker so
        # waiting never parks the request hub.
        with metadata_db_write_lock(timeout=embed_timeout):
            target = content_server.library_target()
            library_args = target.args or ['--with-library', library_path]
            # Older Calibre builds skip embedding the library cover when
            # export is told not to save the cover sidecar, so OPDS downloads
            # keep the previous image. Allow the sidecar and delete it after
            # a successful export.
            opf_command = ([calibredb_binarypath, 'export', '--dont-write-opf']
                           + library_args
                           + ['--to-dir', tmp_dir, '--formats', book_format, "--template", "{}".format(temp_file_name),
                              str(book_id)])
            p = process_open(calibredb_command(opf_command, target), env=my_env, stdin_payload=target.stdin)
            try:
                _, err = p.communicate(timeout=embed_timeout)
            except subprocess.TimeoutExpired:
                _kill_export_tree(p)
                log.error('Metadata embed timed out after %ss for book %s (%s); '
                          'falling back to the original file without embedded metadata',
                          embed_timeout, book_id, book_format)
                return None, None
        if err:
            log.error('Metadata embedder encountered an error: %s', err)
        if getattr(p, "returncode", 0):
            log.warning('Metadata export failed for book %s (%s); using original file',
                        book_id, book_format)
            return None, None

        # calibredb export with --template may create either:
        # 1. A subdirectory with the template name containing the file
        # 2. A file directly with a modified name

        # First check if a subdirectory was created
        export_dir = os.path.join(tmp_dir, temp_file_name)
        if os.path.isdir(export_dir):
            # Look for the book file with the specified format
            for filename in os.listdir(export_dir):
                if filename.lower().endswith('.' + book_format.lower()):
                    # Found the exported file - return the directory and the filename without extension
                    actual_filename = os.path.splitext(filename)[0]
                    _remove_export_cover_sidecar(export_dir, actual_filename, book_format)
                    return export_dir, actual_filename

            log.warning(f'No {book_format} file found in export directory: {export_dir}')
        else:
            # No subdirectory - look for files directly in tmp_dir
            # STRICT CHECK: Only look for the file we requested
            expected_filename = temp_file_name + '.' + book_format.lower()
            for filename in os.listdir(tmp_dir):
                if filename.lower() == expected_filename.lower():
                    actual_filename = os.path.splitext(filename)[0]
                    _remove_export_cover_sidecar(tmp_dir, actual_filename, book_format)
                    return tmp_dir, actual_filename

            log.warning(f'No file named {expected_filename} found in {tmp_dir}')

        # Never advertise a path Calibre did not create. Callers use this
        # failure value to deliver the original instead of returning a 404.
        return None, None
    except (OSError, RuntimeError) as ex:
        # ToDo real error handling
        log.error_or_exception(ex)
        return None, None


def do_calibre_export(book_id, book_format):
    """Export metadata without blocking the production gevent hub.

    The acquisition request remains synchronous for UI, OPDS, and Kobo
    clients, while ``ThreadPool.apply`` yields its calling greenlet so health
    checks and unrelated requests continue to run during a slow Calibre
    metadata rewrite.

    ``(None, None)`` means "deliver the stored file". That is always the answer
    for a PDF: Calibre rewrites the whole document to add a title and author,
    and has turned 3 MB into 81 MB doing it (#3288).
    """
    if book_format.lower() == "pdf":
        return None, None
    if not _EXPORT_SLOTS.acquire(blocking=False):
        log.warning(
            "Metadata embed capacity reached for book %s (%s); "
            "falling back to the original file",
            book_id,
            book_format,
        )
        return None, None
    try:
        if _HAVE_GEVENT_POOL:
            return _EXPORT_POOL.apply(
                _do_calibre_export_blocking,
                args=(book_id, book_format),
            )
        return _EXPORT_POOL.submit(
            _do_calibre_export_blocking,
            book_id,
            book_format,
        ).result()
    finally:
        _EXPORT_SLOTS.release()


def get_calibre_binarypath(binary):
    binariesdir = config.config_binariesdir
    if binariesdir:
        try:
            return os.path.join(binariesdir, SUPPORTED_CALIBRE_BINARIES[binary])
        except KeyError as ex:
            log.error("Binary not supported by Calibre-Web NextGen: %s", SUPPORTED_CALIBRE_BINARIES[binary])
            pass
    return ""
