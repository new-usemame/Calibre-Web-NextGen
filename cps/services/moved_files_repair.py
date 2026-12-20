# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Find books whose files are on disk, but not where the catalog says (#2073).

Renaming a book moves its folder and files first and saves the new place
second. A save that fails moves the files back, but a server that dies in
between, or loses the drive holding ``metadata.db``, leaves the files at the
new place and the catalog at the old one. The book then exists and can't be
opened.

Every book folder ends in the book's id, "Title (886)", so a folder that moved
can be found again. The scan only proposes; an admin confirms each book. A
repair changes the catalog and never touches a file, and it is worked out again
from the disk when it is confirmed.

An id can be used again after the newest book is deleted, so a leftover folder
may belong to another book. ``metadata.opf`` holds the book's uuid: another
uuid rules the folder out, the same uuid makes the match certain, and without
the file the admin is told to look.
"""

from __future__ import annotations

import errno
import os
import re
import stat
import time
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from lxml import etree

FOUND = "found"
SEVERAL = "several"
MISSING = "missing"
UNREADABLE = "unreadable"

_FOLDER_ID = re.compile(r"\((\d+)\)$")
_OPF_LIMIT = 1024 * 1024


class LibraryUnavailable(OSError):
    """The books folder can't be read, so nothing can be said about any book."""


@dataclass(frozen=True)
class CatalogBook:
    book_id: int
    title: str
    path: str
    uuid: str
    files: tuple[tuple[str, str], ...]  # (format, file name without extension)


@dataclass(frozen=True)
class Finding:
    book: CatalogBook
    state: str
    folder: str | None = None
    names: Mapping[str, str] = field(default_factory=dict)  # format -> name on disk
    lost: tuple[str, ...] = ()  # formats with no file in that folder
    certain: bool = False
    opf_uuid: str | None = None


def _unavailable(ex: OSError) -> bool:
    """Whether an error is about the drive, rather than about one folder."""
    return ex.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EACCES, errno.EPERM,
                            errno.ENAMETOOLONG, errno.EINVAL)


def _directory(path: str) -> bool:
    info = os.lstat(path)
    # Windows junctions can redirect a directory without being symlinks.
    return stat.S_ISDIR(info.st_mode) and not (
        os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _folders(path: str) -> list[str]:
    with os.scandir(path) as entries:
        return [entry.name for entry in entries if entry.is_dir(follow_symlinks=False)
                and (os.name != "nt" or _directory(entry.path))]


def _component(name: str) -> bool:
    """One name below the library root, including on Windows."""
    return (name not in ("", ".", "..") and "/" not in name and "\\" not in name
            and "\x00" not in name and not os.path.splitdrive(name)[0])


def check_library(books_root: str) -> None:
    """Raise LibraryUnavailable unless the books folder is there and has folders in it.

    A drive that isn't mounted often leaves an empty folder behind, and against
    that every book looks lost.
    """
    try:
        if _directory(os.path.normpath(books_root)) and _folders(books_root):
            return
    except OSError as ex:
        raise LibraryUnavailable(str(ex)) from ex
    raise LibraryUnavailable("no book folders in {}".format(books_root))


class _Disk:
    """What is on disk under the books folder, read once per scan."""

    def __init__(self, books_root: str):
        self.root = books_root
        self._by_id: dict[int, list[str]] | None = None

    def files(self, folder: str) -> set[str] | None:
        """File names in a book folder, or None when there is no such folder."""
        try:
            # scandir follows links in its path, including intermediate folders.
            path = self.root
            for part in folder.split("/"):
                if not _component(part):
                    return None
                path = os.path.join(path, part)
                if not _directory(path):
                    return None
            with os.scandir(path) as entries:
                files = set()
                for entry in entries:
                    if entry.is_symlink():
                        return None
                    if entry.is_file(follow_symlinks=False):
                        files.add(entry.name)
                return files
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as ex:
            if _unavailable(ex):
                raise LibraryUnavailable(str(ex)) from ex
            raise

    def opens(self, folder: str, file: str) -> bool:
        """Whether a file opens under this name though the folder lists another spelling.

        macOS and Windows drives don't tell upper from lower case, and macOS
        not one form of an accented letter from the other.
        """
        try:
            return stat.S_ISREG(os.lstat(os.path.join(self.root, folder, file)).st_mode)
        except OSError:
            return False

    def folders_for(self, book_id: int) -> list[str]:
        if self._by_id is None:
            self._by_id = {}
            try:
                for author in _folders(self.root):
                    try:
                        titles = _folders(os.path.join(self.root, author))
                    except OSError as ex:
                        if _unavailable(ex):
                            raise
                        continue
                    for title in titles:
                        match = _FOLDER_ID.search(title)
                        if match:
                            self._by_id.setdefault(int(match.group(1)), []).append(
                                "{}/{}".format(author, title))
            except OSError as ex:
                raise LibraryUnavailable(str(ex)) from ex
        return self._by_id.get(book_id, [])

    def uuid_in(self, folder: str) -> str | None:
        path = os.path.join(self.root, folder, "metadata.opf")
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(info.st_mode):
            raise OSError("metadata.opf is not a regular file")

        def open_opf(path, flags):
            return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))

        with open(path, "rb", opener=open_opf) as opf:
            raw = opf.read(_OPF_LIMIT + 1)
        if len(raw) > _OPF_LIMIT:
            raise OSError("metadata.opf is too large to verify")
        try:
            root = etree.fromstring(raw, etree.XMLParser(
                resolve_entities=False, load_dtd=False, no_network=True))
        except etree.XMLSyntaxError as exc:
            raise OSError("Invalid metadata.opf") from exc
        if root.getroottree().docinfo.doctype:
            raise OSError("Unexpected DTD in metadata.opf")

        uuids = set()
        for identifier in root.findall("./{*}metadata/{*}identifier"):
            scheme = identifier.get("{http://www.idpf.org/2007/opf}scheme", identifier.get("scheme", ""))
            value = (identifier.text or "").strip().lower()
            if scheme.strip().lower() == "uuid" or value.startswith("urn:uuid:"):
                uuid = value.removeprefix("urn:uuid:")
                if not uuid or len(identifier):
                    raise OSError("Invalid UUID in metadata.opf")
                uuids.add(uuid)
        if len(uuids) > 1:
            raise OSError("Conflicting UUIDs in metadata.opf")
        return next(iter(uuids), None)


