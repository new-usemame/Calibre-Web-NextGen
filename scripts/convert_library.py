# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import argparse
import json
import logging
import os
import re
import sys
import shutil
import signal
from pathlib import Path
import subprocess
import tempfile
import atexit
from collections import deque
from contextlib import contextmanager
from datetime import datetime
import sqlite3

import app_paths
import service_user
from calibre_library_target import ownership, operation
from cwa_db import CWA_DB
import script_lock
from kindle_epub_fixer import EPUBFixer

### Global Variables
convert_library_log_file = str(app_paths.log_path("convert-library.log"))

# Define the logger
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)  # Set the logging level
# Create a FileHandler if possible, otherwise use StreamHandler
try:
    file_handler = logging.FileHandler(convert_library_log_file, mode='w', encoding='utf-8')
    LOG_FORMAT = '%(message)s'
    formatter = logging.Formatter(LOG_FORMAT)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
except OSError:
    # Fallback when the log file cannot be opened -- a missing directory, or
    # (now that the config dir resolves to the app root off Docker) a
    # read-only install tree. Importing this module must not require a
    # writable log file. See kindle_epub_fixer.py for the same change.
    stream_handler = logging.StreamHandler()
    LOG_FORMAT = '%(message)s'
    formatter = logging.Formatter(LOG_FORMAT)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

# Hand the log file to the service account. service_user skips this when there
# is no such account, which is the normal case outside the container.
service_user.chown_to_service_user(
    convert_library_log_file, "[convert-library]", recursive=False)

def print_and_log(string) -> None:
    """ Ensures the provided string is passed to STDOUT and stored in the runs log file """
    logger.info(string)
    print(string)


@contextmanager
def _conversion_input(filepath, temp_parent=None, env=None):
    """The file to hand to ebook-convert, and the options it needs for a comic."""
    if Path(filepath).suffix.lower() not in (".cbz", ".cbr", ".cb7"):
        yield str(filepath), []
        return
    app_paths.ensure_app_root_on_sys_path()
    from cps.services.comic_page_order import comic_conversion
    with comic_conversion(filepath, temp_parent=temp_parent, env=env) as prepared:
        yield prepared


LOCK_PATH = os.path.join(tempfile.gettempdir(), 'convert_library.lock')
_LOCK_NAMES = ("convert_library",)


# Defining function to delete the lock on script exit
def removeLock(path=None):
    """Remove the lock, but only while it is still ours (see script_lock.release)."""
    script_lock.release(path or LOCK_PATH)


def acquire_lock(path=None):
    """Take the lock, clearing one left by a run that was killed. False if another run holds it."""
    return script_lock.acquire(path or LOCK_PATH, _LOCK_NAMES,
                               on_stale=lambda message: print_and_log(f"[convert-library]: {message}"))


def _acquire_lock_or_exit():
    """Single-instance guard. Run only when this module is executed as a
    script — never on import — so pytest-xdist workers (which share /tmp
    across processes) don't take each other out at import time."""
    if not acquire_lock():
        print_and_log("[convert-library]: CANCELLING... convert-library was initiated but is already running")
        logger.info(f"\nNextGen Convert Library Service - Run Cancelled: {datetime.now()}")
        sys.exit(2)
    atexit.register(removeLock)
    # A tool runs in its own session, so Ctrl-C at a terminal reaches only this
    # script; both signals stop the tool the same way.
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    signal.signal(signal.SIGINT, _stop_on_sigterm)


# The ebook-convert / kepubify / calibredb process currently running, if any.
_current_child = None

# Convert Library works in its own subdirectory of the shared tmp_conversion_dir.
# The ingest processor cleared the shared dir after every book and Convert Library
# emptied it after every book, under separate locks, so either could delete the file
# the other was converting. Ingest's cleanup now leaves directories with this prefix
# alone (ingest_processor.empty_tmp_conversion_dir), and Cancel removes the
# "<prefix><pid>_" dirs of the run it stopped (cps/cwa_functions.py).
PRIVATE_TMP_PREFIX = ".cwa_convert_library_"


