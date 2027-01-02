# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import argparse
import atexit
import json
import os
import re
import shutil
import sqlite3
import subprocess
from calibre_library_target import library_target, calibredb_command, operation, offline_library_access
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
import unicodedata

# s6 launches this as `python3 <app>/scripts/cover_enforcer.py` with an empty PYTHONPATH,
# so sys.path[0] is scripts/ and the project root that owns the `cps` package is not on
# the path at all. Put it there before the first cps import, not after: an import that
# runs earlier in the module body raises ModuleNotFoundError no matter what follows it.
import app_paths

app_paths.ensure_app_root_on_sys_path()

try:
    from cps import constants
    _CHANGE_LOGS_DIR = constants.CWA_METADATA_CHANGE_LOGS_DIR
    _METADATA_TEMP_DIR = constants.CWA_METADATA_TEMP_DIR
except Exception:
    # cps is the single source for these paths, but this module also has to survive an
    # environment where the Flask stack it drags in is not importable -- that is what the
    # inline sanitizer fallback below exists for, and hard-failing here would take it out.
    # Resolve through the same two knobs, in the same order, as cps/constants.py.
    _config_root = str(app_paths.config_dir())
    _CHANGE_LOGS_DIR = os.environ.get(
        "CWA_METADATA_CHANGE_LOGS_DIR", os.path.join(_config_root, "metadata_change_logs"))
    _METADATA_TEMP_DIR = os.environ.get(
        "CWA_METADATA_TEMP_DIR", os.path.join(_config_root, "metadata_temp"))

from cwa_db import CWA_DB
from library_copy import copy_file
try:
    from cps.utils.filename_sanitizer import get_valid_filename_shared
except ModuleNotFoundError:
    # Retained as defence for any caller that reaches this module some other way.
    this_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(os.path.join(this_dir, '..'))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    try:
        from cps.utils.filename_sanitizer import get_valid_filename_shared  # type: ignore
    except Exception:
        # Inline fallback: minimal mirror of CW behavior used only if import fails
        import re as _re
        try:
            import unidecode as _unidecode  # type: ignore
        except Exception:
            _unidecode = None

        _ZW_TRIM_RE = _re.compile(r"(^[\s\u200B-\u200D\ufeff]+)|([\s\u200B-\u200D\ufeff]+$)")

        def _strip_ws(text: str) -> str:
            return _ZW_TRIM_RE.sub("", text)

        def get_valid_filename_shared(value: str,
                                       replace_whitespace: bool = True,
                                       chars: int = 128,
                                       unicode_filename: bool = False) -> str:
            if not isinstance(value, str):
                value = str(value) if value is not None else ""
            if value[-1:] == '.':
                value = value[:-1] + '_'
            value = value.replace("/", "_").replace(":", "_").strip('\0')
            if unicode_filename and _unidecode is not None:
                value = _unidecode.unidecode(value)
            if replace_whitespace:
                value = _re.sub(r'[*+:\\\"/<>?]+', '_', value, flags=_re.U)
                value = _re.sub(r'[|]+', ',', value, flags=_re.U)
            value = _strip_ws(value.encode('utf-8')[:chars].decode('utf-8', errors='ignore'))
            if not value:
                raise ValueError("Filename cannot be empty")
            return value
try:
    from unidecode import unidecode  # transliteration used when unicode-filename mode is on
except Exception:
    unidecode = None

# Global Variables
dirs_json = str(app_paths.dirs_json())
change_logs_dir = _CHANGE_LOGS_DIR
metadata_temp_dir = _METADATA_TEMP_DIR

_KEPUB_SERIES_META_NAMES = {"calibre:series", "calibre:series_index"}
_KEPUB_SERIES_REFINEMENT_PROPERTIES = {"collection-type", "group-position"}


def _local_name(element):
    tag = element.tag
    if not isinstance(tag, str):
        return None
    return tag.rsplit('}', 1)[-1]


def _series_meta_name(element):
    if _local_name(element) != 'meta':
        return None
    return element.get('name') or element.get('property')


def _strip_kepub_series_metadata(path):
    """Remove residual series metadata from one staged KEPUB."""
    from cps.services.kepub_package_normalizer import rewrite_package_document

    def strip_series(package):
        metas = [
            element for element in package.iter()
            if _local_name(element) == 'meta'
        ]
        collection_ids = {
            element.get('id')
            for element in metas
            if element.get('property') == 'belongs-to-collection'
            and element.get('id')
        }
        series_collection_ids = {
            element.get('refines', '').removeprefix('#')
            for element in metas
            if element.get('property') == 'collection-type'
            and ''.join(element.itertext()).strip().lower() == 'series'
            and element.get('refines', '').startswith('#')
        } & collection_ids

        removed = 0
        for parent in package.iter():
            for child in list(parent):
                property_name = child.get('property') if _local_name(child) == 'meta' else None
                refined_id = child.get('refines', '').removeprefix('#') if property_name else ''
                remove_epub3_collection = (
                    property_name == 'belongs-to-collection'
                    and child.get('id') in series_collection_ids
                )
                remove_epub3_refinement = (
                    property_name in _KEPUB_SERIES_REFINEMENT_PROPERTIES
                    and refined_id in series_collection_ids
                )
                if (
                    _series_meta_name(child) in _KEPUB_SERIES_META_NAMES
                    or remove_epub3_collection
                    or remove_epub3_refinement
                ):
                    parent.remove(child)
                    removed += 1
        return bool(removed)

    result = rewrite_package_document(path, strip_series)
    if result is None:
        raise ValueError("package-document rewrite failed")
    return result


def _lock_path() -> str:
    # Resolved per call, not once at import: the tempdir is what tests redirect.
    return os.path.join(tempfile.gettempdir(), 'cover_enforcer.lock')


def _pid_is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Running under another user, so it exists. Treat it as a live holder.
        return True
    return True


def _lock_owner(path: str):
    """The pid recorded in the lock, or None if it predates this format."""
    try:
        with open(path) as handle:
            recorded = handle.read().strip()
    except FileNotFoundError:
        return None
    return int(recorded) if recorded.isdigit() else None


def removeLock():
    # Tolerant on purpose: cwa-init sweeps /tmp/*.lock at container start, so the
    # file can legitimately be gone by the time atexit runs.
    try:
        os.remove(_lock_path())
    except FileNotFoundError:
        pass


def _acquire_lock_or_exit():
    """Take the single-instance lock, reclaiming one left behind by a killed run.

    The lock is released through atexit, which does not run on SIGKILL, so a
    killed enforcer used to block every later run until something removed the
    file by hand. Recording the owning pid lets a later run tell "already
    running" apart from "died holding the lock".

    The pid is written to a temp file and hard-linked into place, so the lock
    never exists in a readable-but-empty state for another run to misjudge.
    """
    path = _lock_path()
    staging = f"{path}.{os.getpid()}"

    for _ in range(2):
        with open(staging, 'w') as handle:
            handle.write(str(os.getpid()))
        try:
            os.link(staging, path)
        except FileExistsError:
            owner = _lock_owner(path)
            if owner is None or not _pid_is_alive(owner):
                # A lock from before this format, or one whose holder is gone.
                print(f"[cover-metadata-enforcer]: reclaiming a stale lock left by {owner or 'an earlier run'}")
                try:
                    os.remove(path)
                except FileNotFoundError:
                    pass
                except PermissionError:
                    # Left by a run as another user (a manual root run, in sticky
                    # /tmp); this user cannot reclaim it. cwa-init clears it at start.
                    print(f"[cover-metadata-enforcer]: CANCELLING... a stale lock at {path} belongs to another user and cannot be removed; restart the container to clear it")
                    sys.exit(2)
                continue
            print("[cover-metadata-enforcer]: CANCELLING... cover-metadata-enforcer was initiated but is already running")
            sys.exit(2)
        else:
            atexit.register(removeLock)
            return
        finally:
            try:
                os.remove(staging)
            except FileNotFoundError:
                pass

    # Another run won the reclaim; it holds the lock, so this one still stands down.
    print("[cover-metadata-enforcer]: CANCELLING... cover-metadata-enforcer was initiated but is already running")
    sys.exit(2)