def _match_files(book: CatalogBook, folder: str, files: set[str], disk: _Disk):
    """``(names, lost, several)``: where each format's file is in one folder.

    ``names`` holds every format that was found, under its name on disk. A
    format whose own file is gone takes the folder's only other file of that
    type; with two of them there is no telling which.
    """
    names: dict[str, str] = {}
    lost: list[str] = []
    several = False
    for file_format, name in book.files:
        extension = "." + file_format.lower()
        if name + extension in files or (files and disk.opens(folder, name + extension)):
            names[file_format] = name
            continue
        others = [file[:-len(extension)] for file in files if file.endswith(extension)]
        if len(others) == 1:
            names[file_format] = others[0]
        else:
            lost.append(file_format)
            several = several or len(others) > 1
    return names, tuple(lost), several


def _candidate(book: CatalogBook, disk: _Disk, folder: str, names, lost) -> Finding | None:
    """Check identity only once a repair is possible, even for a rename in place."""
    try:
        uuid = disk.uuid_in(folder)
    except OSError:
        return Finding(book, UNREADABLE)
    certain = bool(uuid and book.uuid and uuid == book.uuid.lower())
    if uuid and book.uuid and not certain:
        return None
    return Finding(book, FOUND, folder, names, lost, certain=certain, opf_uuid=uuid)


def examine(book: CatalogBook, disk: _Disk) -> Finding | None:
    """What is wrong with one book's place in the catalog, or None."""
    if not book.files:
        return None
    if any(not _component(name + "." + fmt.lower()) for fmt, name in book.files):
        return Finding(book, UNREADABLE)
    unreadable = None
    try:
        here = disk.files(book.path)
        names, lost, several = _match_files(book, book.path, here or set(), disk)
        if names:
            if all(names.get(file_format, name) == name for file_format, name in book.files):
                return Finding(book, SEVERAL if several else MISSING, book.path, {}, lost) if lost else None
            candidate = _candidate(book, disk, book.path, names, lost)
            if candidate and candidate.state == FOUND:
                return candidate
            unreadable = candidate

        candidates = []
        for folder in disk.folders_for(book.book_id):
            if folder == book.path:
                continue
            found, gone, __ = _match_files(book, folder, disk.files(folder) or set(), disk)
            if not found:
                continue
            candidate = _candidate(book, disk, folder, found, gone)
            if candidate is None:
                continue
            if candidate.state == UNREADABLE:
                unreadable = candidate
            else:
                candidates.append(candidate)
    except PermissionError:
        return Finding(book, UNREADABLE)
    certain = [finding for finding in candidates if finding.certain]
    candidates = certain or candidates
    if len(candidates) == 1:
        return candidates[0]
    if candidates or several:
        return Finding(book, SEVERAL)
    return unreadable or Finding(book, MISSING, lost=tuple(file_format for file_format, __ in book.files))