def make_private_tmp_dir(shared_tmp_dir):
    """Create this run's working directory inside the shared one; return it with a trailing slash.

    Staying inside keeps the scratch files on the volume CWA_TMP_CONVERSION_DIR
    names. The name carries this process's PID so Cancel can remove exactly this
    run's directory. Leftovers from runs that were killed are removed first, which
    is safe because the caller holds the convert_library lock, so no other run is
    using them. A run with nowhere to work ends with the lines the web status page
    waits for, rather than crashing before them.
    """
    for leftover in Path(shared_tmp_dir).glob(PRIVATE_TMP_PREFIX + "*"):
        shutil.rmtree(leftover, ignore_errors=True)
    try:
        if not os.path.isdir(shared_tmp_dir):
            Path(shared_tmp_dir).mkdir(parents=True, exist_ok=True)
            service_user.chown_to_service_user(
                shared_tmp_dir, "[convert-library]:", recursive=False, log=print_and_log)
        path = tempfile.mkdtemp(prefix=f"{PRIVATE_TMP_PREFIX}{os.getpid()}_", dir=shared_tmp_dir)
    except OSError as error:
        print_and_log(f"[convert-library]: ERROR - Could not create a working directory "
                      f"in {shared_tmp_dir} ({error}). Nothing was converted.")
        logger.info(f"\nNextGen Convert Library Service - Run Failed: {datetime.now()}")
        logger.info(f"\nNextGen Convert Library Service - Run Ended: {datetime.now()}")
        sys.exit(2)
    atexit.register(shutil.rmtree, path, True)
    return path + "/"


# Tools left to finish on cancel: stopping calibredb part-way through add_format
# can leave a file copied into the book folder that metadata.db never records.
_FINISH_ON_CANCEL = ("calibredb",)


def _signal_tool(child, sig):
    """Signal the tool and anything it started (it runs in its own session)."""
    try:
        os.killpg(child.pid, sig)
    except (ProcessLookupError, PermissionError, AttributeError):
        child.send_signal(sig)


# True while _run_streaming is starting a tool that is not yet in _current_child;
# a stop signal arriving then is held in _pending_stop and acted on once it is.
_launching = False
_pending_stop = None


def _stop_on_sigterm(signum, frame):
    """Stop the running tool, then exit normally so atexit removes the lock.

    The web UI's Cancel sends SIGTERM to this script. Python's default for
    SIGTERM exits without running atexit and leaves the child running, so a
    cancelled run kept converting in the background.
    """
    global _pending_stop
    child = _current_child
    if child is None and _launching:
        _pending_stop = signum
        return
    _pending_stop = None
    if child is not None and child.poll() is None:
        if os.path.basename(str(child.args[0])) in _FINISH_ON_CANCEL:
            # The main loop that reads its output is suspended in this handler, so
            # keep draining it here or a chatty calibredb could block on a full pipe.
            try:
                print_and_log("[convert-library]: Cancel received; letting the library import that is running finish...")
            except RuntimeError:
                pass
            try:
                child.communicate(timeout=300)
            except subprocess.TimeoutExpired:
                _signal_tool(child, signal.SIGKILL)
            except (OSError, ValueError, RuntimeError):
                child.wait()
        else:
            _signal_tool(child, signal.SIGTERM)
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _signal_tool(child, signal.SIGKILL)
    try:
        print_and_log("[convert-library]: Cancelled, stopping now...")
    except RuntimeError:
        # The signal interrupted a print in progress (reentrant BufferedWriter call);
        # the exit below still has to happen.
        pass
    sys.exit(128 + signum)


def _load_backup_destinations():
    processed_root = app_paths.processed_books_dir()
    try:
        for name in ("converted", "imported", "fixed_originals", "failed"):
            (processed_root / name).mkdir(parents=True, exist_ok=True)
        return {
            entry.name: entry.path
            for entry in os.scandir(processed_root)
            if entry.is_dir()
        }
    except OSError as error:
        print_and_log(
            f"[convert-library]: WARN - Could not prepare backup directories "
            f"under {processed_root}: {error}"
        )
        return {}


backup_destinations = _load_backup_destinations()


def failed_backup_dir() -> str:
    """Resolved destination for converted files that could not be imported."""
    return backup_destinations.get("failed") or str(
        app_paths.processed_books_dir() / "failed"
    )


