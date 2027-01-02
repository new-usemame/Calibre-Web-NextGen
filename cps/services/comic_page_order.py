# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Keep comic pages in natural path order when converting mixed-depth archives.

Calibre's ``ebook-convert`` orders comic pages by full path only when every
picture lies at the same folder depth. When a cover sits at the archive root
alongside chapter subfolders, Calibre falls back to sorting by file name alone,
interleaving pages across chapters.

When pictures sit at more than one depth, :func:`prepared_comic_input` writes a
temporary CBZ with the pictures stored uncompressed under flat, zero-padded
names in natural path order (files before folders at each level), keeping
``ComicInfo.xml`` when present. Single-depth archives and unreadable files are
yielded unchanged.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile

COMIC_EXTENSIONS = frozenset({".cbz", ".cbr", ".cb7"})
IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"})

_COPY_CHUNK_SIZE = 1024 * 1024
_NUM_RE = re.compile(r"(\d+)")


def _entry_parts(name: str) -> tuple[str, ...]:
    return tuple(part for part in name.replace("\\", "/").split("/") if part and part != ".")


def _is_ignored(parts: tuple[str, ...]) -> bool:
    return not parts or any(part == "__MACOSX" or part.startswith(".") for part in parts)


def _is_image(parts: tuple[str, ...]) -> bool:
    return posixpath.splitext(parts[-1])[1].lower() in IMAGE_EXTENSIONS


def _natural_tokens(text: str) -> tuple[tuple[int, int | str], ...]:
    return tuple(
        (0, int(token)) if token.isdigit() else (1, token.casefold())
        for token in _NUM_RE.split(text)
        if token
    )


def _page_sort_key(parts: tuple[str, ...], raw_name: str) -> tuple:
    # Files precede subfolders at every level so top-level covers come before chapters.
    folders = tuple((1, _natural_tokens(part), part) for part in parts[:-1])
    stem, ext = posixpath.splitext(parts[-1])
    leaf = (0, _natural_tokens(stem), ext.casefold(), parts[-1])
    return (folders + (leaf,), raw_name)


def _plan_rewrite(names: list[str]) -> tuple[list[tuple[str, str]], str | None] | None:
    pages = []
    comic_infos = []
    for name in names:
        parts = _entry_parts(name)
        if _is_ignored(parts):
            continue
        if _is_image(parts):
            pages.append((parts, name))
        elif parts[-1].lower() == "comicinfo.xml":
            comic_infos.append((parts, name))

    if len({len(parts) - 1 for parts, _ in pages}) <= 1:
        return None

    pages.sort(key=lambda item: _page_sort_key(item[0], item[1]))
    width = max(5, len(str(len(pages))))
    ordered = [
        (name, f"{index:0{width}d}{posixpath.splitext(parts[-1])[1].lower()}")
        for index, (parts, name) in enumerate(pages, start=1)
    ]

    comic_info = None
    if comic_infos:
        comic_infos.sort(key=lambda item: (len(item[0]), _page_sort_key(item[0], item[1])))
        comic_info = comic_infos[0][1]

    return ordered, comic_info


def _write_stored_entry(out_zip: zipfile.ZipFile, flat_name: str, src_stream) -> None:
    info = zipfile.ZipInfo(flat_name)
    info.compress_type = zipfile.ZIP_STORED
    with out_zip.open(info, "w") as dst:
        shutil.copyfileobj(src_stream, dst, _COPY_CHUNK_SIZE)


def _rewrite_zip(source: Path, make_dest) -> str | None:
    with zipfile.ZipFile(source, "r") as archive:
        entries = [
            info for info in archive.infolist()
            if not info.is_dir() and not info.filename.endswith("\\")
        ]
        if any(info.flag_bits & 1 for info in entries):
            return None
        by_name = {info.filename: info for info in entries}
        plan = _plan_rewrite(list(by_name))
        if plan is None:
            return None
        ordered, comic_info = plan
        dest = make_dest()
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as out:
            for raw_name, flat_name in ordered:
                with archive.open(by_name[raw_name], "r") as src:
                    _write_stored_entry(out, flat_name, src)
            if comic_info is not None:
                with archive.open(by_name[comic_info], "r") as src:
                    _write_stored_entry(out, "ComicInfo.xml", src)
        return dest


def _rewrite_rar(source: Path, make_dest, rar_executable: str | None) -> str | None:
    import rarfile

    if rar_executable:
        rarfile.UNRAR_TOOL = rar_executable
    with rarfile.RarFile(source) as archive:
        if archive.needs_password():
            return None
        names = [info.filename for info in archive.infolist() if info.is_file()]
        plan = _plan_rewrite(names)
        if plan is None:
            return None
        ordered, comic_info = plan
        dest = make_dest()
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as out:
            for raw_name, flat_name in ordered:
                with archive.open(raw_name) as src:
                    _write_stored_entry(out, flat_name, src)
            if comic_info is not None:
                with archive.open(comic_info) as src:
                    _write_stored_entry(out, "ComicInfo.xml", src)
        return dest


