# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, read-only ISBN-10 and ISBN-13 extraction from a book's local formats."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

from .. import config

MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_FORMATS = 6
WORKER_TIMEOUT_SECONDS = 10
MAX_WORKER_OUTPUT_BYTES = 64 * 1024
SUPPORTED_FORMATS = {"EPUB", "KEPUB", "PDF", "TXT"}
_WORKER_PATH = Path(__file__).with_name("isbn_extract_worker.py")
_WINDOWS_DEVICE_NAMES = {
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


class ISBNExtractionError(Exception):
    """A safe, stable failure category for the API to render."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _backend():
    """Return the platform backend, importing platform code lazily."""
    if sys.platform.startswith("linux"):
        from . import isbn_extract_platform_linux as backend
    elif sys.platform == "win32":
        from . import isbn_extract_platform_windows as backend
    else:
        # macOS and others expose similarly named resource constants but do
        # not allow the address-space ceiling this parser requires.
        raise ISBNExtractionError("unsupported_platform")
    return backend


def _windows_name_is_safe(name: str) -> bool:
    """Reject NTFS device names, alternate data streams and ignored suffixes."""
    if ":" in name or name[-1:] in {" ", "."}:
        return False
    stem = name.split(".", 1)[0].strip().upper()
    return stem not in _WINDOWS_DEVICE_NAMES


def _inside_root(root: str, candidate: str) -> bool:
    try:
        return os.path.commonpath((root, candidate)) == root
    except ValueError:
        return False


def _open_book_format(book, data_entry, root: str) -> int:
    """Open only an existing regular library file, retaining the checked FD.

    The worker receives this descriptor instead of reopening a path, so a
    symlink/path replacement after validation cannot redirect the parser.
    """
    book_path = getattr(book, "path", None)
    name = getattr(data_entry, "name", None)
    fmt = str(getattr(data_entry, "format", "") or "").lower()
    normalized_book_path = book_path.replace("\\", "/") if isinstance(book_path, str) else ""
    if (not normalized_book_path or os.path.isabs(book_path)
            or normalized_book_path.startswith("/")
            # A drive letter or NTFS stream in a path component would make
            # os.path.join discard the library root on Windows.
            or (sys.platform == "win32" and ":" in normalized_book_path)
            or any(part == ".." for part in normalized_book_path.split("/"))
            or not isinstance(name, str) or not name or "/" in name or "\\" in name
            or name in {".", ".."}
            or (sys.platform == "win32" and not _windows_name_is_safe(name))):
        raise ISBNExtractionError("unsafe_book_path")
    candidate = os.path.join(root, normalized_book_path, f"{name}.{fmt}")
    resolved = os.path.realpath(candidate)
    if not _inside_root(root, resolved):
        raise ISBNExtractionError("unsafe_book_path")

    flags = (os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    try:
        fd = os.open(candidate, flags)
    except OSError:
        raise ISBNExtractionError("file_unavailable") from None
    try:
        opened = os.fstat(fd)
        current = os.stat(candidate)
        current_real = os.path.realpath(candidate)
        if (not stat.S_ISREG(opened.st_mode) or opened.st_size < 0
                or opened.st_size > MAX_INPUT_BYTES or not _inside_root(root, current_real)
                or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)
                # Some network/virtual filesystems report no file index; the
                # identity check is then vacuous and must fail closed.
                or (sys.platform == "win32" and opened.st_ino == 0)):
            raise ISBNExtractionError("file_unavailable")
        return fd
    except Exception:
        os.close(fd)
        raise


def _ordered_formats(book):
    formats = []
    priority = {"EPUB": 0, "KEPUB": 1, "PDF": 2, "TXT": 3}
    for entry in list(getattr(book, "data", None) or []):
        fmt = str(getattr(entry, "format", "") or "").upper()
        if fmt in SUPPORTED_FORMATS:
            formats.append((priority[fmt], fmt, entry))
    formats.sort(key=lambda item: (item[0], item[1]))
    return formats


def extract_candidates(book):
    """Scan bounded supported formats; never mutates book metadata.

    Returns an API-ready result. Unsupported/missing formats are explicit so
    the editor can distinguish "nothing found" from "nothing was scanned".
    """
    if getattr(config, "config_use_google_drive", False):
        raise ISBNExtractionError("unsupported_storage")
    # Resolve the platform backend before touching any book file. Unsupported
    # platforms fail here; Windows/macOS must never parse without isolation.
    _backend()

    root = os.path.realpath(config.get_book_path())
    formats = _ordered_formats(book)
    unsupported = sorted({
        str(getattr(entry, "format", "") or "").upper()
        for entry in list(getattr(book, "data", None) or [])
        if str(getattr(entry, "format", "") or "").upper() not in SUPPORTED_FORMATS
    })
    unavailable = []
    opened = []
    truncated = False
    try:
        for _priority, fmt, entry in formats[:MAX_FORMATS]:
            try:
                fd = _open_book_format(book, entry, root)
            except ISBNExtractionError as exc:
                if exc.code == "unsafe_book_path":
                    raise
                unavailable.append(fmt)
                continue
            opened.append({"fd": fd, "format": fmt})
        if len(formats) > MAX_FORMATS:
            truncated = True
        if not opened:
            return {
                "available": False,
                "candidates": [],
                "scanned_formats": [],
                "unsupported_formats": unsupported,
                "unavailable_formats": sorted(set(unavailable)),
                "failed_formats": [],
                "truncated": truncated,
            }
        result = _run_worker(opened)
        result["unsupported_formats"] = unsupported
        result["unavailable_formats"] = sorted(set(unavailable))
        result["truncated"] = bool(result.get("truncated")) or truncated
        return result
    finally:
        for item in opened:
            try:
                os.close(item["fd"])
            except OSError:
                pass


def _run_worker(formats):
    """Run parsers in a platform-isolated child with only validated FDs."""
    backend = _backend()
    try:
        returncode, stdout = backend.run_worker(
            _WORKER_PATH, formats, MAX_INPUT_BYTES,
            timeout=WORKER_TIMEOUT_SECONDS, max_output=MAX_WORKER_OUTPUT_BYTES)
    except subprocess.TimeoutExpired:
        raise ISBNExtractionError("scan_timeout") from None
    except RuntimeError as exc:
        if str(exc) == "sandbox_unavailable":
            raise ISBNExtractionError("sandbox_unavailable") from None
        raise ISBNExtractionError("scan_failed") from None
    except OSError:
        raise ISBNExtractionError("scan_unavailable") from None
    if returncode != 0 or len(stdout) > MAX_WORKER_OUTPUT_BYTES:
        raise ISBNExtractionError("scan_failed")
    try:
        result = json.loads(stdout)
    except (ValueError, UnicodeError, TypeError):
        raise ISBNExtractionError("scan_failed") from None
    if isinstance(result, dict) and result.get("sandboxed") is False:
        raise ISBNExtractionError("sandbox_unavailable")
    if (not isinstance(result, dict) or not isinstance(result.get("candidates"), list)
            or result.get("sandboxed") is not True):
        raise ISBNExtractionError("scan_failed")
    return result