class Book:
    def __init__(self, book_dir: str, file_path: str):
        self.written = True  # False once its file kept the old metadata
        self.book_dir: str = book_dir
        self.file_path: str = file_path

        self.calibre_library = self.get_calibre_library()

        self.file_format: str = Path(file_path).suffix.replace('.', '')
        self.timestamp: str = self.get_time()
        self.book_id: str = (list(re.findall(r"\(\d*\)", book_dir))[-1])[1:-1]
        self.book_title, self.author_name, self.title_author = self.get_title_and_author()

        # Calibre subprocess environment. Operator-opt-in plugin loading
        # (CWA_CALIBRE_USER_PLUGINS=true) routes HOME to /config so any
        # third-party plugin .zip files in /config/.config/calibre/plugins
        # are picked up by the embedded Calibre process. Closes upstream
        # CWA #243.
        self.calibre_env = os.environ.copy()
        try:
            app_paths.ensure_app_root_on_sys_path()
            from cps.services import calibre_user_plugins
            calibre_user_plugins.apply_to_env(self.calibre_env)
        except ImportError:
            pass
        # Gets split library info from app.db and sets library dir to the split dir if split library is enabled
        self.split_library = self.get_split_library()
        if self.split_library:
            self.calibre_library = self.split_library["split_path"]
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(self.split_library["db_path"], "metadata.db")

        self.cover_path = book_dir + '/cover.jpg'
        self.old_metadata_path = book_dir + '/metadata.opf'
        self.new_metadata_path = self.get_new_metadata_path()

        self.log_info = None


    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        con = sqlite3.connect(str(app_paths.app_db_path()), timeout=60)
        cur = con.cursor()
        split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

        if split_library:
            split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
            db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
            con.close()
            return {
                "split_path": split_path,
                "db_path": db_path
            }
        else:
            con.close()
            return None

    def get_calibre_library(self) -> str:
        """Gets Calibre-Library location from dirs.json"""
        return app_paths.calibre_library_dir(dirs_json) # Returns without / on the end


    def get_time(self) -> str:
        now = datetime.now()
        return now.strftime('%Y-%m-%d %H:%M:%S')


    def get_title_and_author(self) -> tuple[str, str, str]:
        title_author = self.file_path.split('/')[-1].split(f'.{self.file_format}')[0]
        book_title = title_author.split(f" - {title_author.split(' - ')[-1]}")[0]
        author_name = title_author.split(' - ')[-1]

        return book_title, author_name, title_author


    def get_new_metadata_path(self) -> str:
        """Uses the export function of the calibredb utility to export any new metadata for the given book to metadata_temp, and returns the path to the new metadata.opf"""
        # Add retry logic with exponential backoff to handle database locks
        max_retries = 3
        export_dir = None
        for attempt in range(max_retries):
            try:
                # Add small delay before first attempt to allow other operations to complete
                if attempt > 0:
                    delay = 2 ** attempt  # Exponential backoff: 2s, 4s
                    print(f"[cover-metadata-enforcer] Retrying calibredb export (attempt {attempt + 1}/{max_retries}) after {delay}s delay...", flush=True)
                    time.sleep(delay)
                else:
                    # Small initial delay to ensure database writes are flushed
                    time.sleep(0.5)
                
                # metadata_temp_dir now lives under /config (#995), which is user-mounted:
                # on a bind mount it can be absent however carefully the image seeds it.
                # Creating it here costs nothing and keeps the export from failing on a
                # fresh volume.
                os.makedirs(metadata_temp_dir, exist_ok=True)
                # Export into a directory of this run's own. The .opf is found by
                # walking the export, so anything already in metadata_temp -- a
                # root-owned export from a killed root run, which the app user
                # cannot clean up (#2518) -- could otherwise be embedded instead.
                # empty_metadata_temp removes it with the rest after the pass.
                if export_dir is None:
                    export_dir = tempfile.mkdtemp(prefix=f"export-{self.book_id}-", dir=metadata_temp_dir)
                with operation(timeout=60):
                    target = library_target(self.calibre_library)
                    result = subprocess.run(
                        # The default export name contains the title and every author,
                        # which can exceed the filesystem's filename limit (#3501).
                        # Only the exported .opf is needed, and it is found by extension.
                        calibredb_command(["calibredb", "export", "--to-dir", export_dir, "--template", "{id}", self.book_id] + target.args, target),
                        env=self.calibre_env, check=False, capture_output=True, text=True, timeout=60,
                        input=target.stdin
                    )

                if result.returncode == 0:
                    temp_files = [os.path.join(dirpath,f) for (dirpath, dirnames, filenames) in os.walk(export_dir) for f in filenames]
                    opf_files = [f for f in temp_files if f.endswith('.opf')]
                    if opf_files:
                        return opf_files[0]
                    else:
                        raise FileNotFoundError("No .opf file found after calibredb export")
                else:
                    if attempt < max_retries - 1 and "database is locked" in result.stderr.lower():
                        continue  # Retry on database lock
                    else:
                        raise subprocess.CalledProcessError(result.returncode, result.args, result.stdout, result.stderr)
            except subprocess.TimeoutExpired:
                if attempt < max_retries - 1:
                    continue
                else:
                    raise
        
        # If all retries failed
        raise RuntimeError(f"Failed to export metadata for book {self.book_id} after {max_retries} attempts")


    def export_as_dict(self) -> dict[str,str | None]:
        return {
            "book_dir":self.book_dir,
            "file_path":self.file_path,
            "calibre_library":self.calibre_library,
            "file_format":self.file_format,
            "timestamp":self.timestamp,
            "book_id":self.book_id,
            "book_title":self.book_title,
            "author_name":self.author_name,
            "title_author":self.title_author,
            "cover_path":self.cover_path,
            "old_metadata_path":self.old_metadata_path,
            "new_metadata_path":self.new_metadata_path,
            "log_info":self.log_info
        }


