# SPDX-License-Identifier: GPL-3.0-or-later
"""Proof that two EPUBs use the same crengine document coordinates."""

import hashlib
import mmap
import os
import posixpath
import zipfile
from functools import lru_cache

from .kobo_position import MAX_RESUME_XML_BYTES, _archive_member, _resume_directory_start
from .koreader_xpointer import _CONTAINER_NS, _OPF_NS, _XHTML_MEDIA_TYPE, _xml


# Bound inflated work even for repeated references to the same ZIP member.
_MAX_SPINE_BYTES = 256 * 1024 * 1024


def text_fingerprint(path):
    """Call in a file worker. An unavailable proof must never break delivery."""
    try:
        stat = os.stat(path)
        key = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
        return _fingerprint(os.fspath(path), key)
    except Exception:
        return None


def _metadata(archive, name):
    if archive.getinfo(name).file_size > MAX_RESUME_XML_BYTES:
        raise ValueError("oversized EPUB metadata")
    return _xml(archive.read(name))


@lru_cache(maxsize=256)
def _fingerprint(path, identity):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        # Validate directory size and record count before ZipFile allocates.
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw:
            _resume_directory_start(raw)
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
            remaining = _MAX_SPINE_BYTES
            for ref in refs:
                item = items[ref.attrib["idref"]]
                if item.get("media-type") != _XHTML_MEDIA_TYPE:
                    return None
                member = _archive_member(item.attrib["href"], posixpath.dirname(opf))
                info = archive.getinfo(member)
                remaining -= info.file_size
                if info.is_dir() or not info.file_size or remaining < 0:
                    return None
                # Lengths frame arbitrary bytes, including path-like text.
                encoded = member.encode()
                digest.update(len(encoded).to_bytes(4, "big"))
                digest.update(encoded)
                digest.update(info.file_size.to_bytes(8, "big"))
                with archive.open(info) as chapter:
                    for block in iter(lambda: chapter.read(65536), b""):
                        digest.update(block)
        stat = os.fstat(stream.fileno())
        if identity != (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns):
            return None
    return digest.hexdigest()
