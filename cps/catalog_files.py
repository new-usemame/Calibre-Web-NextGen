"""Tie SQLite attachments to stable local paths during their open."""

from collections import defaultdict
from contextlib import ExitStack, contextmanager
import ctypes
from dataclasses import dataclass
import errno
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
import struct
import sys
import time

from .sqlite_utils import environment_flag_enabled, network_share_mode_enabled
from .support_pack_state import mount_for, read_mounts


_LOCAL_FILESYSTEMS = frozenset({
    "bcachefs", "btrfs", "ext2", "ext3", "ext4", "f2fs", "jfs", "overlay",
    "ramfs", "reiserfs", "tmpfs", "xfs", "zfs",
})


def search_worker_enabled():
    return (os.environ.get("CWNG_EXPERIMENTAL_SEARCH_WORKER") == "1"
            and sys.platform == "linux"
            and not environment_flag_enabled("DESKTOP_COMPAT_MODE")
            and not network_share_mode_enabled())


def local_catalog_paths(*paths):
    mounts = read_mounts()
    return all((mount := mount_for(path, mounts)) and mount[1] in _LOCAL_FILESYSTEMS
               for path in paths)


@dataclass(eq=False)
class SearchReader:
    """One search connection, or a read about to open one."""
    reads: bool  # holds a read transaction, which keeps the WAL from being emptied
    handle: sqlite3.Connection | None = None


# Search connections open in this process, whichever thread owns them.
open_readers = set()
# Who is holding searches back: False for an edit, True for a closing library.
search_stops = []
_STOP_SECONDS = 2


@contextmanager
def searches_stopped(*, closing=False):
    """Stop the running searches, and hold new ones back until this exits.

    SQLite can't empty the WAL while a search reads, and a WAL left behind is
    replayed over a library synced after it. After an edit the searches read
    again; when the library closes they end. Enter before taking a lock: other
    requests run while this waits.
    """
    search_stops.append(closing)
    try:
        deadline = time.monotonic() + _STOP_SECONDS
        while running := [r for r in tuple(open_readers) if closing or r.reads]:
            if time.monotonic() >= deadline:
                break
            for reader in running:
                if reader.reads and reader.handle is not None:
                    try:
                        # Reaches only the statement running now, so repeat it.
                        reader.handle.interrupt()
                    except sqlite3.ProgrammingError:
                        pass  # closed a moment ago
            from gevent import sleep  # searches run only under gevent
            sleep(0.005)
        yield
    finally:
        search_stops.remove(closing)


class CatalogOpenChanged(Exception):
    """The catalog file could not be identified throughout the open."""


class CatalogWatchUnavailable(CatalogOpenChanged):
    """A path watch could not be established before SQLite opened."""


def file_identity(path):
    try:
        info = os.stat(path)
    except OSError:
        return None
    return info.st_dev, info.st_ino


@dataclass(frozen=True)
class CatalogFile:
    path: str
    resolved: str
    identity: tuple[int, int] | None

    @classmethod
    def at_path(cls, path, expected_identity=None):
        path = os.path.abspath(path)
        resolved = os.path.realpath(path)
        return cls(path, resolved, file_identity(resolved) if expected_identity is None else expected_identity)

    def has_journal(self, wal=False):
        """Whether SQLite would find changes beside this file that it has yet to apply.

        An empty file holds none, nor does a journal whose first byte is zero:
        with journal_mode=PERSIST a commit ends that way. One we cannot read might.
        """
        for suffix in ("-journal", "-wal") if wal else ("-journal",):
            try:
                with open(self.resolved + suffix, "rb") as journal:
                    if journal.read(1) not in (b"", b"\0"):
                        return True
            except FileNotFoundError:
                continue
            except OSError:
                return True
        return False

    def check(self):
        if (self.identity is None or os.path.realpath(self.path) != self.resolved
                or file_identity(self.resolved) != self.identity):
            raise CatalogOpenChanged(f"Catalog path changed: {self.path}")


