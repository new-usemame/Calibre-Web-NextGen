# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""A library inside the ingest folder must not be imported into itself (#2482).

Measured on a container set up that way: one book became ten within a minute
of a restart, and half of them had lost their file.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


class Install:
    def __init__(self, root, monkeypatch):
        self.root = root
        self.config = root / "config"
        self.config.mkdir()
        self.env = {"CALIBRE_DBPATH": str(self.config)}
        self.monkeypatch = monkeypatch

    def folders(self, ingest, library, processed=None, split=None):
        for name, folder in (("CWA_INGEST_FOLDER", ingest), ("CWA_CALIBRE_LIBRARY_DIR", library),
                             ("CWA_PROCESSED_BOOKS_DIR", processed or self.config / "processed_books")):
            folder.mkdir(parents=True, exist_ok=True)
            self.env[name] = str(folder)
        with sqlite3.connect(self.config / "app.db") as connection:
            connection.execute("CREATE TABLE settings (config_calibre_dir, config_calibre_split, config_calibre_split_dir)")
            connection.execute("INSERT INTO settings VALUES (?, ?, ?)",
                               (str(library), bool(split), str(split) if split else None))
        self.ingest = ingest

    def book(self, *parts):
        path = self.ingest.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"book")
        return path

    def swept(self):
        """The files a service start hands to the importer."""
        log = self.root / "handed-over"
        log.write_text("")
        stub = self.root / "processor.sh"
        stub.write_text('#!/usr/bin/env bash\nprintf "%s\\n" "$1" >> "$HANDED_OVER"\n')
        stub.chmod(0o755)
        output = subprocess.run(
            ["bash", "-c", f'source "{SCRIPTS}/services/cwa-ingest-service.sh"; startup_ingest_sweep'],
            env={**os.environ, **self.env, "HANDED_OVER": str(log),
                 "CWA_PYTHON": sys.executable,
                 "CWA_INGEST_SERVICE_TEST_MODE": "1",
                 "CWA_INGEST_PROCESSOR_CMD": str(stub),
                 "CWA_INGEST_POST_BATCH_CMD": "true",
                 "CWA_INGEST_PROCESSING_DIR": str(self.root / "processing"),
                 "CWA_INGEST_RECENT_DIR": str(self.root / "recent"),
                 "CWA_INGEST_BATCH_LAST_SUCCESS_FILE": str(self.root / "success"),
                 "CWA_INGEST_STABLE_CHECKS": "2", "CWA_INGEST_STABLE_CONSEC_MATCH": "2",
                 "CWA_INGEST_STABLE_INTERVAL": "0.05"},
            capture_output=True, text=True, timeout=60).stdout
        return set(log.read_text().splitlines()), output

    def refused(self, path):
        """Whether the importer itself leaves the file alone, as a manual refresh needs."""
        import ingest_owned_folders
        for name, value in self.env.items():
            self.monkeypatch.setenv(name, value)
        return ingest_owned_folders.owning_folder(path) is not None

    def check(self, new, ours):
        handed_over, output = self.swept()
        assert handed_over == {str(path) for path in new}
        assert {path: self.refused(path) for path in (*new, *ours)} == {
            **dict.fromkeys(new, False), **dict.fromkeys(ours, True)}
        assert output.count("lies inside the ingest folder") == (1 if ours else 0)


@pytest.fixture
def install(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return Install(tmp_path, monkeypatch)


def test_library_and_backups_inside_the_ingest_folder_are_left_alone(install):
    books = install.root / "books"
    install.folders(books, books / "library", processed=books / "processed")
    install.check(
        new=[install.book("new.epub"), install.book("Some Author", "new.epub")],
        ours=[install.book("library", "Author", "Title (1)", "Title - Author.epub"),
              install.book("library", "Author", "Title (2)", "Title - Author.epub"),
              install.book("processed", "imported", "Title.epub")])


def test_the_library_is_recognised_under_another_name(install):
    """Docker can mount one folder at two paths; a link stands in for that here."""
    books = install.root / "books"
    books.joinpath("library").mkdir(parents=True)
    elsewhere = install.root / "calibre-library"
    elsewhere.symlink_to(books / "library")
    install.folders(books, elsewhere)
    install.check(new=[install.book("new.epub")],
                  ours=[install.book("library", "Author", "Title (1)", "Title.epub")])


def test_one_folder_for_both_still_takes_uploads(install):
    """Uploads land in the folder itself, where Calibre never keeps a book."""
    books = install.root / "books"
    install.folders(books, books)
    install.check(new=[install.book("new_1_upload.epub")],
                  ours=[install.book("Author", "Title (1)", "Title.epub")])


def test_a_split_library_counts_too(install):
    books = install.root / "books"
    install.folders(books, install.root / "database", split=books / "files")
    install.check(new=[install.book("new.epub")],
                  ours=[install.book("files", "Author", "Title (1)", "Title.epub")])


def test_an_ingest_folder_inside_the_library_works_as_before(install):
    library = install.root / "library"
    install.folders(library / "ingest", library)
    install.check(new=[install.book("new.epub"), install.book("Author", "new.epub")], ours=[])


def test_a_line_break_in_a_name_does_not_hang_the_watcher(install):
    """Such a name can reach the check in pieces, the second without a folder."""
    books = install.root / "books"
    install.folders(books, books / "library")
    install.book("one\ntwo.epub")
    subprocess.run(["bash", "-c", f'source "{SCRIPTS}/services/cwa-ingest-service.sh"; has_pending_ingest_files; true'],
                   env={**os.environ, **install.env, "CWA_INGEST_SERVICE_TEST_MODE": "1"},
                   capture_output=True, timeout=20, check=True)


def test_the_importer_does_not_touch_a_library_book(install):
    """The processor run by itself, without the watcher in front of it."""
    books = install.root / "books"
    install.folders(books, books / "library")
    book = install.book("library", "Author", "Title (1)", "Title.epub")
    result = subprocess.run([sys.executable, str(SCRIPTS / "ingest_processor.py"), str(book)],
                            env={**os.environ, **install.env}, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "Leaving" in result.stdout
    assert book.read_bytes() == b"book"
