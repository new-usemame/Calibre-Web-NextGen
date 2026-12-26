# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.
"""EPUB copies with pictures a CrossPoint e-reader can show (#3170).

CrossPoint runs on pocket readers (Xteink X3 and X4 and similar) with a small
grayscale screen and a few hundred kilobytes of memory. Its firmware refuses a
picture above 8 megapixels, shows a progressive JPEG at an eighth of its
detail, and decodes only JPEG, PNG and GIF, so a WebP picture is missing from
the page. This module rewrites those pictures, and any that are larger than
the screen, and leaves everything else in the book byte for byte as it was.

The text is not touched on purpose. CrossPoint's Calibre plugin also splits
long paragraphs and chapters, but current firmware lays both out in steps, as
its own built-in optimizer relies on. A split would renumber the chapters and
paragraphs that reading positions and highlights point to, and so move them on
every other device of the account.
"""

import hashlib
import io
import os
import posixpath
import re
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from html import escape, unescape
from uuid import uuid4
from urllib.parse import quote, unquote

from .. import logger
from ..fs import FileSystem
from . import parallel

log = logger.create()

USER_AGENT_PREFIXES = (
    "CrossPoint-ESP32",
    "CrossInk-ESP32",
    "InkPoint-ESP32",
    "CrossMux-",
    "CrossPlay-ESP32",
    "WitchReader-ESP32",
    "Biscuit-ESP32",
)
CACHE_TYPE = "crosspoint"
CACHE_LIMIT_BYTES = 512 * 1024 * 1024
# The firmware drops a connection that stays silent for 60 seconds, and
# preparing the download itself (metadata, cover) comes out of the same minute.
WAIT_SECONDS = 25

# Short and long edge of the largest CrossPoint screens. A picture may fill
# them in either orientation, because the reader can be turned.
SCREEN = (540, 960)
JPEG_QUALITY = 85
# Larger pictures are left alone rather than decoded in the server's memory.
MAX_IMAGE_BYTES = 64 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
# A book beyond these is sent as it is.
MAX_MARKUP_BYTES = 8 * 1024 * 1024
MAX_BOOK_BYTES = 2 * 1024 * 1024 * 1024
WORKERS = max(1, min(4, os.cpu_count() or 1))

_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".avif")
_MARKUP_EXTENSIONS = (".xhtml", ".html", ".htm", ".xml", ".svg", ".opf", ".ncx")
_TAG_RE = re.compile(r"<[A-Za-z][^<>]*>")
_LINK_RE = re.compile(r"""(\s(?:src|href|xlink:href|poster|data)\s*=\s*)(["'])(.*?)\2""", re.S)
_STYLE_OPEN_RE = re.compile(r"<style\b[^<>]*>", re.I)
_STYLE_CLOSE_RE = re.compile(r"</style\b", re.I)
_CSS_URL_RE = re.compile(
    r"""(url\(\s{0,16})(?:(["'])([^"'\n]{1,2048})\2|([^"'()\s]{1,2048}))(\s{0,16}\))""", re.I)
_MEDIA_TYPE_RE = re.compile(r"""(\smedia-type\s*=\s*)(["']).*?\2""", re.S)

# One book at a time, so a few readers can't fill the server's memory.
_one_book = threading.Semaphore(1)
_running = set()
_running_lock = threading.Lock()


def wanted_by(user_agent) -> bool:
    return (user_agent or "").startswith(USER_AGENT_PREFIXES)


def cached_copy(identity):
    """The finished copy for ``identity`` as ``(folder, name)``, or None."""
    try:
        path = _cache_path(identity)
        # "Last used", for _trim_cache. The modification time is part of the
        # ETag a resumed download is checked against, so it has to stay.
        os.utime(path, ns=(time.time_ns(), os.stat(path).st_mtime_ns))
    except OSError:
        return None
    return os.path.dirname(path), os.path.splitext(os.path.basename(path))[0]


def prepare_copy(source_path, identity):
    """Make the copy of ``source_path`` and return it like ``cached_copy``.

    None means "send the book as it is": it has no picture worth changing, it
    could not be read, or the work outlasts the reader's patience. In the last
    case it carries on, and the next download of the book gets the copy.
    """
    try:
        target = _cache_path(identity)
        made = parallel.run_blocking(partial(_make, source_path, target), timeout=WAIT_SECONDS)
    except TimeoutError:
        log.info("Pictures for a CrossPoint reader are still being prepared; "
                 "sending the original book this time")
        return None
    except Exception as ex:
        log.warning("Could not prepare pictures for a CrossPoint reader: %s", ex)
        return None
    return cached_copy(identity) if made else None


def _cache_path(identity):
    digest = hashlib.sha256(repr(identity).encode("utf-8")).hexdigest()[:40]
    return os.path.join(FileSystem().get_cache_dir(CACHE_TYPE), digest + ".epub")