# Linux inotify reports namespace changes even when a name has been restored
# before userspace gets another turn. Stat calls alone can miss that sequence.
_ENTRY_CHANGED = 0x0040 | 0x0080 | 0x0100 | 0x0200  # MOVED_FROM, MOVED_TO, CREATE, DELETE
_DIRECTORY_CHANGED = 0x0400 | 0x0800  # DELETE_SELF, MOVE_SELF
_WATCH_INVALID = 0x2000 | 0x4000 | 0x8000  # UNMOUNT, Q_OVERFLOW, IGNORED
_WATCH_DIRECTORY = 0x01000000 | 0x02000000  # ONLYDIR, DONT_FOLLOW
_EVENT = struct.Struct("iIII")  # struct inotify_event, followed by its padded name


@lru_cache(maxsize=1)
def _inotify_functions():
    if sys.platform != "linux":
        return None
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        init, add = libc.inotify_init1, libc.inotify_add_watch
    except AttributeError:
        return None
    init.argtypes = (ctypes.c_int,)
    init.restype = ctypes.c_int
    add.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
    add.restype = ctypes.c_int
    return init, add


def catalog_open_watch_supported():
    return _inotify_functions() is not None


def _check_path_events(fd, names_by_watch):
    # Bound work when other processes are churning unrelated entries in these
    # directories. If we cannot drain the queue, the open is inconclusive.
    for _ in range(4):
        try:
            events = os.read(fd, 65536)
        except BlockingIOError:
            return
        except OSError as exc:
            raise CatalogOpenChanged("Could not read the catalog path watch") from exc
        if not events:
            break
        offset = 0
        while offset < len(events):
            watch, mask, _, size = _EVENT.unpack_from(events, offset)
            offset += _EVENT.size
            name = events[offset:offset + size].rstrip(b"\0")
            offset += size
            if mask & (_WATCH_INVALID | _DIRECTORY_CHANGED) or name in names_by_watch[watch]:
                raise CatalogOpenChanged("A catalog directory entry changed during SQLite open")
    raise CatalogOpenChanged("Could not drain the catalog path watch")


@contextmanager
def _watch_paths(files):
    functions = _inotify_functions()
    if functions is None:
        raise CatalogWatchUnavailable("Catalog path watches are unavailable")
    init, add = functions
    fd = init(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        error = ctypes.get_errno()
        raise CatalogWatchUnavailable(f"Could not start catalog path watch: {os.strerror(error)}")
    try:
        # Watch each directory entry in the resolved path. Watching just the
        # final directory misses a rename of an ancestor during ATTACH.
        entries = defaultdict(set)
        for file in files:
            for entry in (Path(file.resolved), *Path(file.resolved).parents):
                if entry.name:
                    entries[entry.parent].add(os.fsencode(entry.name))
        names_by_watch = defaultdict(set)
        for directory in sorted(entries, key=lambda path: len(path.parts)):
            watch = add(fd, os.fsencode(directory), _ENTRY_CHANGED | _DIRECTORY_CHANGED | _WATCH_DIRECTORY)
            if watch < 0:
                error = ctypes.get_errno()
                message = f"Could not watch catalog directory {directory}: {os.strerror(error)}"
                if error in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    raise CatalogOpenChanged(message)
                raise CatalogWatchUnavailable(message)
            names_by_watch[watch].update(entries[directory])
        try:
            yield
        finally:
            _check_path_events(fd, names_by_watch)
    finally:
        os.close(fd)


@contextmanager
def guard_catalog_open(files, *, watch, allow_unwatched=False):
    """Bracket SQLite's pathname opens and report whether they were watched."""
    with ExitStack() as watch_scope:
        if watch:
            try:
                watch_scope.enter_context(_watch_paths(files))
            except CatalogWatchUnavailable:
                if not allow_unwatched:
                    raise
                watch = False
        for file in files:
            file.check()
            # SQLite must receive the same resolved path that was watched.
            if os.path.realpath(file.resolved) != file.resolved:
                raise CatalogOpenChanged(f"Catalog path changed: {file.path}")
        try:
            yield watch
        finally:
            for file in files:
                file.check()