class LibraryConverter:
    def __init__(self, args) -> None:
        self.args = args
        self.verbose = getattr(args, 'verbose', False)  # Safe attribute access

        self.db = CWA_DB()
        self.cwa_settings = self.db.cwa_settings
        self.target_format = self.cwa_settings['auto_convert_target_format']
        
        # Validate target format
        if not self.target_format or not isinstance(self.target_format, str):
            raise ValueError(f"Invalid target format configuration: {self.target_format}. Must be a non-empty string.")
        
        # Enhanced convert_ignored_formats handling
        ignored_formats_setting = self.cwa_settings.get('auto_convert_ignored_formats', [])
        if isinstance(ignored_formats_setting, str):
            # Handle single string
            self.convert_ignored_formats = [ignored_formats_setting] if ignored_formats_setting else []
        elif isinstance(ignored_formats_setting, list):
            # Handle list, filter out empty/None values
            self.convert_ignored_formats = [f for f in ignored_formats_setting if f and isinstance(f, str)]
        else:
            # Fallback for unexpected types
            print_and_log(f"[convert-library]: WARNING - Unexpected type for auto_convert_ignored_formats: {type(ignored_formats_setting)}. Using empty list.")
            self.convert_ignored_formats = []

        if self.verbose and self.convert_ignored_formats:
            print_and_log(f"[convert-library]: Ignoring formats: {', '.join(self.convert_ignored_formats)}")
            
        self.kindle_epub_fixer = self.cwa_settings['kindle_epub_fixer']

        self.supported_book_formats = {'acsm', 'azw', 'azw3', 'azw4', 'cbz', 'cbr', 'cb7', 'cbc', 'chm', 'djvu', 'docx', 'epub', 'fb2', 'fbz', 'html', 'htmlz', 'lit', 'lrf', 'mobi', 'odt', 'pdf', 'prc', 'pdb', 'pml', 'rb', 'rtf', 'snb', 'tcr', 'txt', 'txtz', 'kfx', 'kfx-zip'}
        self.hierarchy_of_success = {'epub', 'lit', 'mobi', 'azw', 'azw3', 'fb2', 'fbz', 'azw4', 'prc', 'odt', 'lrf', 'pdb',  'cbz', 'pml', 'rb', 'cbr', 'cb7', 'cbc', 'chm', 'djvu', 'snb', 'tcr', 'pdf', 'docx', 'rtf', 'html', 'htmlz', 'txtz', 'txt', 'kfx', 'kfx-zip'}

        self.current_book = 1
        self.ingest_folder, self.library_dir, shared_tmp_dir = self.get_dirs(str(app_paths.dirs_json()))
        # Never the shared directory itself: ingest clears it after every book, and
        # emptying it here deleted the book an ingest was converting.
        self.tmp_conversion_dir = make_private_tmp_dir(shared_tmp_dir)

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
            self.library_dir = self.split_library["split_path"]
            self.calibre_env['CALIBRE_OVERRIDE_DATABASE_PATH'] = os.path.join(self.split_library["db_path"], "metadata.db")
        self.to_convert = self.get_books_to_convert()


    def get_split_library(self) -> dict[str, str] | None:
        """Checks whether or not the user has split library enabled. Returns None if they don't and the path of the Split Library location if True."""
        con = sqlite3.connect(str(app_paths.app_db_path()), timeout=30)
        cur = con.cursor()
        split_library = cur.execute('SELECT config_calibre_split FROM settings;').fetchone()[0]

        if split_library:
            split_path = cur.execute('SELECT config_calibre_split_dir FROM settings;').fetchone()[0]
            db_path = cur.execute('SELECT config_calibre_dir FROM settings;').fetchone()[0]
            con.close()
            return {
                "split_path":split_path,
                "db_path":db_path
                }
        else:
            con.close()
            return None


    def get_dirs(self, dirs_json_path: str) -> tuple[str, str, str]:
        ingest_folder = f"{app_paths.ingest_folder(dirs_json_path)}/"
        library_dir = f"{app_paths.calibre_library_dir(dirs_json_path)}/"
        tmp_conversion_dir = f"{app_paths.tmp_conversion_dir(dirs_json_path)}/"

        return ingest_folder, library_dir, tmp_conversion_dir

    def get_library_book_formats(self) -> dict[int, list[str]]:
        """Returns a dictionary of formats for all books in the library.
        The key is the book ID and the value is a list of format paths."""
        if self.verbose:
            print_and_log(f"[convert-library]: Retrieving book format information from library: {self.library_dir}")
            
        try:
            args = ["calibredb", "list", "--fields=id,formats", f"--library-path={self.library_dir}", "--for-machine"]
            
            if self.verbose:
                print_and_log(f"[convert-library]: Running command: {' '.join(args)}")
                
            with operation(timeout=300):
                cmd = subprocess.run(
                    args,
                    env=self.calibre_env,
                    capture_output=True,
                    check=True,
                    text=True,
                    encoding='utf-8',
                    timeout=300,  # 5 minute timeout for large libraries
                    **_child_ownership()
                )

            # Validate output before parsing
            raw_output = cmd.stdout.strip()
            if not raw_output:
                print_and_log("[convert-library]: No books found in library database.")
                return {}
            
            try:
                books_data, diagnostics = self._split_for_machine_output(raw_output)
            except json.JSONDecodeError as e:
                print_and_log(f"[convert-library]: Failed to parse calibredb command output as JSON: {e}")
                print_and_log(f"[convert-library]: Raw output: {raw_output}")
                return {}
            for line in diagnostics:
                print_and_log(f"[convert-library]: calibredb reported: {line}")

            if not isinstance(books_data, list):
                print_and_log(f"[convert-library]: Unexpected JSON format from calibredb. Expected list, got {type(books_data)}")
                return {}

            book_formats = {}
            for book in books_data:
                if not isinstance(book, dict) or 'id' not in book:
                    print_and_log(f"[convert-library]: Skipping malformed book entry: {book}")
                    continue
                    
                try:
                    book_id = int(book['id'])
                    formats = book.get('formats', [])
                    
                    # Validate and clean format paths
                    if formats and isinstance(formats, list):
                        # Filter out None or invalid format entries
                        valid_formats = [f for f in formats if f and isinstance(f, str)]
                        book_formats[book_id] = valid_formats
                    elif formats is None:
                        book_formats[book_id] = []
                    else:
                        if self.verbose:
                            print_and_log(f"[convert-library]: Unexpected formats data for book {book_id}: {formats}")
                        book_formats[book_id] = []
                        
                except (ValueError, KeyError, TypeError) as e:
                    print_and_log(f"[convert-library]: Error processing book entry {book}: {e}")
                    continue
            
            if self.verbose:
                print_and_log(f"[convert-library]: Found {len(book_formats)} books with format information")

        except subprocess.TimeoutExpired:
            print_and_log(f"[convert-library]: Timeout occurred while retrieving book formats from database. This may indicate a very large library or system performance issues.")
            return {}

        except subprocess.CalledProcessError as e:
            print_and_log(f"[convert-library]: An error occurred while running calibredb command {' '.join(args)}: {e}")
            print_and_log(f"[convert-library]: Return code: {e.returncode}")
            if hasattr(e, 'stderr') and e.stderr:
                print_and_log(f"[convert-library]: Error output: {e.stderr}")
            return {}
        except Exception as e:
            print_and_log(f"[convert-library]: Unexpected error retrieving book formats: {e}")
            return {}

        return book_formats

    @staticmethod
    def _split_for_machine_output(raw_output: str):
        """Separate the JSON document in `calibredb --for-machine` output from
        the plain-text lines Calibre prints into the same stream.

        Calibre writes some diagnostics to stdout with a bare print(), most
        commonly "No write access to <dir> using a temporary dir instead" when
        its config directory is not writable, and they can land before or after
        the JSON (#1954). Returns (document, diagnostic_lines); raises
        json.JSONDecodeError when no line starts a decodable list of book objects.
        """
        decoder = json.JSONDecoder()
        first_error = None
        offset = 0
        for line in raw_output.splitlines(keepends=True):
            stripped = line.lstrip()
            if stripped[:1] == '[':
                start = offset + len(line) - len(stripped)
                try:
                    document, end = decoder.raw_decode(raw_output, start)
                except json.JSONDecodeError as error:
                    first_error = first_error or error
                else:
                    # A diagnostic such as "[1] warning" decodes too; the listing
                    # is a list of book objects (or empty for an empty library).
                    if not all(isinstance(item, dict) for item in document):
                        offset += len(line)
                        continue
                    surrounding = raw_output[:start] + "\n" + raw_output[end:]
                    diagnostics = [text.strip() for text in surrounding.splitlines() if text.strip()]
                    return document, diagnostics
            offset += len(line)
        raise first_error or json.JSONDecodeError("No book list in calibredb output", raw_output, 0)


    def get_books_to_convert(self):
        """Returns a list of book format paths to convert."""
        library_formats = self.get_library_book_formats()

        if not library_formats:
            print_and_log("[convert-library]: No books found in library or unable to retrieve format information.")
            return []

        # Filter out books already in the target format (case-insensitive)
        books_with_target_format = set()
        for book_id, formats in library_formats.items():
            for format_path in formats:
                if not format_path or not isinstance(format_path, str):
                    continue
                try:
                    if format_path.lower().endswith(f'.{self.target_format.lower()}'):
                        books_with_target_format.add(book_id)
                        break  # No need to check other formats for this book
                except (AttributeError, UnicodeError):
                    # Skip problematic format paths
                    if self.verbose:
                        print_and_log(f"[convert-library]: Skipping problematic format path: {format_path}")
                    continue
        
        if self.verbose:
            print_and_log(f"[convert-library]: Found {len(books_with_target_format)} books already in {self.target_format} format")

        books_to_convert = [book_id for book_id in library_formats.keys() 
                           if book_id not in books_with_target_format]
        
        if self.verbose:
            print_and_log(f"[convert-library]: {len(books_to_convert)} books need conversion to {self.target_format}")

        # Filter out source formats the user chose to ignore.
        hierarchy_of_success_formats = [format for format in self.hierarchy_of_success if format not in self.convert_ignored_formats]

        if not hierarchy_of_success_formats:
            print_and_log("[convert-library]: WARNING - No valid source formats available after applying ignored formats filter. No conversions will be performed.")
            return []

        if self.convert_ignored_formats:
            print_and_log(f"{', '.join(self.convert_ignored_formats)} in list of user-defined ignored formats for conversion. To change this, navigate to the CWA Settings panel from the Settings page in the Web UI.")

        # Will only contain a single filepath for each book without an existing file in
        # the target format in the format with the highest available conversion success
        # rate, where that filepath is allow to be converted
        to_convert = []

        for book_id in books_to_convert:
            book_formats = library_formats.get(book_id, [])
            if not book_formats:
                if self.verbose:
                    print_and_log(f"[convert-library]: Skipping book {book_id} - no formats found")
                continue
                
            # If multiple formats for a book exist, only the one with the highest
            # success rate will be converted and the rest will be left alone
            for format_ext in hierarchy_of_success_formats:
                if not format_ext or not isinstance(format_ext, str):
                    continue  # Skip invalid format extensions
                    
                # Case-insensitive format matching and file existence validation
                source_formats = []
                for filepath in book_formats:
                    if not filepath or not isinstance(filepath, str):
                        continue
                    try:
                        if (filepath.lower().endswith(f'.{format_ext.lower()}') 
                            and os.path.exists(filepath)):
                            source_formats.append(filepath)
                    except (OSError, AttributeError, UnicodeError):
                        # Skip files with problematic paths
                        if self.verbose:
                            print_and_log(f"[convert-library]: Skipping problematic file path: {filepath}")
                        continue
                if source_formats:
                    to_convert.append(source_formats[0])
                    if self.verbose:
                        print_and_log(f"[convert-library]: Selected {source_formats[0]} for conversion (format: {format_ext})")
                    break
            else:
                # No valid source format found for this book
                if self.verbose:
                    available_formats = []
                    for f in book_formats:
                        if f and os.path.exists(f):
                            try:
                                ext = os.path.splitext(f)[1][1:].lower()
                                if ext:  # Only add non-empty extensions
                                    available_formats.append(ext)
                            except (IndexError, AttributeError):
                                continue  # Skip malformed paths
                    print_and_log(f"[convert-library]: No suitable source format found for book {book_id}. Available: {available_formats}, Hierarchy: {hierarchy_of_success_formats}")

        return to_convert


    def backup(self, input_file, backup_type):
        output_path = backup_destinations.get(backup_type) or str(
            app_paths.processed_books_dir() / backup_type
        )
        try:
            os.makedirs(output_path, exist_ok=True)
            shutil.copy2(input_file, output_path)
        except Exception as e:
            print_and_log(f"[convert-library]: ERROR - The following error occurred when trying to copy {input_file} to {output_path}:\n{e}")


    def convert_library(self) -> int:
        """Convert every book in to_convert; returns how many were converted and imported."""
        converted = 0
        for file in self.to_convert:
            filename = os.path.basename(file)
            file_extension = Path(file).suffix

            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Converting {filename} from {file_extension} format to {self.target_format} format...")
            # A failed book skips empty_tmp_con_dir(), and the directory can be
            # removed from outside the run (a temp cleaner), so check before every book.
            self.ensure_tmp_conversion_dir()

            try: # Get Calibre Library Book ID from the immediate book folder (e.g., "Title (6120)")
                book_folder = os.path.basename(os.path.dirname(file))
                m = re.search(r"\((\d+)\)$", book_folder)
                book_id = m.group(1)  # type: ignore[attr-defined]
            except Exception as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) A Calibre Library Book ID could not be determined for {file}. Make sure the structure of your calibre library matches the following example:\n")
                print_and_log("Terry Goodkind/")
                print_and_log("└── Wizard's First Rule (6120)")
                print_and_log("    ├── cover.jpg")
                print_and_log("    ├── metadata.opf")
                print_and_log("    └── Wizard's First Rule - Terry Goodkind.epub")

                self.backup(file, backup_type="failed")
                self.current_book += 1
                continue

            if file_extension.lower() == ".pdf":
                from cps.services import pdf_scan
                if pdf_scan.check(file) != pdf_scan.CONVERTIBLE:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Skipping {filename}: it is a scan whose page images are too large to convert in a reasonable time. The PDF stays as it is.")
                    self.current_book += 1
                    continue

            if self.target_format == "kepub":
                convert_successful, target_filepath = self.convert_to_kepub(file, file_extension)
                if not convert_successful:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} was unsuccessful. Moving to next book...")
                    self.current_book += 1
                    continue
            else:
                try: # Convert Book to target format (target is not kepub)
                    target_filepath = f"{self.tmp_conversion_dir}{Path(file).stem}.{self.target_format}"
                    with _conversion_input(file, self.tmp_conversion_dir, self.calibre_env) as (conv_input, options):
                        self._run_streaming(["ebook-convert", conv_input, target_filepath, *options], env=self.calibre_env)

                    if self.cwa_settings['auto_backup_conversions']:
                        self.backup(file, backup_type="converted")

                    self.db.conversion_add_entry(os.path.basename(target_filepath),
                                                Path(file).suffix,
                                                self.target_format,
                                                str(self.cwa_settings["auto_backup_conversions"]))

                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} to {self.target_format} format successful!") # Removed as of V3.0.0 - Removing old version from library...
                except subprocess.CalledProcessError as e:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Conversion of {os.path.basename(file)} was unsuccessful. See the following error:\n{e}{self._output_tail(e)}")
                    self.current_book += 1
                    continue

            if self.target_format == "epub" and self.kindle_epub_fixer:
                try:
                    EPUBFixer().process(input_path=target_filepath)
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Resulting EPUB file successfully processed by CWA-EPUB-Fixer!")
                except Exception as e:
                    print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred while processing {os.path.basename(target_filepath)} with the kindle-epub-fixer. See the following error:\n{e}")

            try: # Import converted book to library. As of V3.0.0, "add_format" is used instead of "add"
                with operation(timeout=300):
                    self._run_streaming(
                        ["calibredb", "add_format", book_id, target_filepath, f"--library-path={self.library_dir}"],
                        env=self.calibre_env)

                if self.cwa_settings['auto_backup_imports']:
                    self.backup(target_filepath, backup_type="imported")

                self.db.import_add_entry(os.path.basename(target_filepath),
                                        str(self.cwa_settings["auto_backup_imports"]))

                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Import of {os.path.basename(target_filepath)} successfully completed!")
            except subprocess.CalledProcessError as e:
                output_path = os.path.join(
                    failed_backup_dir(), os.path.basename(target_filepath)
                )
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Import of {os.path.basename(target_filepath)} was not successfully completed. Converted file moved to {output_path}. See the following error:\n{e}{self._output_tail(e)}")
                try:
                    shutil.move(target_filepath, output_path)
                except Exception as e:
                    print_and_log(f"[convert-library]: ERROR - The following error occurred when trying to copy {target_filepath} to {output_path}:\n{e}")
                self.current_book += 1
                continue

            self.set_library_permissions()
            self.empty_tmp_con_dir()
            converted += 1
            self.current_book += 1
            continue

        return converted


    def convert_to_kepub(self, filepath:str ,import_format:str) -> tuple[bool, str]:
        """Kepubify is limited in that it can only convert from epub to kepub, therefore any files not already in epub need to first be converted to epub, and then to kepub"""
        # The caller passes Path(file).suffix, which keeps the dot (".epub").
        if import_format.lstrip(".").lower() == "epub":
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) File already in epub format, converting directly to kepub...")
            epub_filepath = filepath
            epub_ready = True
        else:
            print_and_log(f"\n[convert-library]: ({self.current_book}/{len(self.to_convert)}) *** NOTICE TO USER: Kepubify is limited in that it can only convert from epubs. To get around this, CWA will automatically convert other supported formats to epub using the Calibre's conversion tools & then use Kepubify to produce your desired kepubs. Obviously multi-step conversions aren't ideal so if you notice issues with your converted files, bare in mind starting with epubs will ensure the best possible results***\n")
            try: # Convert book to epub format so it can then be converted to kepub
                epub_filepath = f"{self.tmp_conversion_dir}{Path(filepath).stem}.epub"
                with _conversion_input(filepath, self.tmp_conversion_dir, self.calibre_env) as (conv_input, options):
                    self._run_streaming(["ebook-convert", conv_input, epub_filepath, *options], env=self.calibre_env)

                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(filepath, backup_type="converted")

                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Intermediate conversion of {os.path.basename(filepath)} to epub from {import_format} successful, now converting to kepub...")
                epub_ready = True
            except subprocess.CalledProcessError as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) Intermediate conversion of {os.path.basename(filepath)} to epub was unsuccessful. Cancelling kepub conversion and moving on to next file. See the following error:\n{e}{self._output_tail(e)}")
                return False, ""

        if epub_ready:
            epub_filepath = Path(epub_filepath)
            target_filepath = f"{self.tmp_conversion_dir}{epub_filepath.stem}.kepub"
            try:
                self._run_streaming(
                    ['kepubify', '--inplace', '--calibre', '--output', self.tmp_conversion_dir, epub_filepath])

                if self.cwa_settings['auto_backup_conversions']:
                    self.backup(filepath, backup_type="converted")

                self.db.conversion_add_entry(epub_filepath.stem,
                                            import_format,
                                            self.target_format,
                                            str(self.cwa_settings["auto_backup_conversions"]))

                return True, target_filepath
            except subprocess.CalledProcessError as e:
                print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) CON_ERROR: {os.path.basename(filepath)} could not be converted to kepub due to the following error:\nEXIT/ERROR CODE: {e.returncode}\n{e.stderr}")
                self.backup(epub_filepath, backup_type="failed")
                return False, ""
        else:
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred when converting the original {import_format} to epub. Cancelling kepub conversion and moving on to next file...")
            return False, ""


    def ensure_tmp_conversion_dir(self):
        """Recreate this run's working directory if something removed it mid-run."""
        if os.path.isdir(self.tmp_conversion_dir):
            return
        try:
            Path(self.tmp_conversion_dir).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            print_and_log(
                f"[convert-library]: WARN - Could not prepare the temp conversion "
                f"directory {self.tmp_conversion_dir}: {error}")
            return
        service_user.chown_to_service_user(
            self.tmp_conversion_dir, "[convert-library]:", recursive=False,
            log=print_and_log)


    def _run_streaming(self, args, env=None) -> None:
        """Run a command, stream its combined output, and raise on a non-zero exit.

        subprocess.Popen never raises CalledProcessError, so the callers wrapping
        these commands in `except subprocess.CalledProcessError` treated a failed
        command as a successful one and printed the success message anyway.
        """
        args = [str(a) for a in args]
        # Only the tail is needed to explain a failure; a verbose conversion of
        # a large PDF can print tens of thousands of lines.
        output_tail = deque(maxlen=200)
        # A Cancel that lands while the tool is being started is deferred until the
        # child is recorded in _current_child, so the handler cannot miss it. (Blocking
        # the signals instead would not work: the child inherits a blocked mask.)
        global _launching, _current_child
        _launching = True
        try:
            with subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                text=True,
                encoding='utf-8',
                errors='replace',
                start_new_session=os.name != "nt",
                **_child_ownership()
            ) as process:
                _current_child = process
                _launching = False
                if _pending_stop is not None:
                    _stop_on_sigterm(_pending_stop, None)
                try:
                    for line in process.stdout:  # Read from the combined stdout (which includes stderr)
                        output_tail.append(line)
                        if self.verbose:
                            print_and_log(line)
                        else:
                            print(line)
                finally:
                    _current_child = None
        except OSError as error:
            # A missing or unexecutable tool fails this book, not the whole run.
            raise subprocess.CalledProcessError(127, args, output=str(error), stderr=str(error)) from error
        finally:
            _launching = False
            if _pending_stop is not None:
                _stop_on_sigterm(_pending_stop, None)

        if process.returncode != 0:
            output = ''.join(output_tail)
            raise subprocess.CalledProcessError(
                process.returncode, args, output=output, stderr=output)


    @staticmethod
    def _output_tail(error, lines=20) -> str:
        """The last lines a failed command printed, for the log file. Without
        --verbose the command's own output only reaches the container's stdout."""
        output = (getattr(error, "output", None) or "").strip()
        if not output:
            return ""
        return "\n" + "\n".join(output.splitlines()[-lines:])


    def empty_tmp_con_dir(self):
        try:
            self.ensure_tmp_conversion_dir()
            files = os.listdir(self.tmp_conversion_dir)
            for file in files:
                file_path = os.path.join(self.tmp_conversion_dir, file)
                if os.path.isfile(file_path):
                    os.remove(file_path)
        except OSError:
            print_and_log(f"[convert-library]: ({self.current_book}/{len(self.to_convert)}) An error occurred while emptying {self.tmp_conversion_dir}.")


    def set_library_permissions(self):
        label = f"[convert-library]: ({self.current_book}/{len(self.to_convert)})"
        if service_user.chown_to_service_user(
            self.library_dir, label, log=print_and_log, skip_matching=True
        ):
            print_and_log(f"{label} Successfully set ownership of new files in {self.library_dir}.")


