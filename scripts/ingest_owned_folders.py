# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Which files under the ingest folder are ours already, not new books (#2482).

When the library lies inside the ingest folder, every book an import writes
shows up there as a new file. Importing it adds a copy, which shows up in turn,
and each round deletes the library's own file as its "source". The same goes
for the backups in the processed books folder.

Folders are compared by identity, not by name: Docker can mount one folder at
two unrelated paths. No ``cps`` import, so the watcher can ask cheaply.
"""

import os
import sqlite3
import sys
from pathlib import Path

_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import app_paths


def library_folders():
    """Every folder that holds the library's book files."""
    folders = [str(app_paths.calibre_library_dir())]
    try:
        connection = sqlite3.connect(
            Path(app_paths.app_db_path()).absolute().as_uri() + "?mode=ro", uri=True, timeout=30)
        try:
            folders.extend(connection.execute(
                "SELECT config_calibre_dir, "
                "CASE WHEN config_calibre_split THEN config_calibre_split_dir END FROM settings"
            ).fetchone() or ())
        finally:
            connection.close()
    except sqlite3.Error:
        pass  # Before first setup there is only the configured default.
    return [folder for folder in dict.fromkeys(folders) if folder]


def _same_folder(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def owning_folder(filepath, ingest_folder=None, libraries=None):
    """The library or backup folder that ``filepath`` belongs to, or None.

    Only folders from the file up to the ingest folder count, so an ingest
    folder kept inside the library works. A file lying directly in the library
    folder is new: Calibre keeps every book in a folder of its own.
    """
    ingest_folder = str(ingest_folder or app_paths.ingest_folder())
    libraries = library_folders() if libraries is None else libraries
    backups = str(app_paths.processed_books_dir())
    start = Path(os.path.abspath(filepath)).parent
    for folder in (start, *start.parents):
        if _same_folder(folder, backups):
            return backups
        for library in libraries:
            if _same_folder(folder, library):
                return None if folder == start else library
        if _same_folder(folder, ingest_folder):
            return None
    return None


if __name__ == "__main__":
    print("\n".join(library_folders()))