class Enforcer:
    def __init__(self, args):
        self.db = CWA_DB()
        self.cwa_settings = self.db.cwa_settings
        self.enforcer_on = self.cwa_settings["auto_metadata_enforcement"]
        # kepub is enforced too (fork #1372) — Kobo sync serves the .kepub, so
        # leaving it out meant metadata edits reached the .epub and metadata.db
        # but never the file the reader actually opens. Note "book.kepub" does
        # not end with ".epub", so it needs its own entry here.
        self.supported_formats = ["epub", "azw3", "kepub"]

        self.args = args
        self.calibre_library = self.get_calibre_library()

        self.illegal_characters = ["<", ">", ":", '"', "/", "\\", "|", "?", "*"]

        # Calibre subprocess environment. Operator-opt-in plugin loading
        # (CWA_CALIBRE_USER_PLUGINS=true) routes HOME to /config so any
        # third-party plugin .zip files in /config/.config/calibre/plugins
        # are picked up by the embedded Calibre process. Closes upstream
        # CWA #243.
        self.calibre_env = os.environ.copy()
        try:
            app_paths.ensure_app_root_on_sys_path()
            from cps.services import calibre_user_plugins
            calibre_user_plugins.apply_to_env(self.calibre_env)
        except ImportError:
            pass
        # Gets split library info from app.db and sets library dir to the split dir if split library is enabled
        self.split_library = self.get_split_library()
        if self.split_library:
            self.calibre_library = self.split_library["split_path"]
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(self.split_library["db_path"], "metadata.db")

        # Read Calibre-Web setting: config_unicode_filename (True -> transliterate non-English in filenames)
        try:
            with sqlite3.connect(str(app_paths.app_db_path()), timeout=60) as con:
                cur = con.cursor()
                self.unicode_filename = bool(cur.execute('SELECT config_unicode_filename FROM settings;').fetchone()[0])
        except Exception:
            self.unicode_filename = False

    def supported_formats_label(self) -> str:
        """Render supported_formats for humans, e.g. 'EPUB, AZW3 & KEPUB'.

        The messages telling a user which formats get in-file enforcement are
        built from the list itself rather than restating it. Three of them still
        read 'EPUB and AZW3' once kepub was added (fork #1372), so the enforcer
        was naming a format it had just started supporting as unsupported.
        """
        names = [fmt.upper() for fmt in self.supported_formats]
        if not names:
            return "no"
        if len(names) == 1:
            return names[0]
        return f"{', '.join(names[:-1])} & {names[-1]}"

    def _ascii_transliterate(self, s: str) -> str:
        """Transliterate non-English characters to ASCII when configured.
        Prefer unidecode if available; otherwise use NFKD normalization and drop diacritics."""
        if not s:
            return s
        if unidecode is not None:
            return unidecode(s)
        # Fallback transliteration
        return unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')


    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        con = sqlite3.connect(str(app_paths.app_db_path()), timeout=60)
        cur = con.cursor()
        split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

        if split_library:
            split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
            db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
            con.close()
            return {
                "split_path": split_path,
                "db_path": db_path
            }
        else:
            con.close()
            return None


    def get_calibre_library(self) -> str:
        return app_paths.calibre_library_dir(dirs_json) # Returns without / on the end


    def _restat_format_size_after_modification(self, book_id: str, file_format: str, file_path: str) -> None:
        """Re-stat data.uncompressed_size after rewriting a format in place (#1711).

        cps/kobo.py advertises this column to a paired device verbatim as
        ``"Size"``, and the device stores it (``content.___FileSize``). Rewriting
        the file with ebook-polish or ebook-meta changes the byte count, so
        leaving the column alone advertises a size the server will not serve.
        Measured on a live library: 8 of 435 format rows stale, and the three
        stale KEPUB rows were exactly the three books enforced in one pass.

        The two other in-place writers already do this --
        kepub_package_repair.py sets it from os.path.getsize, and
        editbooks._refresh_format_sizes re-stats every format inside the same
        commit boundary. The enforcer was the one that did not.

        Best-effort: a failure here must not fail an enforcement pass that has
        already written the file correctly.
        """
        try:
            size = os.path.getsize(file_path)
        except OSError as e:
            print(f"[cover-metadata-enforcer] Warning: could not stat {file_path} "
                  f"to refresh its size: {e}", flush=True)
            return
        try:
            metadb_path = os.path.join(
                (self.split_library or {}).get("db_path", self.calibre_library),
                "metadata.db"
            )
            con = sqlite3.connect(metadb_path, timeout=60)
            try:
                cur = con.execute(
                    "UPDATE data SET uncompressed_size=? WHERE book=? AND format=?",
                    (size, int(book_id), file_format.upper()),
                )
                con.commit()
                if cur.rowcount:
                    print(f"[cover-metadata-enforcer] Refreshed size for book {book_id} "
                          f"format {file_format.upper()} -> {size} bytes", flush=True)
            finally:
                con.close()
        except Exception as e:
            print(f"[cover-metadata-enforcer] Warning: Failed to refresh format size "
                  f"for book {book_id}: {e}", flush=True)

    def _recalculate_checksum_after_modification(self, book_id: str, file_format: str, file_path: str) -> None:
        """Calculate and store new checksum after modifying a book file."""
        try:
            # Import the checksum calculation function
            import sys
            project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
            if project_root not in sys.path:
                sys.path.insert(0, project_root)

            # Skip entirely when KOReader sync is disabled — matches PR #94's
            # gating in cps/helper.py. See fork #219 for the root cause.
            try:
                from cps.progress_syncing.settings import is_koreader_sync_enabled
                if not is_koreader_sync_enabled():
                    return
            except Exception:
                # Fail closed: if the flag can't be read, don't risk writes.
                return

            from cps.progress_syncing.checksums.manager import file_checksums, store_checksum, CHECKSUM_VERSION

            # Calculate new checksum
            checksum, fingerprint = file_checksums(file_path, file_format)
            if not checksum:
                print(f"[cover-metadata-enforcer] Warning: Failed to calculate checksum for {file_path}", flush=True)
                return

            # Store in database using centralized manager function
            metadb_path = os.path.join(
                (self.split_library or {}).get("db_path", self.calibre_library),
                "metadata.db"
            )

            con = sqlite3.connect(metadb_path, timeout=60)

            try:
                success = store_checksum(
                    book_id=int(book_id),
                    book_format=file_format.upper(),
                    checksum=checksum,
                    version=CHECKSUM_VERSION,
                    text_fingerprint=fingerprint,
                    db_connection=con
                )

                if success:
                    print(f"[cover-metadata-enforcer] Stored checksum {checksum[:8]}... for book {book_id} format {file_format} ({CHECKSUM_VERSION})", flush=True)
                else:
                    print(f"[cover-metadata-enforcer] Warning: Failed to store checksum for book {book_id}", flush=True)
            finally:
                con.close()
        except Exception as e:
            print(f"[cover-metadata-enforcer] Warning: Failed to recalculate checksum: {e}", flush=True)
            import traceback
            print(traceback.format_exc(), flush=True)


    def read_log(self, auto=True, log_path: str = "None") -> dict:
        """Reads pertinent information from the given log file, adds the book_id from the log name and returns the info as a dict.
        Returns None if the file doesn't exist after retries (handles race conditions)."""
        if auto:
            file_path = f'{change_logs_dir}/{self.args.log}'
            book_id = (self.args.log.split('-')[1]).split('.')[0]
            timestamp_raw = self.args.log.split('-')[0]
        else:
            file_path = log_path
            log_name = os.path.basename(log_path)
            book_id = (log_name.split('-')[1]).split('.')[0]
            timestamp_raw = log_name.split('-')[0]
        
        try:
            timestamp = datetime.strptime(timestamp_raw, '%Y%m%d%H%M%S')
        except ValueError as e:
            print(f"[cover-metadata-enforcer] ERROR: Invalid timestamp format in log filename: {e}", flush=True)
            return None

        # Retry logic to handle race conditions where file is detected but not yet fully written
        max_retries = 3
        retry_delay = 0.5  # seconds
        
        for attempt in range(max_retries):
            try:
                # Check if file exists first
                if not os.path.exists(file_path):
                    if attempt < max_retries - 1:
                        time.sleep(retry_delay)
                        continue
                    else:
                        # Benign: the change log was already consumed by an
                        # earlier enforcement pass (the detector debounces
                        # bursts, but a late duplicate can still slip through on
                        # some filesystems). One calm INFO line, no alarm, no
                        # second "Skipping" line — see fork #802.
                        print(f"[cover-metadata-enforcer] INFO: Change log '{os.path.basename(file_path)}' "
                              f"already processed; nothing to do.", flush=True)
                        return None
                
                # Try to read the file
                with open(file_path, 'r', encoding='utf-8') as f:
                    log_info = json.load(f)
                
                log_info['book_id'] = book_id
                log_info['timestamp'] = timestamp.strftime('%Y-%m-%d %H:%M:%S')
                return log_info
                
            except FileNotFoundError:
                if attempt < max_retries - 1:
                    time.sleep(retry_delay)
                    continue
                else:
                    # Benign already-consumed case (see the os.path.exists branch
                    # above and fork #802): a single calm INFO line.
                    print(f"[cover-metadata-enforcer] INFO: Change log '{os.path.basename(file_path)}' "
                          f"already processed; nothing to do.", flush=True)
                    return None
            except json.JSONDecodeError as e:
                if attempt < max_retries - 1:
                    # File might still be being written
                    time.sleep(retry_delay)
                    continue
                else:
                    print(f"[cover-metadata-enforcer] ERROR: Failed to parse log file '{os.path.basename(file_path)}': {e}", flush=True)
                    return None
            except Exception as e:
                print(f"[cover-metadata-enforcer] ERROR: Unexpected error reading log file '{os.path.basename(file_path)}': {e}", flush=True)
                return None
        
        return None


    def get_book_dir_from_log(self, log_info: dict) -> str:
        """Resolve the on-disk book directory prioritizing ones that contain supported files.
        Order of preference: DB path -> any (id)-suffix dirs -> reconstructed ASCII/raw (based on config).
        Within each, prefer the one that actually contains a supported format (self.supported_formats). When config_unicode_filename is True,
        prefer the ASCII path over a diacritic sibling if both exist."""
        book_id = str(log_info['book_id']).strip()

        candidate_dirs: list[str] = []

        # 1) DB-based resolution (split-library aware)
        try:
            metadb_path = os.path.join(
                (self.split_library or {}).get("db_path", self.calibre_library),
                "metadata.db",
            )
            con = sqlite3.connect(metadb_path, timeout=60)
            try:
                cur = con.cursor()
                row = cur.execute('SELECT path FROM books WHERE id = ?', (book_id,)).fetchone()
            finally:
                con.close()
            if row and row[0]:
                resolved = os.path.join(self.calibre_library, row[0])
                resolved = resolved if resolved.endswith(os.sep) else resolved + os.sep
                if os.path.isdir(resolved):
                    candidate_dirs.append(resolved)
                    if self.args and getattr(self.args, 'verbose', False):
                        print(f"[cover-metadata-enforcer] Candidate from DB: {resolved}", flush=True)
        except Exception as e:
            if self.args and getattr(self.args, 'verbose', False):
                print(f"[cover-metadata-enforcer] WARN: DB lookup failed for id={book_id}: {e}", flush=True)

        # 2) All directories that end with (book_id)
        target_suffix = f"({book_id})"
        try:
            for dirpath, dirnames, _ in os.walk(self.calibre_library):
                for d in dirnames:
                    if d.endswith(target_suffix):
                        p = os.path.join(dirpath, d)
                        p = p if p.endswith(os.sep) else p + os.sep
                        if os.path.isdir(p):
                            candidate_dirs.append(p)
            if self.args and getattr(self.args, 'verbose', False):
                if candidate_dirs:
                    print(f"[cover-metadata-enforcer] Found {len(candidate_dirs)} candidate(s) including DB/ID-search", flush=True)
        except Exception:
            pass

        # 3) Reconstruct from log names using EXACT CW sanitization
        raw_title = str(log_info.get('title', '')).strip()
        # CW uses only the first author to build the folder
        raw_author_full = str(log_info.get('authors', '')).strip().replace(' & ', ', ')
        raw_author = raw_author_full.split(', ')[0] if ', ' in raw_author_full else raw_author_full

        # Build both transliterated and non-transliterated variants using shared sanitizer
        # Guard against empty/invalid values to avoid crashing on fresh/partial metadata
        try:
            title_ascii = get_valid_filename_shared(raw_title, chars=96, unicode_filename=True)
        except Exception:
            # Fallback: minimal safe title using book id
            title_ascii = f"book_{book_id}"
        try:
            author_ascii = get_valid_filename_shared(raw_author, chars=96, unicode_filename=True)
        except Exception:
            author_ascii = "Unknown Author"
        try:
            title_raw = get_valid_filename_shared(raw_title, chars=96, unicode_filename=False)
        except Exception:
            title_raw = f"book_{book_id}"
        try:
            author_raw = get_valid_filename_shared(raw_author, chars=96, unicode_filename=False)
        except Exception:
            author_raw = "Unknown Author"

        reconstructed_ascii = os.path.join(self.calibre_library, author_ascii, f"{title_ascii} ({book_id})")
        reconstructed_raw = os.path.join(self.calibre_library, author_raw, f"{title_raw} ({book_id})")
        # Prefer ASCII first when config demands transliteration
        recon_order = [reconstructed_ascii, reconstructed_raw] if self.unicode_filename else [reconstructed_raw, reconstructed_ascii]
        candidate_dirs.extend([(p if p.endswith(os.sep) else p + os.sep) for p in recon_order])

        # Deduplicate while preserving order
        seen = set()
        deduped_candidates = []
        for c in candidate_dirs:
            if c not in seen:
                seen.add(c)
                deduped_candidates.append(c)

        # Split into preferred vs alternate based on config_unicode_filename
        def is_preferred(path: str) -> bool:
            base = author_ascii if self.unicode_filename else author_raw
            return path.startswith(os.path.join(self.calibre_library, base) + os.sep)

        preferred_candidates = [c for c in deduped_candidates if is_preferred(c)]
        alternate_candidates = [c for c in deduped_candidates if not is_preferred(c)]

        # Choose the first candidate that exists and contains supported files (preferred first)
        for group_name, group in (("preferred", preferred_candidates), ("alternate", alternate_candidates)):
            for c in group:
                if os.path.isdir(c):
                    sf = self.get_supported_files_from_dir(c)
                    if sf:
                        if self.args and getattr(self.args, 'verbose', False):
                            print(f"[cover-metadata-enforcer] Selected {group_name} candidate with supported files: {c}", flush=True)
                        log_info['file_path'] = c
                        return c

        # If none have supported files, but some dirs exist, choose best available (prefer ASCII if exists)
        existing_pref = [c for c in preferred_candidates if os.path.isdir(c)]
        existing_alt = [c for c in alternate_candidates if os.path.isdir(c)]
        existing = existing_pref or existing_alt
        if existing:
            # Try to pick ASCII-looking path if config is True
            preferred = None
            for c in existing_pref:
                preferred = c
                break
            if not preferred:
                preferred = existing[0]
            if self.args and getattr(self.args, 'verbose', False):
                print(f"[cover-metadata-enforcer] No supported files in candidates; falling back to existing dir: {preferred}", flush=True)
            log_info['file_path'] = preferred
            return preferred

        # Nothing exists; fall back to reconstructed path that matches config
        fallback = (reconstructed_ascii if self.unicode_filename else reconstructed_raw)
        fallback = fallback if fallback.endswith(os.sep) else fallback + os.sep
        if self.args and getattr(self.args, 'verbose', False):
            print(f"[cover-metadata-enforcer] Resolved via reconstructed path (not found on disk): {fallback}", flush=True)
        log_info['file_path'] = fallback
        return fallback


    def get_supported_files_from_dir(self, dir: str) -> list[str]:
        """ Returns a list if the book dir given contains files of one or more of the supported formats"""
        library_files = [os.path.join(dirpath, f) for (dirpath, dirnames, filenames) in os.walk(dir) for f in filenames]

        supported_files = []
        for format in self.supported_formats:
            supported_files += [f for f in library_files if f.lower().endswith(f'.{format}')]

        return supported_files

    def generate_missing_cover_if_enabled(self, book_dir: str) -> bool:
        """Design a cover for a book that has none, before its file is enforced.

        Enforcement embeds ``cover.jpg`` into the book file, so a book with no
        cover.jpg has nothing to embed and stays a grey placeholder everywhere.
        When the admin has opted in, one is designed from the book's own title
        and author first, and enforcement then embeds it like any other cover.

        Best-effort: enforcement carries on after a failure. A failed flag
        commit removes only this call's unchanged generated file, allowing a
        later explicit enabled pass to generate again.
        An existing cover.jpg is never overwritten.
        """
        cover_path = os.path.join(book_dir, "cover.jpg")
        try:
            app_paths.ensure_app_root_on_sys_path()
            from cps.services import cover_generator
        except ImportError as error:
            print(f"[cover-metadata-enforcer] INFO: cover generator unavailable: {error}", flush=True)
            return False
        try:
            settings = cover_generator.settings_from_app_db(str(app_paths.app_db_path()))
            if not settings.auto_enabled:
                return False
            book_id = (list(re.findall(r"\(\d*\)", book_dir))[-1])[1:-1]
            metadata_db = os.path.join(
                (self.split_library or {}).get("db_path", self.calibre_library), "metadata.db")
            if os.path.lexists(cover_path):
                return False
            with sqlite3.connect(Path(metadata_db).resolve().as_uri() + "?mode=ro", uri=True, timeout=60) as connection:
                row = connection.execute("SELECT has_cover FROM books WHERE id = ?", (int(book_id),)).fetchone()
                if not row or row[0]:
                    return False
            with offline_library_access(), operation():
                with sqlite3.connect(metadata_db, timeout=60) as connection:
                    row = connection.execute(
                        "SELECT title, has_cover, series_index FROM books WHERE id = ?",
                        (int(book_id),)).fetchone()
                    if not row or row[1] or os.path.lexists(cover_path):
                        return False
                    title, _has_cover, series_index = row
                    authors = [name for (name,) in connection.execute(
                        "SELECT a.name FROM authors a JOIN books_authors_link l ON l.author = a.id "
                        "WHERE l.book = ? ORDER BY l.id", (int(book_id),))]
                    series_row = connection.execute(
                        "SELECT s.name FROM series s JOIN books_series_link l ON l.series = s.id "
                        "WHERE l.book = ? LIMIT 1", (int(book_id),)).fetchone()
                created = []
                written = cover_generator.generate_cover_file(
                    cover_path,
                    cover_generator.BookCoverMeta(
                        title=title or "", authors=authors,
                        series=series_row[0] if series_row else None,
                        series_index=series_index,
                    ),
                    preset=settings.default_preset, on_created=created.append,
                )
                if not written:
                    return False
                cover_generator.commit_generated_cover_flag(
                    metadata_db, book_id, cover_path, created[0] if created else None, timeout=60)
            print(f"[cover-metadata-enforcer] INFO: Designed a cover for book {book_id} "
                  f"({settings.default_preset}) — it had none.", flush=True)
            return True
        except Exception as error:
            print(f"[cover-metadata-enforcer] WARN: Could not design a cover for "
                  f"'{book_dir}': {error}", flush=True)
            return False

    def _set_cover_keeping_aspect(self, book, file: str, cover_path: str) -> bool:
        """Embed the cover with Calibre's keep_aspect option (#2687).

        Runs after ebook-polish has already written the metadata, so a failure
        here leaves the new metadata with the book's previous cover, and says so.
        """
        helper = str(Path(__file__).with_name('calibre_set_cover.py'))
        cmd = ['calibre-debug', '-e', helper, '--', file, cover_path]
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=120, check=False,
                env=getattr(self, 'calibre_env', None),
            )
        except (OSError, subprocess.SubprocessError) as error:
            print(f"[cover-metadata-enforcer] Warning: metadata updated but the cover was "
                  f"not replaced for '{book.title_author}' ({book.file_format}): {error}",
                  flush=True)
            return False
        if result.returncode != 0:
            print(f"[cover-metadata-enforcer] Warning: metadata updated but the cover was "
                  f"not replaced for '{book.title_author}' ({book.file_format}): "
                  f"calibre_set_cover.py returned {result.returncode}", flush=True)
            if result.stderr:
                print(f"[cover-metadata-enforcer] Error output: {result.stderr.strip()[-2000:]}",
                      flush=True)
            return False
        return True

    def enforce_cover(self, book_dir: str) -> list:
        """Will force the Cover & Metadata to update for the supported book files in the given directory"""
        self.generate_missing_cover_if_enabled(book_dir)
        keep_cover_aspect = bool(
            (getattr(self, 'cwa_settings', None) or {}).get('cover_keep_aspect_ratio', 0)
        )
        supported_files = self.get_supported_files_from_dir(book_dir)
        if supported_files:
            if len(supported_files) > 1:
                print("[cover-metadata-enforcer] Multiple file formats for current book detected...", flush=True)
            book_objects = []
            for file in supported_files:
                book = Book(book_dir, file)
                self.replace_old_metadata(book.old_metadata_path, book.new_metadata_path)
                
                # Use subprocess instead of os.system for better error handling
                # Add small delay to ensure any file locks are released
                time.sleep(0.5)
                
                # kepub carries Kobo reading positions in its koboSpan ids, and
                # ebook-polish re-segments those (measured 7016 -> ~13.5k spans
                # on calibre 9.1, with and without -U) because calibre re-applies
                # its own KEPUB spans over kepubify's. That would shift every
                # bookmark in an already-synced book, so kepub gets a
                # metadata-only write instead, which leaves content untouched.
                # Match on the filename, not just the suffix: kepubify's DEFAULT
                # output is "<name>.kepub.epub", and Path(...).suffix reports that
                # as "epub", which would send an already-kepubified file down the
                # polish path this branch exists to avoid. Our own ingest passes
                # --calibre so library files are normally ".kepub", but a file
                # kepubified outside CWNG keeps the default shape.
                lower_name = os.path.basename(file).lower()
                clear_kepub_series = False
                staged_kepub = None
                write_completed = False
                aspect_cover = None
                if lower_name.endswith(".kepub") or lower_name.endswith(".kepub.epub"):
                    tool = 'ebook-meta'
                    cmd = [tool, file, '--from-opf', book.new_metadata_path]

                    try:
                        opf_root = ET.parse(book.new_metadata_path).getroot()
                        metadata = next(
                            (element for element in opf_root.iter()
                             if _local_name(element) == 'metadata'),
                            None,
                        )
                        if metadata is None:
                            raise ValueError("metadata element is missing")
                    except (ET.ParseError, OSError, ValueError) as error:
                        print(
                            f"[cover-metadata-enforcer] Warning: could not enforce "
                            f"metadata for '{book.title_author}' ({book.file_format}); "
                            f"original file preserved because metadata OPF "
                            f"'{book.new_metadata_path}' could not be parsed: {error}",
                            flush=True,
                        )
                        cmd = None
                    else:
                        dc_values = {}
                        calibre_values = {}
                        for element in metadata:
                            local_name = _local_name(element)
                            value = ''.join(element.itertext()).strip()
                            if local_name in {
                                'title', 'creator', 'subject', 'publisher',
                                'description', 'language', 'date',
                            }:
                                dc_values.setdefault(local_name, []).append(value)
                            elif local_name == 'meta':
                                name = element.get('name') or element.get('property')
                                if name in {
                                    'calibre:series', 'calibre:series_index',
                                    'calibre:rating',
                                }:
                                    calibre_values[name] = (
                                        element.get('content', value).strip()
                                    )

                        clear_kepub_series = (
                            'calibre:series' not in calibre_values
                        )

                        def first_value(name):
                            return next((
                                value for value in dc_values.get(name, []) if value
                            ), '')

                        series = calibre_values.get('calibre:series', '')
                        # Passing --series "" records the intended replacement,
                        # but calibre 9.11.0 treats it as a no-op and leaves an
                        # existing calibre:series meta in a real kepubify KEPUB.
                        # Do not "fix" that by sending KEPUBs through ebook-polish:
                        # polishing re-segments koboSpans and moves every Kobo
                        # reader's saved position.
                        cmd += ['--series', series]
                        series_index = calibre_values.get('calibre:series_index', '')
                        if series_index:
                            cmd += ['--index', series_index]
                        cmd += [
                            '--tags', ', '.join(
                                value for value in dc_values.get('subject', []) if value
                            ),
                            '--publisher', first_value('publisher'),
                            '--comments', first_value('description'),
                        ]
                        pubdate = first_value('date')
                        if pubdate:
                            cmd += ['--date', pubdate]
                        languages = ', '.join(
                            value for value in dc_values.get('language', []) if value
                        )
                        if languages:
                            cmd += ['--language', languages]
                        authors = ' & '.join(
                            value for value in dc_values.get('creator', []) if value
                        )
                        if authors:
                            cmd += ['--authors', authors]
                        title = first_value('title')
                        if title:
                            cmd += ['--title', title]
                        rating = calibre_values.get('calibre:rating', '')
                        if rating:
                            # The OPF holds 0 to 10, ebook-meta takes 0.5 to 5
                            # stars and refuses the whole command above that.
                            try:
                                cmd += ['--rating', str(float(rating) / 2)]
                            except ValueError:
                                pass
                    if cmd is not None and Path(book.cover_path).exists():
                        cmd += ['--cover', book.cover_path]
                else:
                    tool = 'ebook-polish'
                    if Path(book.cover_path).exists() and keep_cover_aspect:
                        # ebook-polish -c always writes the titlepage SVG with
                        # preserveAspectRatio="none" and has no switch for
                        # Calibre's keep_aspect option, so the cover goes in
                        # after polishing, through set_cover itself (#2687).
                        cmd = [tool, '-o', book.new_metadata_path, '-U', file, file]
                        aspect_cover = book.cover_path
                    elif Path(book.cover_path).exists():
                        cmd = [tool, '-c', book.cover_path, '-o', book.new_metadata_path, '-U', file, file]
                    else:
                        cmd = [tool, '-o', book.new_metadata_path, '-U', file, file]

                try:
                    if cmd is not None and clear_kepub_series:
                        kepub_suffix = (
                            ".kepub.epub"
                            if lower_name.endswith(".kepub.epub")
                            else ".kepub"
                        )
                        descriptor, staged_kepub = tempfile.mkstemp(
                            dir=os.path.dirname(os.path.abspath(file)),
                            prefix="." + os.path.basename(file) + ".metadata-",
                            suffix=kepub_suffix,
                        )
                        os.close(descriptor)
                        copy_file(file, staged_kepub)
                        cmd[1] = staged_kepub

                    if cmd is not None:
                        result = subprocess.run(
                            cmd, capture_output=True, text=True, timeout=120, check=False
                        )

                        if result.returncode != 0:
                            if clear_kepub_series:
                                print(
                                    f"[cover-metadata-enforcer] Warning: could not clear "
                                    f"series for '{book.title_author}' "
                                    f"({book.file_format}); original file preserved because "
                                    f"{tool} returned {result.returncode}",
                                    flush=True,
                                )
                            else:
                                print(f"[cover-metadata-enforcer] Warning: {tool} returned {result.returncode} for {file}", flush=True)
                            if result.stderr:
                                print(f"[cover-metadata-enforcer] Error output: {result.stderr.strip()}", flush=True)
                        elif clear_kepub_series:
                            try:
                                _strip_kepub_series_metadata(staged_kepub)
                            except Exception as error:
                                print(
                                    f"[cover-metadata-enforcer] Warning: could not clear "
                                    f"series for '{book.title_author}' "
                                    f"({book.file_format}); original file preserved: {error}",
                                    flush=True,
                                )
                            else:
                                os.replace(staged_kepub, file)
                                staged_kepub = None
                                write_completed = True
                        else:
                            write_completed = True
                            if aspect_cover is not None:
                                self._set_cover_keeping_aspect(book, file, aspect_cover)
                except subprocess.TimeoutExpired:
                    if clear_kepub_series:
                        print(
                            f"[cover-metadata-enforcer] Warning: could not clear series "
                            f"for '{book.title_author}' ({book.file_format}); original "
                            f"file preserved because {tool} timed out",
                            flush=True,
                        )
                    else:
                        print(f"[cover-metadata-enforcer] Error: {tool} timed out for {file}", flush=True)
                except Exception as e:
                    if clear_kepub_series:
                        print(
                            f"[cover-metadata-enforcer] Warning: could not clear series "
                            f"for '{book.title_author}' ({book.file_format}); original "
                            f"file preserved: {e}",
                            flush=True,
                        )
                    else:
                        print(f"[cover-metadata-enforcer] Error running {tool} for {file}: {e}", flush=True)
                finally:
                    if staged_kepub is not None:
                        try:
                            os.unlink(staged_kepub)
                        except OSError:
                            pass
                
                self.empty_metadata_temp()
                if write_completed:
                    print(f"[cover-metadata-enforcer]: DONE: '{book.title_author}.{book.file_format}': Cover & Metadata updated", flush=True)

                    # Calculate and store new checksum after modification
                    self._recalculate_checksum_after_modification(book.book_id, book.file_format, file)
                    # The bytes on disk just changed; the size Kobo is told must
                    # change with them (#1711).
                    self._restat_format_size_after_modification(book.book_id, book.file_format, file)

                book.written = write_completed
                book_objects.append(book)

            self._reset_book_dir_ownership(book_dir)
            return book_objects
        else:
            return self._write_metadata_backup_for_unsupported(book_dir)

    def _write_metadata_backup_for_unsupported(self, book_dir: str) -> list:
        """Refresh metadata.opf when no format supports in-file embedding.

        Cover saves happen before the metadata-change log reaches this
        service.  Exporting Calibre's current OPF is format-independent, so
        PDF/MOBI/etc. books can still persist that backup even though
        ebook-polish cannot embed the changes into their book files.
        """
        sidecars = {"cover.jpg", "metadata.opf"}
        book_files = [
            os.path.join(dirpath, filename)
            for dirpath, _, filenames in os.walk(book_dir)
            for filename in filenames
            if filename.lower() not in sidecars
        ]
        if not book_files:
            print(f"[cover-metadata-enforcer] ERROR: No book file found in {book_dir}; metadata.opf was not updated.", flush=True)
            return []

        book = Book(book_dir, book_files[0])
        try:
            self.replace_old_metadata(book.old_metadata_path, book.new_metadata_path)
        finally:
            self.empty_metadata_temp()

        self._reset_book_dir_ownership(book_dir)
        print(
            f"[cover-metadata-enforcer] SUCCESS: Cover saved and metadata.opf updated for "
            f"'{book.book_title}' ({book.file_format.upper()}).",
            flush=True,
        )
        print(
            f"[cover-metadata-enforcer] INFO: Metadata embedding into the "
            f"{book.file_format.upper()} book file was skipped; only "
            f"{self.supported_formats_label()} support in-file enforcement.",
            flush=True,
        )
        return [book]

    @staticmethod
    def _reset_book_dir_ownership(book_dir: str) -> None:
        """Reset the book directory and its files to abc:abc (LinuxServer.io PUID/PGID) after running as root.

        Why: this script can run as root (a manual run from a shell, or an older dispatcher),
        but the Calibre-Web Flask app runs as 'abc' (UID 1000). Files written here as root would
        be unwritable for cover-from-URL saves later, surfacing as
        'Cover-file is not a valid image file, or could not be stored'. The metadata-change
        dispatcher runs the enforcer as the app user, so this only acts when run as root.
        """
        if getattr(os, "geteuid", lambda: 1000)() != 0:
            # Not root -- or a platform without geteuid at all (Windows),
            # which is definitionally not a root container.
            return
        try:
            uid = int(os.environ.get("PUID", "1000"))
            gid = int(os.environ.get("PGID", "1000"))
        except (TypeError, ValueError):
            uid, gid = 1000, 1000
        try:
            if os.path.isdir(book_dir):
                os.chown(book_dir, uid, gid)
                for entry in os.listdir(book_dir):
                    path = os.path.join(book_dir, entry)
                    try:
                        os.chown(path, uid, gid)
                    except OSError:
                        pass
        except OSError as e:
            print(f"[cover-metadata-enforcer] Warning: failed to chown {book_dir}: {e}", flush=True)


    def enforce_all_covers(self) -> tuple[int, float, int] | tuple[bool, bool, bool]:
        """Will force the covers and metadata to be re-generated for all books in the library"""
        t_start = time.time()

        supported_files = self.get_supported_files_from_dir(self.calibre_library)
        if supported_files:
            book_dirs = []
            for file in supported_files:
                book_dirs.append(os.path.dirname(file))

            # One book dir holds one entry per supported format, and enforce_cover()
            # already enforces every supported file in the dir it is handed. Without
            # this dedup the whole book is re-enforced once per format: an .epub
            # beside its .kepub -- the normal layout once Kobo sync is on -- took
            # four file rewrites instead of two, ran the checksum recalculation
            # twice per file, and wrote a duplicate enforcement-log row. Adding
            # kepub (#1372) is what moved that from an .azw3 edge case to the
            # common one. Order-preserving so the log still reads library-order.
            book_dirs = list(dict.fromkeys(book_dirs))

            print(f"[cover-metadata-enforcer]: {len(book_dirs)} books detected in Library")
            print(f"[cover-metadata-enforcer]: Enforcing covers for {len(supported_files)} supported file(s) in {self.calibre_library} ...")

            successful_enforcements = len(supported_files)

            # Per-book progress line printed BEFORE each book is enforced: the Web UI's
            # status poller parses the LAST "n/n" in the log (extract_progress), so this
            # is what drives the progress bar. flush=True keeps the log file live while
            # stdout is redirected to it (block-buffered otherwise).
            for index, book_dir in enumerate(book_dirs, start=1):
                print(f"[cover-metadata-enforcer]: Enforcing book {index}/{len(book_dirs)} ...", flush=True)
                try:
                    book_objects = self.enforce_cover(book_dir)
                    if book_objects:
                        book_dicts = []
                        for book in book_objects:
                            if book.written:
                                book_dicts.append(book.export_as_dict())
                            else:
                                successful_enforcements -= 1
                        self.db.enforce_add_entry_from_all(book_dicts)
                except Exception as e:
                    print(f"[cover-metadata-enforcer]: ERROR: {book_dir}")
                    print(f"[cover-metadata-enforcer]: Skipping book due to following error: {e}")
                    successful_enforcements = successful_enforcements - 1
                    continue

            t_end = time.time()

            return successful_enforcements, (t_end - t_start), len(supported_files)
        else: # No supported files found
            return False, False, False


    def replace_old_metadata(self, old_metadata: str, new_metadata: str) -> None:
        """Switches the metadata in metadata_temp with the metadata in the Calibre-Library.

        Uses shutil (no shell) to avoid command-injection if a book's
        directory or filename ever contains shell metacharacters that
        survive Calibre's title sanitization (quotes, semicolons,
        backticks, dollar signs). The previous implementation interpolated
        these paths into an os.system 'cp "..." "..."' call.
        """
        # Contents only. shutil.copy also sets the mode, which a network share refuses for a file another
        # user owns, and that error left the book files themselves without the edit (#3460).
        shutil.copyfile(new_metadata, old_metadata)


    def print_library_list(self) -> None:
        """Uses the calibredb command line utility to list the books in the library"""
        with operation():
            target = library_target(self.calibre_library)
            subprocess.run(calibredb_command(["calibredb", "list"] + target.args, target), env=self.calibre_env, check=True,
                           input=target.stdin, text=target.stdin is not None)



    def delete_log(self, auto=True, log_path="None"):
        """Deletes the log file"""
        try:
            if auto:
                log = os.path.join(change_logs_dir, self.args.log)
                os.remove(log)
            else:
                os.remove(log_path)
        except FileNotFoundError:
            # Log may already be removed by another process or cleanup path
            return


    def _parse_log_filename(self, log_path: str):
        """Return (book_id, timestamp) from a log filename, or (None, None) if invalid."""
        log_name = os.path.basename(log_path)
        try:
            timestamp_raw = log_name.split('-')[0]
            book_id = (log_name.split('-')[1]).split('.')[0]
            timestamp = datetime.strptime(timestamp_raw, '%Y%m%d%H%M%S')
            return book_id, timestamp
        except Exception:
            return None, None


    def select_latest_log_for_book(self, book_id: str, current_log_path: str | None = None) -> str | None:
        """Select the latest log file for a given book_id; optionally prefer current_log_path if newest."""
        log_files = [os.path.join(dirpath, f)
                     for (dirpath, _, filenames) in os.walk(change_logs_dir)
                     for f in filenames if f.endswith('.json')]
        latest_path = None
        latest_ts = None
        for log in log_files:
            parsed_book_id, ts = self._parse_log_filename(log)
            if parsed_book_id != str(book_id) or ts is None:
                continue
            if latest_ts is None or ts > latest_ts:
                latest_ts = ts
                latest_path = log
        if latest_path is None:
            return current_log_path
        if current_log_path and os.path.abspath(current_log_path) == os.path.abspath(latest_path):
            return current_log_path
        return latest_path


    def record_enforcement(self, book_objects: list, log_info: dict) -> None:
        """Write one history row per file, telling the files that kept their old metadata apart."""
        for book in book_objects:
            book.log_info = log_info
            book.log_info['file_path'] = book.file_path
            if book.written:
                self.db.enforce_add_entry_from_log(book.log_info)
            else:
                self.record_failed_enforcement(
                    log_info, f"the {book.file_format} file could not be updated, see the warning above")

    def record_failed_enforcement(self, log_info: dict, error: Exception | str) -> None:
        """Record a failed enforcement attempt so admins can see it in stats."""
        try:
            # Ensure file_path exists for DB insert
            if not log_info.get('file_path'):
                log_info['file_path'] = "unknown"
            self.db.enforce_add_entry_from_log(log_info, trigger_type="auto -log (failed)")
        except Exception as e:
            print(f"[cover-metadata-enforcer] WARNING: Unable to record failed enforcement: {e}", flush=True)

        # Always surface the failure to logs. A failed calibredb run only says
        # "returned non-zero exit status 1"; the reason (a PermissionError on a
        # root-squashed share, #2518) is the last line of its stderr, so add it.
        reason = ""
        stderr = getattr(error, "stderr", None)
        if isinstance(stderr, str):
            lines = [line.strip() for line in stderr.splitlines() if line.strip()]
            # Prefer the exception line: calibredb can print warnings after it.
            errors = [line for line in lines if re.match(r"^[\w.]+(Error|Exception):", line)]
            if errors or lines:
                reason = f" ({(errors or lines)[-1]})"
        print(f"[cover-metadata-enforcer] ERROR: Failed to enforce metadata for '{log_info.get('title', 'Unknown')}' (book_id={log_info.get('book_id', 'unknown')}): {error}{reason}", flush=True)


    def empty_metadata_temp(self):
        """Empties the metadata_temp folder.

        Uses shutil instead of os.system 'rm -r' so the operation is
        independent of shell semantics and the path is not interpolated
        into a command line. metadata_temp_dir is currently a hardcoded
        constant, but defense-in-depth in case that ever changes.
        """
        if not os.path.isdir(metadata_temp_dir):
            return
        for entry in os.listdir(metadata_temp_dir):
            path = os.path.join(metadata_temp_dir, entry)
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    os.unlink(path)
                except OSError:
                    pass


    def check_for_other_logs(self, processed_book_ids: set | None = None):
        processed_book_ids = processed_book_ids or set()
        log_files = [os.path.join(dirpath, f)
                     for (dirpath, _, filenames) in os.walk(change_logs_dir)
                     for f in filenames if f.endswith('.json')]

        if len(log_files) > 0:
            print(f"[cover-metadata-enforcer] {len(log_files)} Additional metadata changes detected, processing now..", flush=True)

            # Coalesce logs per book to the newest entry
            latest_by_book: dict[str, tuple[str, datetime]] = {}
            for log in log_files:
                book_id, ts = self._parse_log_filename(log)
                if book_id is None or ts is None:
                    continue
                if book_id not in latest_by_book or ts > latest_by_book[book_id][1]:
                    latest_by_book[book_id] = (log, ts)

            # Delete any older logs for the same book
            latest_paths = {entry[0] for entry in latest_by_book.values()}
            for log in log_files:
                if log not in latest_paths:
                    self.delete_log(auto=False, log_path=log)

            for log_path, _ in latest_by_book.values():
                log_info = self.read_log(auto=False, log_path=log_path)
                # Skip if log_info is None (file was deleted or invalid)
                if log_info is None:
                    continue

                book_id = str(log_info.get('book_id', '')).strip()
                if book_id in processed_book_ids:
                    self.delete_log(auto=False, log_path=log_path)
                    continue

                book_dir = self.get_book_dir_from_log(log_info)
                try:
                    book_objects = self.enforce_cover(book_dir)
                    if book_objects:
                        self.record_enforcement(book_objects, log_info)
                    else:
                        self.record_failed_enforcement(log_info, "No supported files or enforcement failed")
                except Exception as e:
                    self.record_failed_enforcement(log_info, e)
                finally:
                    processed_book_ids.add(book_id)
                    self.delete_log(auto=False, log_path=log_path)


