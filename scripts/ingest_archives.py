# Calibre-Web-NextGen – fork of Calibre-Web-Automated
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later

"""Books packed in a ZIP, RAR or 7Z file that lands in the ingest folder (#3218).

The books are put next to the archive, where the watcher picks each one up as
if it had been dropped there by itself. So a series in one archive becomes
several books, and every import setting applies to each of them.
"""

import re
import shutil
import tempfile
import zipfile
from pathlib import Path

ARCHIVE_FORMATS = ("zip", "rar", "7z")
_COMIC = {"zip": "cbz", "rar": "cbr", "7z": "cb7"}
_IMAGES = {"jpg", "jpeg", "png", "webp", "gif", "avif", "bmp"}
# Next to a book these are notes from whoever packed it.
_NOTES = {"txt", "html", "rtf"}
# Each part arrives as a file of its own, and none of them can be opened alone.
_ONE_OF_SEVERAL = re.compile(r"\.part\d+\.rar$", re.IGNORECASE)
# Which file to convert when a book comes in several formats, none of them the target.
_BEST_FIRST = ("epub", "kepub", "azw3", "kfx", "mobi", "azw", "fb2", "fbz", "docx", "odt", "htmlz", "lit", "pdf")
_ROOM_TO_SPARE = 200 * 1024 * 1024


class ArchiveError(Exception):
    """Why nothing was taken out of the archive, in words for its administrator."""


def _suffix(name) -> str:
    return Path(name).suffix[1:].lower()


class _Archive:
    """The same few questions for three kinds of archive. The content decides
    which one it is: a RAR file named .zip is common."""

    def __init__(self, path):
        import rarfile
        import py7zr
        self.path = path
        self.encrypted = False
        if zipfile.is_zipfile(path):
            self.kind, self.file = "zip", zipfile.ZipFile(path)
            self.sizes = {i.filename: i.file_size for i in self.file.infolist() if not i.is_dir()}
            self.encrypted = any(i.flag_bits & 1 for i in self.file.infolist())
            if min((i.header_offset for i in self.file.infolist()), default=0):
                # Cut short: what opened is a book inside it, and the rest is gone.
                raise ArchiveError("This archive is incomplete or damaged")
        elif rarfile.is_rarfile(path):
            self.kind, self.file = "rar", rarfile.RarFile(path)
            self.sizes = {i.filename: i.file_size for i in self.file.infolist() if i.is_file()}
            self.encrypted = self.file.needs_password()
        elif py7zr.is_7zfile(path):
            self.kind, self.file = "7z", py7zr.SevenZipFile(path)
            self.encrypted = self.file.needs_password()
            self.sizes = {i.filename: i.uncompressed for i in self.file.list() if not i.is_directory}
        else:
            raise ArchiveError("This is not a ZIP, RAR or 7Z file, or it is damaged")

    def copy(self, names, folder):
        """Write the named files into folder and yield (name, path) for each."""
        if self.kind == "7z":
            self.file.extract(path=folder, targets=list(names))
            for name in names:
                yield name, Path(folder) / name
            return
        for number, name in enumerate(names):
            target = Path(folder) / str(number)
            with self.file.open(name) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
            yield name, target


def _is_junk(name) -> bool:
    parts = re.split(r"[/\\]", name)
    return "__MACOSX" in parts or parts[-1].startswith(".") or parts[-1].lower() == "thumbs.db"


def choose(names, formats, target=None, convert_ignored=()):
    """The files that are books.

    ``target`` is the format everything is converted to, or None. With one, a
    book that comes as EPUB and MOBI would arrive twice, so one file is taken.
    """
    books = [name for name in names if _suffix(name) in formats]
    if any(_suffix(name) not in _NOTES for name in books):
        books = [name for name in books if _suffix(name) not in _NOTES]
    if not target:
        return books

    order = (target, *_BEST_FIRST)

    def rank(name):
        return order.index(_suffix(name)) if _suffix(name) in order else len(order)

    best = {}
    for name in books:
        if _suffix(name) in convert_ignored:
            continue
        book = name[:-len(_suffix(name)) - 1].lower()
        if book not in best or rank(name) < rank(best[book]):
            best[book] = name
    return [name for name in books if _suffix(name) in convert_ignored or name in best.values()]


def _free_path(folder, name) -> Path:
    name = Path(name)
    path = Path(folder) / name.name
    number = 2
    while path.exists() or path.with_name(path.name + ".part").exists():
        path = Path(folder) / f"{name.stem} ({number}){name.suffix}"
        number += 1
    return path


def unpack(path, formats, tmp_dir, *, target=None, convert_ignored=(), before_landing=None):
    """Put the books of an archive in the archive's own folder.

    Returns their paths and whether a second format of a book was left out.
    ``before_landing(path)`` runs before a book gets the name the watcher
    reacts to. Raises ArchiveError when there is nothing to import.
    """
    path = Path(path)
    if _ONE_OF_SEVERAL.search(path.name):
        raise ArchiveError("This archive is split over several files. Unpack it yourself and import the books")
    folder = path.parent
    landing = []
    try:
        archive = _Archive(path)
        if archive.encrypted:
            raise ArchiveError("This archive has a password")
        names = [name for name, size in archive.sizes.items() if size and not _is_junk(name)]
        if archive.kind == "zip" and "mimetype" in names and "META-INF/container.xml" in names:
            whole = "epub"
        elif names and any(_suffix(name) in _IMAGES for name in names) and all(
                _suffix(name) in _IMAGES or name.lower().endswith("comicinfo.xml") for name in names):
            whole = _COMIC[archive.kind]
        else:
            whole = None

        if whole:  # The archive is itself the book, under another name.
            books, found = [], []
            size = path.stat().st_size
        else:
            found = choose(names, formats)
            books = choose(names, formats, target, convert_ignored)
            if not books:
                raise ArchiveError("There is no book in this archive")
            size = sum(archive.sizes[name] for name in books) * 2  # once in tmp_dir, once beside the archive
        if shutil.disk_usage(folder).free < size + _ROOM_TO_SPARE:
            raise ArchiveError("There is not enough free space to unpack this archive")

        def land(source, name):
            goal = _free_path(folder, name)
            unfinished = goal.with_name(goal.name + ".part")  # the watcher leaves these alone
            landing.append((unfinished, goal))
            shutil.copyfile(source, unfinished)

        if whole:
            land(path, f"{path.stem}.{whole}")
        with tempfile.TemporaryDirectory(dir=tmp_dir) as work:
            for name, copied in (archive.copy(books, work) if books else ()):
                land(copied, re.split(r"[/\\]", name)[-1])
                copied.unlink()
        for unfinished, goal in landing:
            if before_landing:
                before_landing(goal)
            unfinished.rename(goal)
        return [goal for _, goal in landing], len(found) > len(books)
    except ArchiveError:
        raise
    except Exception as error:
        raise ArchiveError(f"This archive could not be unpacked: {error}") from error
    finally:
        for unfinished, _ in landing:
            unfinished.unlink(missing_ok=True)