def _main():
    _acquire_lock_or_exit()

    parser = argparse.ArgumentParser(
        prog='convert-library',
        description='Made for the purpose of converting ebooks in a calibre library to the users specified target format (default epub)'
    )

    parser.add_argument('--verbose', '-v', action='store_true', required=False, dest='verbose', help='When passed, the output from the ebook-convert command will be included in what is shown to the user in the Web UI', default=False)
    args = parser.parse_args()

    logger.info(f"NextGen Convert Library Service - Run Started: {datetime.now()}\n")
    converter = LibraryConverter(args)
    if len(converter.to_convert) > 0:
        converted = converter.convert_library()
    else:
        print_and_log(f'[convert-library]: No books found in library without a copy in the target format ({converter.target_format}). Exiting now...')
        logger.info(f"\nNextGen Convert Library Service - Run Ended: {datetime.now()}")
        sys.exit(0)

    failed = len(converter.to_convert) - converted
    if failed:
        print_and_log(f"\n[convert-library]: Library conversion complete. {converted} of {len(converter.to_convert)} books converted; {failed} failed, see the errors above. Exiting now...")
    else:
        print_and_log(f"\n[convert-library]: Library conversion complete! {converted} books converted! Exiting now...")
    logger.info(f"\nNextGen Convert Library Service - Run Ended: {datetime.now()}")
    sys.exit(0)


_maintenance_fd = None


def _child_ownership():
    return {"pass_fds": (_maintenance_fd,)} if _maintenance_fd is not None and os.name != "nt" else {}


def main():
    global _maintenance_fd
    try:
        with ownership.maintenance(str(app_paths.config_dir()), wait_timeout=120) as fd:
            _maintenance_fd = fd
            try:
                return _main()
            finally:
                _maintenance_fd = None
    except (ownership.LibraryBusyError, TimeoutError, PermissionError) as error:
        print_and_log(f"[convert-library]: Library unavailable; try again after maintenance: {error}")
        logger.info(f"\nNextGen Convert Library Service - Run Failed: {datetime.now()}")
        logger.info(f"\nNextGen Convert Library Service - Run Ended: {datetime.now()}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