def _make(source_path, target):
    with _running_lock:
        if target in _running:
            return False
        _running.add(target)
    partial_path = "%s.%s.tmp" % (target, uuid4().hex)
    my_turn = _one_book.acquire(timeout=WAIT_SECONDS)
    try:
        if not my_turn or not rewrite(source_path, partial_path):
            return False
        os.replace(partial_path, target)
        _trim_cache(os.path.dirname(target), keep=target)
        return True
    finally:
        if os.path.exists(partial_path):
            os.remove(partial_path)
        if my_turn:
            _one_book.release()
        with _running_lock:
            _running.discard(target)


def _trim_cache(folder, keep):
    copies = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.name.endswith(".epub"):
                info = entry.stat()
                copies.append((info.st_atime, info.st_size, entry.path))
    total = sum(size for _used, size, _path in copies)
    for _used, size, path in sorted(copies):
        if total <= CACHE_LIMIT_BYTES:
            break
        if path != keep:
            os.remove(path)
            total -= size


def rewrite(source_path, target_path) -> bool:
    """Write ``source_path`` with smaller pictures to ``target_path``.

    Returns False, having written nothing useful, when no picture needs it.
    """
    with zipfile.ZipFile(source_path) as book:
        members = {}
        for info in book.infolist():
            if not info.is_dir():
                members.setdefault(info.filename, info)
        # EPUB allows only these two, and only they can be unpacked in steps.
        if any(info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
               for info in members.values()):
            return False
        if sum(info.file_size for info in members.values()) > MAX_BOOK_BYTES:
            return False
        pictures = _converted_pictures(book, members)
        if not pictures:
            return False
        renamed = _new_names(members, pictures)
        if renamed and any(_has_links(name) and info.file_size > MAX_MARKUP_BYTES
                           for name, info in members.items()):
            return False

        with zipfile.ZipFile(target_path, "w") as out:
            # The container format wants this member first and uncompressed.
            names = sorted(members, key=lambda name: name != "mimetype")
            for name in names:
                info = members[name]
                # The original date keeps the copy the same on every run.
                entry = zipfile.ZipInfo(renamed.get(name, name), info.date_time)
                entry.external_attr = info.external_attr
                entry.compress_type = zipfile.ZIP_DEFLATED
                if name in pictures:
                    entry.compress_type = zipfile.ZIP_STORED
                    out.writestr(entry, pictures[name][0])
                    continue
                if info.compress_type == zipfile.ZIP_STORED:
                    entry.compress_type = zipfile.ZIP_STORED
                if renamed and _has_links(name):
                    out.writestr(entry, _with_new_links(name, _content(book, info), renamed))
                    continue
                entry.file_size = info.file_size
                with book.open(info) as original, out.open(entry, "w") as copy:
                    shutil.copyfileobj(original, copy, 1024 * 1024)
    return True


def _content(book, info):
    """The unpacked member, in steps that keep to the size it declares.

    ``ZipFile.read`` unpacks everything first and cuts it to size afterwards.
    """
    data = bytearray()
    with book.open(info) as member:
        while chunk := member.read(1024 * 1024):
            data += chunk
    return bytes(data)


def _converted_pictures(book, members):
    """``{member: (bytes, "JPEG" | "PNG")}`` for the pictures that change."""
    names = [name for name, info in members.items()
             if name.lower().endswith(_IMAGE_EXTENSIONS) and 0 < info.file_size <= MAX_IMAGE_BYTES]
    converted = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        # A few at a time: the originals of a whole comic don't fit in memory.
        for start in range(0, len(names), WORKERS):
            batch = names[start:start + WORKERS]
            jobs = [(name, pool.submit(convert_picture, _content(book, members[name]))) for name in batch]
            for name, job in jobs:
                try:
                    result = job.result()
                except Exception as ex:
                    # An encrypted, damaged or exotic picture stays as it is.
                    log.debug("Left picture %s unchanged: %s", name, ex)
                    continue
                if result is not None:
                    converted[name] = result
    return converted


def _screen_scale(width, height):
    short, long = SCREEN
    upright = min(short / width, long / height)
    turned = min(long / width, short / height)
    return min(1.0, max(upright, turned))


