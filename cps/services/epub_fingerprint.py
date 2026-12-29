# SPDX-License-Identifier: GPL-3.0-or-later
"""Proof that two EPUBs use the same crengine document coordinates."""

import hashlib
import os
import posixpath
import struct
import zipfile
from functools import lru_cache

from .kobo_position import (MAX_RESUME_DIRECTORY_BYTES, MAX_RESUME_DIRECTORY_ENTRIES,
                            MAX_RESUME_XML_BYTES, _archive_member)
from .koreader_xpointer import _CONTAINER_NS, _OPF_NS, _XHTML_MEDIA_TYPE, _xml


# Bound inflated work even for repeated references to the same ZIP member.
_MAX_TEXT_BYTES = 256 * 1024 * 1024


def text_fingerprint(path):
    """Call in a file worker. An unavailable proof must never break delivery."""
    try:
        stat = os.stat(path)
        key = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
        return _fingerprint(os.fspath(path), key)
    except Exception:
        return None


def _check_directory(stream):
    """Refuse an oversized ZIP directory before ZipFile reads it all.

    Plain reads, not mmap: this runs on every download, and a network share
    that drops during an mmap read kills the whole process.
    """
    size = stream.seek(0, os.SEEK_END)
    stream.seek(max(0, size - 65557))
    tail = stream.read()
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or end + 22 > len(tail):
        raise ValueError("missing ZIP directory")
    count, length = struct.unpack_from("<HI", tail, end + 10)
    # A ZIP64 locator would send ZipFile to other bounds than these.
    if (count > MAX_RESUME_DIRECTORY_ENTRIES or length > MAX_RESUME_DIRECTORY_BYTES
            or tail[max(0, end - 20):end - 16] == b"PK\x06\x07"):
        raise ValueError("oversized ZIP directory")
    stream.seek(0)


def _add_member(digest, archive, member, remaining):
    """Hash one member's name and bytes. Lengths frame arbitrary content."""
    info = archive.getinfo(member)
    remaining -= info.file_size
    if info.is_dir() or remaining < 0:
        raise ValueError("unusable EPUB member")
    encoded = member.encode()
    digest.update(len(encoded).to_bytes(4, "big"))
    digest.update(encoded)
    digest.update(info.file_size.to_bytes(8, "big"))
    with archive.open(info) as content:
        for block in iter(lambda: content.read(65536), b""):
            digest.update(block)
    return remaining


def _metadata(archive, name):
    if archive.getinfo(name).file_size > MAX_RESUME_XML_BYTES:
        raise ValueError("oversized EPUB metadata")
    return _xml(archive.read(name))


@lru_cache(maxsize=256)
def _fingerprint(path, identity):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        _check_directory(stream)
        with zipfile.ZipFile(stream) as archive:
            names = set()
            for info in archive.infolist():
                name = info.filename.removesuffix("/")
                if (info.flag_bits & 1 or info.filename != info.orig_filename
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or name in names or name == "META-INF/encryption.xml"
                        or "\\" in name or any(p in ("", ".", "..") for p in name.split("/"))):
                    return None
                names.add(name)
            container = _metadata(archive, "META-INF/container.xml")
            if container.tag != f"{{{_CONTAINER_NS}}}container":
                return None
            root, = container.findall(f".//{{{_CONTAINER_NS}}}rootfile")
            opf = root.attrib["full-path"]
            package = _metadata(archive, opf)
            ns = "{" + _OPF_NS + "}"
            if package.tag != ns + "package":
                return None
            manifest, = package.findall(ns + "manifest")
            spine, = package.findall(ns + "spine")
            items = {}
            for item in manifest.findall(ns + "item"):
                key = item.attrib["id"]
                if not key or key in items:
                    return None
                items[key] = item
            refs = spine.findall(ns + "itemref")
            if not refs:
                return None
            remaining = _MAX_TEXT_BYTES
            base = posixpath.dirname(opf)
            for ref in refs:
                item = items[ref.attrib["idref"]]
                if item.get("media-type") != _XHTML_MEDIA_TYPE:
                    return None
                member = _archive_member(item.attrib["href"], base)
                if not archive.getinfo(member).file_size:
                    return None
                remaining = _add_member(digest, archive, member, remaining)
            # KOReader counts characters after applying the styles: one
            # ``white-space`` rule moves every offset behind it.
            styles = {info.filename for info in archive.infolist()
                      if info.filename.lower().endswith(".css")}
            styles.update(_archive_member(item.attrib["href"], base) for item in items.values()
                          if item.get("media-type") == "text/css")
            digest.update(len(refs).to_bytes(4, "big"))
            for member in sorted(styles & names):
                remaining = _add_member(digest, archive, member, remaining)
        stat = os.fstat(stream.fileno())
        if identity != (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns):
            return None
    return digest.hexdigest()