def main():
    # Single-instance guard. Taken here rather than at import so that merely
    # importing this module -- which nine test modules and several tools do --
    # cannot exit the interpreter over a lockfile left by a killed run.
    _acquire_lock_or_exit()

    parser = argparse.ArgumentParser(
        prog='cover-enforcer',
        description='Upon receiving a log, valid directory or an "-all" flag, this \
        script will enforce the covers and metadata of the corresponding books, making \
        sure that each are correctly stored in both the ebook files themselves as well as in the \
        user\'s Calibre Library. Additionally, if an epub file happens to be in EPUB 2 \
        format, it will also be automatically upgraded to EPUB 3.'
    )

    parser.add_argument('--log', action='store', dest='log', required=False, help='Will enforce the covers and metadata of the books in the given log file.', default=None)
    parser.add_argument('--dir', action='store', dest='dir', required=False, help='Will enforce the covers and metadata of the books in the given directory.', default=None)
    parser.add_argument('-all', action='store_true', dest='all', help='Will enforce covers & metadata for ALL books currently in your calibre-library-dir', default=False)
    parser.add_argument('-list', '-l', action='store_true', dest='list', help='List all books in your calibre-library-dir', default=False)
    parser.add_argument('-history', action='store_true', dest='history', help='Display a history of all enforcements ever carried out on your machine (not yet implemented)', default=False)
    parser.add_argument('-paths', '-p', action='store_true', dest='paths', help="Use with '-history' flag to display stored paths of all files in enforcement database", default=False)
    parser.add_argument('-v', '--verbose', action='store_true', dest='verbose', help="Use with history to display entire enforcement history instead of only the most recent 10 entries", default=False)
    args = parser.parse_args()

    enforcer = Enforcer(args)

    if len(sys.argv) == 1:
        parser.print_help()
    #########################     QUERY ARGS     ###########################
    elif args.log is not None and args.dir is not None:
        ### log and dir provided together
        parser.print_usage()
    elif args.list and args.log is None and args.dir is None and args.all is False and args.history is False:
        ### only list flag passed
        enforcer.print_library_list()
    elif args.history and args.log is None and args.dir is None and args.all is False and args.list is False:
        ### only history flag passed
        enforcer.db.enforce_show(args.paths, args.verbose)
    #########################  ENFORCEMENT ARGS  ###########################
    elif args.all and args.log is None and args.dir is None and args.list is False and args.history is False:
        ### only all flag passed
        print('[cover-metadata-enforcer]: Enforcing metadata and covers for all books in library...')
        n_enforced, completion_time, n_supported_files = enforcer.enforce_all_covers()
        if n_enforced == False:
            print(f"\n[cover-metadata-enforcer]: No supported ebook files found in library (only {enforcer.supported_formats_label()} formats are currently supported)")
        elif n_enforced == n_supported_files:
            print(f"\n[cover-metadata-enforcer]: SUCCESS: All covers & metadata successfully updated for all {n_enforced} supported ebooks in the library in {completion_time:.2f} seconds!")
        elif n_enforced == 0:
            print("\n[cover-metadata-enforcer]: FAILURE: Supported files found but none we're successfully enforced. See the log above for details.")
        elif n_enforced < n_supported_files:
            print(f"\n[cover-metadata-enforcer]: PARTIAL SUCCESS: Out of {n_supported_files} supported files detected, {n_enforced} were successfully enforced. See log above for details")
        # End marker the Web UI (is_cover_enforcer_finished / status poller) detects a completed run by
        print(f"NextGen Cover & Metadata Enforcement Service - Run Ended: {datetime.now()}", flush=True)
    elif args.log is None and args.dir is not None and args.all is False and args.list is False and args.history is False:
        ### dir passed, no log, not all, no flags
        if args.dir[-1] == '/':
            args.dir = args.dir[:-1]
        if os.path.isdir(args.dir):
            book_objects = enforcer.enforce_cover(args.dir)
            if book_objects:
                book_dicts = []
                for book in book_objects:
                    if book.written:
                        book_dicts.append(book.export_as_dict())
                enforcer.db.enforce_add_entry_from_dir(book_dicts)
        else:
            print(f"[cover-metadata-enforcer]: ERROR: '{args.dir}' is not a valid directory")
    elif args.log is not None and args.dir is None and args.all is False and args.list is False and args.history is False:
        ### log passed: (args.log), no dir
        log_info = enforcer.read_log()
        
        # Handle case where log file doesn't exist (race condition).
        # read_log() has already logged the reason (a single INFO for the
        # benign already-processed case, or an ERROR for a malformed log), so
        # we exit quietly here rather than adding a second line (fork #802).
        if log_info is None:
            sys.exit(0)

        # If multiple logs exist for the same book, prefer the newest one
        current_log_path = os.path.join(change_logs_dir, args.log)
        latest_log_path = enforcer.select_latest_log_for_book(log_info.get('book_id'), current_log_path=current_log_path)
        if latest_log_path and os.path.abspath(latest_log_path) != os.path.abspath(current_log_path):
            # Switch to the latest log and delete the older one
            enforcer.delete_log(auto=False, log_path=current_log_path)
            log_info = enforcer.read_log(auto=False, log_path=latest_log_path)
            if log_info is None:
                # read_log() already logged the reason; exit quietly (fork #802).
                sys.exit(0)
        
        book_dir = enforcer.get_book_dir_from_log(log_info)
        if enforcer.enforcer_on:
            try:
                book_objects = enforcer.enforce_cover(book_dir)
                if not book_objects:
                    print(f"[cover-metadata-enforcer] Metadata for '{log_info['title']}' not successfully enforced")
                    enforcer.record_failed_enforcement(log_info, "No supported files or enforcement failed")
                    enforcer.delete_log()
                    sys.exit(1)
                enforcer.record_enforcement(book_objects, log_info)
                enforcer.delete_log()
                enforcer.check_for_other_logs(processed_book_ids={str(log_info.get('book_id', '')).strip()})
            except Exception as e:
                enforcer.record_failed_enforcement(log_info, e)
                enforcer.delete_log()
                sys.exit(1)
        else: # Enforcer has been disabled in the CWA Settings
            print(f"[cover-metadata-enforcer] The CWA Automatic Metadata enforcement service is currently disabled in the settings. Therefore the metadata changes for {log_info['title'].replace(':', '_')} won't be enforced.\n\nThis means that the changes made will appear in the Web UI, but not be stored in the ebook files themselves.")
            enforcer.delete_log()
    else:
        parser.print_usage()

    sys.exit(0)

if __name__ == "__main__":
    main()