def convert_picture(data):
    """``(bytes, format)`` for one picture, or None to keep the original."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as image:
        if image.width * image.height > MAX_IMAGE_PIXELS:
            return None
        source_format = image.format
        scale = _screen_scale(*image.size)
        # The firmware shows a progressive JPEG coarsely, and an interlaced PNG
        # or GIF and any other format not at all. It never animates a GIF.
        unreadable = (source_format not in ("JPEG", "PNG")
                      or bool(image.info.get("progressive") or image.info.get("interlace")))
        if scale == 1.0 and not unreadable and image.mode == "L":
            return None

        size = tuple(max(1, round(edge * scale)) for edge in image.size)
        if source_format == "JPEG":
            # Decodes at a fraction of the size, several times faster.
            image.draft("L", tuple(edge * 2 for edge in size))
        gray = _gray_on_white(image, size)
        # The firmware ignores the camera's "turn me" note, so turn it here.
        gray = ImageOps.exif_transpose(gray)

    jpeg = _encoded(gray, "JPEG", quality=JPEG_QUALITY, optimize=True)
    result = (jpeg, "JPEG")
    if source_format != "JPEG":
        # Drawings and formulas are smaller, and sharper, without JPEG.
        png = _encoded(gray, "PNG", optimize=True)
        if len(png) <= len(jpeg):
            result = (png, "PNG")
    if scale == 1.0 and not unreadable and len(result[0]) > 0.9 * len(data):
        # The reader can show the original, so this saves too little to
        # recompress it.
        return None
    return result


def _gray_on_white(image, size):
    """``image`` as grayscale at ``size``, with white where it is transparent."""
    from PIL import Image

    def resized(picture):
        return picture if picture.size == size else picture.resize(size, Image.Resampling.LANCZOS)

    if image.mode.startswith("I"):
        # 16-bit grayscale: "L" would clip instead of scale.
        return resized(image.convert("I").point(lambda value: value * (1 / 256)).convert("L"))
    if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
        layered = resized(image.convert("RGBA"))
        page = Image.new("RGBA", layered.size, "white")
        page.alpha_composite(layered)
        return page.convert("L")
    return resized(image.convert("L"))


def _encoded(image, image_format, **options):
    out = io.BytesIO()
    image.save(out, image_format, **options)
    return out.getvalue()


def _new_names(members, pictures):
    """``{old member: new member}`` where the extension no longer fits.

    The firmware picks its decoder by extension, so the name has to change
    with the format.
    """
    taken = {name.lower() for name in members}
    renamed = {}
    for name, (_data, image_format) in pictures.items():
        stem, extension = posixpath.splitext(name)
        fitting = (".jpg", ".jpeg") if image_format == "JPEG" else (".png",)
        if extension.lower() in fitting:
            continue
        new_name, number = stem + fitting[0], 1
        while new_name.lower() in taken:
            number += 1
            new_name = "%s-%d%s" % (stem, number, fitting[0])
        taken.add(new_name.lower())
        renamed[name] = new_name
    return renamed


def _has_links(name):
    return name.lower().endswith(_MARKUP_EXTENSIONS + (".css",))


def _in_style_blocks(change, text):
    parts, done = [], 0
    while (start := _STYLE_OPEN_RE.search(text, done)) is not None:
        end = _STYLE_CLOSE_RE.search(text, start.end())
        if end is None:
            break
        parts += [text[done:start.end()], change(text[start.end():end.start()])]
        done = end.start()
    return "".join(parts) + text[done:]


def _with_new_links(name, data, renamed):
    """``data`` with its links to ``renamed`` pictures following them.

    Only link attributes and CSS ``url()`` are looked at, and only a link that
    resolves to a renamed member changes, so a file name in the text stays.
    """
    lowered = name.lower()
    wide = data[:2] in (b"\xff\xfe", b"\xfe\xff")
    # surrogateescape returns the bytes of any other ASCII-based encoding intact.
    text = data.decode("utf-16") if wide else data.decode("utf-8", "surrogateescape")
    base = posixpath.dirname(name)

    def moved(link):
        path, mark, rest = link.partition("#")
        if not path or "://" in path or path.startswith("data:"):
            return None
        member = posixpath.normpath(posixpath.join(base, unquote(path)))
        new_member = renamed.get(member)
        if new_member is None:
            return None
        return posixpath.join(posixpath.dirname(path), quote(posixpath.basename(new_member))) + mark + rest

    def in_css(match):
        quotes = match[2] or ""
        new = moved((match[3] or match[4]).strip())
        return match[0] if new is None else match[1] + quotes + new + quotes + match[5]

    def in_tag(match):
        tag, changed = match[0], []

        def in_attribute(attribute):
            new = moved(unescape(attribute[3]).strip())
            if new is None:
                return attribute[0]
            changed.append(new)
            return attribute[1] + attribute[2] + escape(new) + attribute[2]

        tag = _LINK_RE.sub(in_attribute, tag)
        if changed and lowered.endswith(".opf"):
            kind = "image/png" if changed[0].lower().endswith(".png") else "image/jpeg"
            tag = _MEDIA_TYPE_RE.sub(lambda m: m[1] + m[2] + kind + m[2], tag)
        return _CSS_URL_RE.sub(in_css, tag)

    if lowered.endswith(".css"):
        new_text = _CSS_URL_RE.sub(in_css, text)
    else:
        new_text = _in_style_blocks(partial(_CSS_URL_RE.sub, in_css), _TAG_RE.sub(in_tag, text))
    if new_text == text:
        return data
    return new_text.encode("utf-16") if wide else new_text.encode("utf-8", "surrogateescape")
