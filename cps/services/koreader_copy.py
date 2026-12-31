# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The copy of a book a KOReader device gets.

KOReader shows the title, authors, series, tags and cover the file itself
holds. When the library says something else, the EPUB goes out with the
library's details written into it (the "Embed metadata" setting). Only the
package document and the cover image change: every chapter keeps its bytes and
its number, so places and highlights still match. A file that already agrees goes as it is.

The plugin knows a downloaded book by its checksum, and downloads it again when
the manifest names another one. So the server remembers which copy it sent to
which device (``ub.KOReaderSentCopy``), and the manifest describes that copy
until the library's file or details change.
"""

import hashlib
import json
import os
import posixpath
import zipfile
from dataclasses import dataclass
from functools import partial
from typing import Optional
from uuid import uuid4

from flask import send_from_directory
from lxml import etree

from .. import db, isoLanguages, logger, ub
from ..epub_helper import OPF, PURL, get_content_opf, rewrite_zip_members
from ..file_helper import get_temp_dir
from . import koreader_library, parallel, user_cover

log = logger.create()

# A copy is written before its first byte is sent, and the plugin waits only so
# long for that. A bigger file goes as it is.
MAX_BYTES = 200 * 1024 * 1024
_ALIKE = 10  # mean difference per colour channel, of 255


@dataclass(frozen=True)
class Details:
    title: str
    authors: tuple
    series: Optional[str]
    series_index: Optional[float]
    tags: tuple
    languages: tuple
    cover: Optional[str]


@dataclass(frozen=True)
class Copy:
    path: str
    checksum: Optional[str]
    size: int
    temporary: bool = False

    def discard(self):
        if self.temporary:
            try:
                os.remove(self.path)
            except OSError as error:
                log.warning("Could not remove %s: %s", self.path, error)


# ---------------------------------------------------------------------------
# What the library says
# ---------------------------------------------------------------------------

def _covers(user_id, rows, library_root):
    """The cover file of each book: the reader's own, else the library's."""
    own = user_cover.overrides_for_user(user_id, rows)
    covers = {}
    for book_id, row in rows.items():
        path = user_cover.path_for_row(own[book_id]) if book_id in own else None
        if not path or not os.path.isfile(path):
            path = (koreader_library.inside_library(library_root, row.path, "cover.jpg")
                    if row.has_cover and row.path else None)
        covers[book_id] = path
    return covers


def _languages(cdb, ids):
    codes = {}
    link = db.books_languages_link
    for chunk in koreader_library._chunks(ids):
        for book_id, code in (cdb.session.query(link.c.book, db.Languages.lang_code)
                              .join(db.Languages, db.Languages.id == link.c.lang_code)
                              .filter(link.c.book.in_(chunk))):
            codes.setdefault(book_id, []).append(code)
    return codes


def versions(cdb, ids, *, user_id, library_root):
    """A digest per book of the details a copy carries."""
    rows = koreader_library._book_rows(cdb, ids)
    authors = koreader_library._authors(cdb, ids)
    series = koreader_library._series(cdb, ids)
    tags = koreader_library._tags(cdb, ids)
    languages = _languages(cdb, ids)
    found = {}
    for book_id, cover in _covers(user_id, rows, library_root).items():
        row = rows[book_id]
        try:
            stat = os.stat(cover) if cover else None
        except OSError:
            stat = None
        found[book_id] = _digest([
            row.title, sorted(authors.get(book_id, ())), series.get(book_id),
            str(row.series_index) if series.get(book_id) else None,
            list(tags.get(book_id, ())), sorted(languages.get(book_id, ())),
            [stat.st_size, stat.st_mtime_ns] if stat else None])
    return found


def _digest(value):
    return hashlib.md5(json.dumps(value, ensure_ascii=True).encode("ascii"),
                       usedforsecurity=False).hexdigest()


def _details(book, *, user_id, library_root):
    order = [name.strip() for name in (book.author_sort or "").split("&")]
    return Details(
        title=book.title or "",
        authors=tuple(author.name.replace("|", ",") for author in sorted(
            book.authors, key=lambda author: (
                order.index(author.sort) if author.sort in order else len(order), author.id))),
        series=book.series[0].name if book.series else None,
        series_index=float(book.series_index or 1.0) if book.series else None,
        tags=tuple(koreader_library.tag_order(tag.name for tag in book.tags)),
        languages=tuple(language.lang_code for language in book.languages),
        cover=_covers(user_id, {book.id: book}, library_root)[book.id],
    )


# ---------------------------------------------------------------------------
# Writing it into the file
# ---------------------------------------------------------------------------

def _local(element):
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else None


def _text(element):
    return " ".join("".join(element.itertext()).split())


def _all(metadata, name):
    return [element for element in metadata if _local(element) == name]


def _refining(metadata, element):
    ident = element.get("id")
    return [meta for meta in _all(metadata, "meta")
            if ident and meta.get("refines") == "#" + ident]


def _replace(metadata, old, name, values):
    """Put one ``dc:name`` per value where the old ones were."""
    at = metadata.index(old[0]) if old else len(metadata)
    for element in old:
        for gone in _refining(metadata, element) + [element]:
            metadata.remove(gone)
    for offset, value in enumerate(values):
        new = etree.Element(PURL + name)
        new.text = value
        metadata.insert(min(at + offset, len(metadata)), new)


def _is_author(metadata, creator):
    role = creator.get(OPF + "role") or next(
        (_text(meta) for meta in _refining(metadata, creator)
         if meta.get("property") == "role"), None)
    return role in (None, "", "aut")


def _file_series(metadata):
    """The series KOReader reads from the file, and the elements that say it."""
    named = {}
    elements = []
    for meta in _all(metadata, "meta"):
        if meta.get("name") in ("calibre:series", "calibre:series_index"):
            named.setdefault(meta.get("name"), meta.get("content"))
            elements.append(meta)
    name, index = named.get("calibre:series"), named.get("calibre:series_index")
    for meta in _all(metadata, "meta"):
        if meta.get("property") != "belongs-to-collection":
            continue
        refining = _refining(metadata, meta)
        if name is None:
            name = _text(meta)
            index = next((_text(item) for item in refining
                          if item.get("property") == "group-position"), None)
        elements += [meta] + refining
    try:
        index = float(index) if index is not None else 1.0
    except ValueError:
        index = None
    return (name or None), index, elements


def _language(code):
    """One spelling per language: ``en``, ``eng`` and ``en-US`` are the same."""
    code = (code or "").strip().lower().replace("_", "-").split("-")[0]
    try:
        found = isoLanguages.get(part3=code) if len(code) == 3 else isoLanguages.get(part1=code)
        return getattr(found, "part1", None) or getattr(found, "part3", None) or code
    except KeyError:
        return code


def write_details(package, details):
    """Make the package document say what the library says."""
    metadata = next(element for element in package if _local(element) == "metadata")

    titles = _all(metadata, "title")
    if details.title and (not titles or _text(titles[0]) != " ".join(details.title.split())):
        if titles:
            for child in list(titles[0]):
                titles[0].remove(child)
            titles[0].text = details.title
        else:
            _replace(metadata, [], "title", [details.title])

    authors = [creator for creator in _all(metadata, "creator") if _is_author(metadata, creator)]
    if details.authors and [_text(creator) for creator in authors] != [
            " ".join(name.split()) for name in details.authors]:
        _replace(metadata, authors, "creator", details.authors)

    subjects = _all(metadata, "subject")
    tags = {part.strip().casefold() for subject in subjects for part in _text(subject).split(",")}
    if tags - {""} != {part.strip().casefold() for tag in details.tags for part in tag.split(",")} - {""}:
        _replace(metadata, subjects, "subject", details.tags)

    languages = _all(metadata, "language")
    if details.languages and _language(_text(languages[0]) if languages else None) not in {
            _language(code) for code in details.languages}:
        _replace(metadata, languages, "language", [_language(code) for code in details.languages])

    name, index, elements = _file_series(metadata)
    if (name, index if name else None) != (details.series, details.series_index):
        for element in elements:
            if element.getparent() is metadata:
                metadata.remove(element)
        if details.series:
            # KOReader reads the index only after the name.
            for key, value in (("calibre:series", details.series),
                               ("calibre:series_index", "%g" % details.series_index)):
                etree.SubElement(metadata, OPF + "meta", name=key, content=value)


def _thumbnail(source):
    from PIL import Image
    with Image.open(source) as image:
        image.draft("RGB", (64, 96))
        return image.convert("RGB").resize((16, 24)).tobytes()


def _declare_cover(package, href):
    """Name ``href`` the book's cover. It gets no page: a page would move every
    place in the book, and KOReader needs only the image."""
    parts = {_local(element): element for element in package}
    used = {element.get("id") for element in package.iter() if isinstance(element.tag, str)}
    ident = next(name for name in ("cwng-cover", "cwng-cover-%s" % uuid4()) if name not in used)
    item = etree.SubElement(parts["manifest"], OPF + "item", id=ident, href=href)
    item.set("media-type", "image/jpeg")
    if (package.get("version") or "").startswith("3"):
        item.set("properties", "cover-image")
    for meta in _all(parts["metadata"], "meta"):
        if meta.get("name") == "cover":
            parts["metadata"].remove(meta)
    etree.SubElement(parts["metadata"], OPF + "meta", name="cover", content=ident)


def _new_cover(path, cover, package, package_name):
    """``{member: bytes}`` when the file shows another cover than the library."""
    if not cover or not os.path.isfile(cover):
        return {}
    with open(cover, "rb") as handle:
        jpeg = handle.read()
    if not jpeg.startswith(b"\xff\xd8"):
        return {}
    name, extension = user_cover._cover_member(path) or (None, None)
    if extension not in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"):
        href = "cwng-cover.jpg"
        _declare_cover(package, href)
        return {posixpath.join(posixpath.dirname(package_name), href): jpeg}
    with zipfile.ZipFile(path) as archive, archive.open(name) as held:
        old, new = _thumbnail(held), _thumbnail(cover)
    if sum(abs(a - b) for a, b in zip(old, new)) <= _ALIKE * len(old):
        return {}
    return {name: jpeg if extension in (".jpg", ".jpeg")
            else user_cover._encode_for_member(cover, extension)}


def write_copy(path, details, directory):
    """The path of a copy that says what the library says, or None when the
    file already does."""
    package, name = get_content_opf(path)
    before = etree.tostring(package)
    write_details(package, details)
    try:
        replacements = _new_cover(path, details.cover, package, name)
    except Exception as error:
        log.warning("KOReader copy of %s keeps its cover: %s", path, error)
        replacements = {}
    if etree.tostring(package) != before:
        replacements[name] = etree.tostring(package, xml_declaration=True, encoding="utf-8")
    if not replacements:
        return None
    destination = os.path.join(directory, "%s.epub" % uuid4())
    try:
        rewrite_zip_members(path, destination, replacements)
    except Exception:
        if os.path.exists(destination):
            os.remove(destination)
        raise
    return destination


# ---------------------------------------------------------------------------
# Which copy a device has
# ---------------------------------------------------------------------------

def prepare(cdb, book, book_format, path, *, user_id, device_id, library_root, embed):
    """The file to send this device, remembered as the one it has.

    A device that did not say which one it is gets the library's file: the
    server could not tell it later that its copy is still the right one.
    """
    size, checksum = koreader_library.file_facts(path)
    original = Copy(path, checksum, size)
    if device_id is None or not checksum:
        return original
    copy = original
    try:
        version = versions(cdb, {book.id}, user_id=user_id, library_root=library_root)[book.id]
        if embed and book_format.upper() == "EPUB" and size <= MAX_BYTES:
            details = _details(book, user_id=user_id, library_root=library_root)
            made = parallel.run_blocking(partial(write_copy, path, details, get_temp_dir()))
            if made:
                from ..progress_syncing.checksums.koreader import calculate_koreader_partial_md5
                copy = Copy(made, calculate_koreader_partial_md5(made), os.path.getsize(made),
                            temporary=True)
        ub.session.merge(ub.KOReaderSentCopy(
            device_id=device_id, book_id=book.id, source=checksum, version=version,
            checksum=copy.checksum, size=copy.size))
        ub.session.commit()
        return copy
    except Exception:
        ub.session.rollback()
        copy.discard()
        log.warning("KOReader gets the library's own file of book %s", book.id, exc_info=True)
        return original


def _sent(device_id, ids=None):
    query = ub.session.query(ub.KOReaderSentCopy).filter(
        ub.KOReaderSentCopy.device_id == device_id)
    if ids is None:
        return query.filter(ub.KOReaderSentCopy.checksum != ub.KOReaderSentCopy.source).all()
    return [row for chunk in koreader_library._chunks(ids)
            for row in query.filter(ub.KOReaderSentCopy.book_id.in_(chunk))]


def send(copy, filename):
    """The response with the copy in it. A temporary one is gone afterwards."""
    response = send_from_directory(os.path.dirname(copy.path), os.path.basename(copy.path),
                                   as_attachment=True, download_name=filename)
    if copy.temporary:
        # Handed straight to the web server, a file response is never closed.
        response.direct_passthrough = False
        response.call_on_close(copy.discard)
    if copy.checksum:
        response.headers["X-CWNG-Checksum"] = copy.checksum
    return response


def revision(device_id, manifest_revision):
    """The manifest's revision for a device that holds rewritten copies.

    The plugin plans from the manifest it kept while the revision stays the
    same, and that one still names the library's file.
    """
    rows = _sent(device_id)
    if not rows:
        return manifest_revision
    return _digest([manifest_revision, sorted((row.book_id, row.checksum) for row in rows)])[:24]


def describe(cdb, entries, *, user_id, device_id, library_root, embed):
    """Name, for each listed book, the copy this device was sent."""
    listed = {entry["book_id"]: entry for entry in entries if entry.get("checksum")}
    rows = _sent(device_id, listed)
    if not rows:
        return
    now = versions(cdb, {row.book_id for row in rows}, user_id=user_id, library_root=library_root)
    for row in rows:
        entry = listed[row.book_id]
        if row.source != entry["checksum"]:
            continue  # another file in the library: it is named, and fetched
        changed = embed and entry["format"] == "EPUB" and row.version != now.get(row.book_id)
        if not changed:
            entry["checksum"], entry["size"] = row.checksum, row.size
        elif row.checksum == row.source:
            # Sent as it was, and the library says something else since. Only a
            # name the device does not know makes it ask for the new copy.
            entry["checksum"] = _digest([row.source, now.get(row.book_id)])