def _rewrite_7z(source: Path, make_dest) -> str | None:
    import py7zr
    import py7zr.io

    class _StageIO(py7zr.io.Py7zIO):
        def __init__(self, target: Path):
            self._file = open(target, "wb")

        def write(self, data):
            return self._file.write(data)

        def read(self, size=None):
            return b""

        def seek(self, offset, whence=0):
            return self._file.seek(offset, whence)

        def flush(self):
            self._file.flush()

        def size(self):
            return self._file.tell()

        def close(self):
            self._file.close()

    class _FlatStageFactory(py7zr.io.WriterFactory):
        """Extract targets to numeric names so archive paths never touch disk."""

        def __init__(self, stage_dir: Path):
            self._stage_dir = stage_dir
            self.paths: dict[str, Path] = {}
            self._counter = 0

        def create(self, filename, *args, **kwargs):
            self._counter += 1
            dest = self._stage_dir / str(self._counter)
            self.paths[filename] = dest
            return _StageIO(dest)

    with py7zr.SevenZipFile(source, "r") as archive:
        if archive.needs_password():
            return None
        names = [info.filename for info in archive.list() if not info.is_directory]
        plan = _plan_rewrite(names)
        if plan is None:
            return None
        ordered, comic_info = plan
        dest = make_dest()
        stage_dir = Path(dest).parent / "_stage"
        stage_dir.mkdir()
        try:
            targets = [raw_name for raw_name, _ in ordered]
            if comic_info is not None:
                targets.append(comic_info)
            factory = _FlatStageFactory(stage_dir)
            archive.extract(targets=targets, factory=factory)
            with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_STORED) as out:
                for raw_name, flat_name in ordered:
                    staged = factory.paths[raw_name]
                    with open(staged, "rb") as src:
                        _write_stored_entry(out, flat_name, src)
                    staged.unlink(missing_ok=True)
                if comic_info is not None:
                    staged = factory.paths[comic_info]
                    with open(staged, "rb") as src:
                        _write_stored_entry(out, "ComicInfo.xml", src)
                    staged.unlink(missing_ok=True)
        finally:
            shutil.rmtree(stage_dir, ignore_errors=True)
        return dest


def _rewrite_if_mixed_depth(source: Path, make_dest, rar_executable: str | None) -> str | None:
    if zipfile.is_zipfile(source):
        return _rewrite_zip(source, make_dest)
    try:
        import rarfile
        if rarfile.is_rarfile(source):
            return _rewrite_rar(source, make_dest, rar_executable)
    except ImportError:
        pass
    try:
        import py7zr
        if py7zr.is_7zfile(source):
            return _rewrite_7z(source, make_dest)
    except ImportError:
        pass
    return None


@contextmanager
def prepared_comic_input(
    source_path: str | os.PathLike,
    *,
    temp_parent: str | os.PathLike | None = None,
    rar_executable: str | None = None,
):
    """Yield a flat, ordered temporary CBZ for mixed-depth comics, else *source_path*.

    The temporary file keeps the original file's stem in its own temporary
    directory so Calibre derives the same book title, and that directory is
    always removed on exit. The original file is never modified.
    """
    source = Path(source_path)
    suffix = source.suffix.lower()
    if suffix not in COMIC_EXTENSIONS or not source.is_file():
        yield str(source)
        return

    temp_dir: str | None = None

    def make_dest() -> str:
        nonlocal temp_dir
        parent = str(temp_parent) if temp_parent and os.path.isdir(temp_parent) else None
        temp_dir = tempfile.mkdtemp(prefix="comic-order-", dir=parent)
        # Keep the exact filename for CBZ; for CBR/CB7 keep the stem so Calibre derives the same title.
        out_name = source.name if suffix == ".cbz" else f"{source.stem}.cbz"
        return os.path.join(temp_dir, out_name)

    prepared: str | None = None
    try:
        prepared = _rewrite_if_mixed_depth(source, make_dest, rar_executable)
    except Exception:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)
            temp_dir = None
        prepared = None

    try:
        yield prepared or str(source)
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


@contextmanager
def comic_conversion(source_path, *, temp_parent=None, env=None):
    """Yield the input for ``ebook-convert`` and the options that make the first page the cover.

    Without them Calibre draws a cover of its own. The first page stays a page too:
    Calibre offers to drop the first image, but not a promise that it is the cover.
    """
    with prepared_comic_input(source_path, temp_parent=temp_parent) as prepared:
        folder = tempfile.mkdtemp(prefix="comic-cover-", dir=temp_parent)
        try:
            cover = os.path.join(folder, "cover.jpg")
            try:
                subprocess.run(["ebook-meta", prepared, "--get-cover", cover], env=env, timeout=120,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            except (OSError, subprocess.SubprocessError):
                pass
            found = os.path.isfile(cover) and os.path.getsize(cover) > 0
            yield prepared, ["--cover", cover] if found else []
        finally:
            shutil.rmtree(folder, ignore_errors=True)