def scan(books: Sequence[CatalogBook], books_root: str, *, seconds: float | None = None):
    """``(findings, checked)``; stops early after ``seconds``, at least one book on."""
    check_library(books_root)
    disk = _Disk(books_root)
    started = time.monotonic()
    findings = []
    checked = 0
    for book in books:
        finding = examine(book, disk)
        checked += 1
        if finding:
            findings.append(finding)
        if seconds is not None and time.monotonic() - started > seconds:
            break
    # Read once more: a drive that went away halfway makes every later book look lost.
    check_library(books_root)
    return findings, checked


def catalog_books(session, *, after: int = 0, limit: int | None = None,
                  ids: Iterable[int] | None = None) -> list[CatalogBook]:
    """Books in id order, with the file names the catalog holds for them."""
    from .. import db

    query = session.query(db.Books.id, db.Books.title, db.Books.path, db.Books.uuid)
    if ids is not None:
        query = query.filter(db.Books.id.in_(list(ids)))
    else:
        query = query.filter(db.Books.id > after)
    query = query.order_by(db.Books.id)
    if limit:
        query = query.limit(limit)
    rows = query.all()
    files: dict[int, list[tuple[str, str]]] = {}
    if rows:
        data = session.query(db.Data.book, db.Data.format, db.Data.name)
        data = (data.filter(db.Data.book.in_([row.id for row in rows])) if ids is not None
                else data.filter(db.Data.book.between(rows[0].id, rows[-1].id)))
        for book_id, file_format, name in data.order_by(db.Data.id):
            files.setdefault(book_id, []).append((file_format, name))
    return [CatalogBook(row.id, row.title, row.path or "", row.uuid or "",
                        tuple(files.get(row.id, ()))) for row in rows]


def without_shared_folders(session, findings: Sequence[Finding]) -> list[Finding]:
    """Don't offer a folder that is already another book's in the catalog."""
    from .. import db

    moved = [finding.folder for finding in findings
             if finding.state == FOUND and finding.folder != finding.book.path]
    taken: set[str] = set()
    for start in range(0, len(moved), 500):
        taken.update(path for (path,) in session.query(db.Books.path).filter(
            db.Books.path.in_(moved[start:start + 500])))
    return [Finding(finding.book, SEVERAL)
            if finding.state == FOUND and finding.folder != finding.book.path and finding.folder in taken
            else finding for finding in findings]


def apply(session, findings: Sequence[Finding], *, write_lock, on_fixed) -> list[int]:
    """Point the catalog at the files that were found, and commit.

    A book that was edited since ``findings`` were made is left alone. Returns
    the ids that were changed.
    """
    from .. import db, helper, logger

    fixed = []
    try:
        with write_lock():
            for finding in findings:
                book = (session.query(db.Books).filter(db.Books.id == finding.book.book_id)
                        .populate_existing().one_or_none())
                if book is None or finding.state != FOUND:
                    continue
                data = (session.query(db.Data).filter(db.Data.book == book.id)
                        .populate_existing().order_by(db.Data.id).all())
                if (book.uuid or "") != finding.book.uuid:
                    continue
                if (book.path or "") != finding.book.path or tuple(
                        (row.format, row.name) for row in data) != finding.book.files:
                    continue
                book.path = finding.folder
                for row in data:
                    row.name = finding.names.get(row.format, row.name)
                helper.mark_book_modified(book)
                fixed.append(book.id)
            session.commit()
    except Exception:
        session.rollback()
        raise
    for book_id in fixed:
        try:
            on_fixed(book_id)
        except Exception as ex:
            logger.create().warning("Files of book %s found again, but its cover cache wasn't cleared: %s",
                                    book_id, ex)
    return fixed
