# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuration backups for administrators (#2957).

A backup is one zip in ``<config>/backup/archives/`` holding what a fresh
install needs to come back as it was: the databases (taken through SQLite's
online backup API, so a database that is being written is still copied
whole), the small state files beside them, and a ``manifest.json`` that says
what is inside and where the library was. The books are not in it.

Only names this module lists are ever put in an archive. Nothing walks the
config directory, so a log, a cache or an earlier backup cannot slip in.

Secrets
-------
The keys that protect the saved mail and LDAP passwords (``.key``) and the saved Book
sources connections (``acquisition.key``), the Google OAuth files and the Calibre user
plugins can hold credentials. They go into
the archive only when the administrator gives a passphrase, and then as one
encrypted member (``sensitive.enc``: scrypt, then Fernet). Without a
passphrase they are left out and the manifest says so. The databases are in
the archive either way, and ``app.db`` holds password hashes and device
tokens, so every archive has to be kept private.
"""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from flask_babel import gettext as _

from .. import constants
from ..sqlite_utils import copy_sqlite_database

try:  # a lock that holds across worker processes where the platform has one
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None

FORMAT = 1
KIND = "cwng-config-backup"
BASE = "Calibre-Web-NextGen-config-backup"
# The name says whether the key files are in the archive, locked with a passphrase, so a
# folder of backups kept elsewhere can be sorted at a glance.
MARKERS = {True: "passphrase", False: "no-passphrase"}
NAME = re.compile(r"^\d{8}-\d{6}Z-" + re.escape(BASE) + r"-(?:no-)?passphrase\.zip$")
MANIFEST = "manifest.json"
SENSITIVE_MEMBER = "sensitive.enc"
MIN_PASSPHRASE = 8
MAX_PASSPHRASE = 256
SENSITIVE_LIMIT = 64 * 1024 * 1024   # the encrypted part is built in memory
SPACE_MARGIN = 64 * 1024 * 1024
KDF = {"name": "scrypt", "n": 2 ** 15, "r": 8, "p": 1}

# Small state files kept as they are, relative to the config directory.
PLAIN_FILES = ("user_profiles.json", "robots.txt")
PLAIN_DIRS = (".cwa_migrations", "user-covers")
# The two folders an administrator may leave out to keep the archive small.
OPTIONAL_DIRS = {"fonts": "reader-fonts", "annotations": "annotation-backups"}
# Kept out of the archive unless a passphrase is given.
SENSITIVE_FILES = (".key", "acquisition.key", "client_secrets.json", "gdrive.db")
DATABASES = ("app.db", "cwa.db", "metadata.db")

_THREAD_LOCK = threading.Lock()


class BackupError(Exception):
    """A backup that could not be made, deleted or read, with a code for the API."""

    def __init__(self, code, message, status=500):
        super().__init__(message)
        self.code = code
        self.status = status


def archives_dir():
    return Path(constants.config_path("backup", "archives"))


def _plugins_dir():
    """The Calibre user plugins folder, when the operator has switched them on."""
    from . import calibre_user_plugins
    return calibre_user_plugins.plugins_dir() if calibre_user_plugins.is_enabled() else None


def locations(app_db, cwa_db, metadata_db, key_dir):
    """What there is to back up on this server, as plain paths."""
    config = Path(constants.CONFIG_DIR)
    return {
        "config": config, "app_db": Path(app_db) if app_db else None,
        "cwa_db": Path(cwa_db) if cwa_db else None,
        "metadata_db": Path(metadata_db) if metadata_db else None,
        "key_dir": Path(key_dir) if key_dir else config, "plugins": _plugins_dir(),
    }


def _regular_files(root):
    """Regular files below ``root``, links ignored, as (path, name below root)."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        return
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(base, d)))
        for name in sorted(names):
            path = Path(base, name)
            if path.is_symlink() or not path.is_file():
                continue
            yield path, path.relative_to(root).as_posix()


def folder_bytes(path):
    return sum(file.stat().st_size for file, _ in _regular_files(path))


def options_summary(where):
    """The optional folders with their size, for the dialog that makes a backup."""
    config = where["config"]
    found = {}
    for key, folder in OPTIONAL_DIRS.items():
        path = config / folder
        found[key] = {"present": path.is_dir(), "bytes": folder_bytes(path) if path.is_dir() else 0}
    return found


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fernet(passphrase, salt, kdf=KDF):
    raw = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"],
                         maxmem=128 * 1024 * 1024, dklen=32)
    return Fernet(base64.urlsafe_b64encode(raw))


def _seal(files, passphrase):
    """The sensitive files as one encrypted blob, and the parameters to open it."""
    inner = io.BytesIO()
    total = 0
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, name in files:
            total += path.stat().st_size
            if total > SENSITIVE_LIMIT:
                raise BackupError("sensitive_too_large", _("The key files and plugins are too large to encrypt."), 413)
            archive.write(path, name)
    salt = secrets.token_bytes(16)
    token = _fernet(passphrase, salt).encrypt(inner.getvalue())
    return token, {"salt": base64.b64encode(salt).decode("ascii"), **KDF}


def open_sensitive(archive_path, passphrase):
    """The sensitive files of an archive as {name: bytes}; for restore and tests."""
    with zipfile.ZipFile(archive_path) as archive:
        manifest = json.loads(archive.read(MANIFEST))
        info = manifest.get("sensitive", {})
        if not info.get("included"):
            return {}
        kdf = info["kdf"]
        fernet = _fernet(passphrase, base64.b64decode(kdf["salt"]), kdf)
        try:
            inner = fernet.decrypt(archive.read(SENSITIVE_MEMBER))
        except InvalidToken:
            raise BackupError("wrong_passphrase", _("That passphrase does not open this backup."), 400)
    with zipfile.ZipFile(io.BytesIO(inner)) as opened:
        return {name: opened.read(name) for name in opened.namelist()}


def _snapshot(source, directory, name):
    """A consistent copy of one SQLite database, and what its integrity check says."""
    target = Path(directory) / name
    copy_sqlite_database(source, target)
    try:
        connection = sqlite3.connect(str(target))
        try:
            verdict = connection.execute("PRAGMA quick_check").fetchone()[0]
        finally:
            connection.close()
    except sqlite3.Error as error:
        verdict = str(error)
    return target, verdict


class _Lock:
    """One backup at a time, across threads and worker processes."""

    def __init__(self, folder):
        self.path = Path(folder) / ".lock"
        self.handle = None

    def __enter__(self):
        if not _THREAD_LOCK.acquire(blocking=False):
            raise BackupError("busy", _("A backup is already being made."), 409)
        try:
            if fcntl:
                self.handle = open(self.path, "a")
                try:
                    fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    self.handle.close()
                    raise BackupError("busy", _("A backup is already being made."), 409)
        except BaseException:
            _THREAD_LOCK.release()
            raise
        return self

    def __exit__(self, *_):
        if self.handle:
            self.handle.close()
        _THREAD_LOCK.release()


def _prepare_folder():
    folder = archives_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        os.chmod(folder.parent, 0o700)
    except OSError as error:
        raise BackupError("folder", _("The backup folder cannot be used: %(error)s", error=error.strerror), 500)
    return folder


def _clear_leftovers(folder):
    """Remove what a backup that was cut short left behind: its copies of the
    databases are not locked. Called with the lock held, so nothing is in use."""
    for path in folder.glob(".snap-*"):
        shutil.rmtree(path, ignore_errors=True)
    for path in folder.glob(".*.part"):
        path.unlink(missing_ok=True)


def free_bytes():
    folder = archives_dir()
    probe = folder if folder.exists() else Path(constants.CONFIG_DIR)
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return None


def create(where, library, *, passphrase=None, fonts=True, annotations=True, now=None):
    """Make one backup and return its list entry.

    ``where`` is :func:`locations`; ``library`` is a dict with ``dir``,
    ``split`` and ``split_dir`` as the settings hold them, written to the
    manifest so a restore can compare them with the server it lands on.
    """
    if passphrase is not None and not MIN_PASSPHRASE <= len(passphrase) <= MAX_PASSPHRASE:
        raise BackupError("passphrase", _("The passphrase needs %(min)d to %(max)d characters.", min=MIN_PASSPHRASE, max=MAX_PASSPHRASE), 400)
    folder = _prepare_folder()
    with _Lock(folder):
        _clear_leftovers(folder)
        now = now or datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%d-%H%M%SZ")
        if any(folder.glob(stamp + "-*.zip")):
            raise BackupError("busy", _("A backup was made in this second already. Try again."), 409)
        _check_space(where, folder, fonts, annotations)
        part = folder / (".%s.part" % secrets.token_hex(6))
        try:
            with tempfile.TemporaryDirectory(dir=folder, prefix=".snap-") as scratch:
                manifest = _write(part, scratch, where, library, passphrase, fonts, annotations, now)
            os.chmod(part, 0o600)
            final = folder / ("%s-%s-%s.zip" % (stamp, BASE, MARKERS[manifest["sensitive"]["included"]]))
            os.replace(part, final)
        finally:
            if part.exists():
                part.unlink()
        return describe(final, manifest)


def _check_space(where, folder, fonts, annotations):
    need = SPACE_MARGIN
    for key in ("app_db", "cwa_db", "metadata_db"):
        path = where[key]
        if path and path.is_file():
            need += 2 * path.stat().st_size   # the snapshot, then its copy in the zip
    for key, flag in (("fonts", fonts), ("annotations", annotations)):
        if flag:
            need += folder_bytes(where["config"] / OPTIONAL_DIRS[key])
    free = shutil.disk_usage(folder).free
    if free < need:
        raise BackupError("space", _("There is not enough free space for a backup (%(need)d MB needed, %(free)d MB free).",
                                     need=need // 1048576, free=free // 1048576), 507)


def _write(part, scratch, where, library, passphrase, fonts, annotations, now):
    entries, notes, integrity = [], [], {}
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
        def add(path, member, kind):
            archive.write(path, member)
            entries.append({"path": member, "kind": kind, "size": Path(path).stat().st_size, "sha256": _sha256(path)})

        for key, label in (("app_db", "app.db"), ("cwa_db", "cwa.db"), ("metadata_db", "metadata.db")):
            source = where[key]
            if not source or not source.is_file():
                notes.append("%s was not found and is not in this backup." % label)
                continue
            snapshot, verdict = _snapshot(source, scratch, label)
            integrity[label] = verdict
            if verdict != "ok":
                notes.append("%s did not pass SQLite's quick check: %s" % (label, verdict[:200]))
            add(snapshot, "databases/" + label, "database")

        config = where["config"]
        for name in PLAIN_FILES:
            if (config / name).is_file() and not (config / name).is_symlink():
                add(config / name, "config/" + name, "state")
        folders = list(PLAIN_DIRS)
        folders += [OPTIONAL_DIRS[key] for key, flag in (("fonts", fonts), ("annotations", annotations)) if flag]
        for folder in folders:
            for path, below in _regular_files(config / folder):
                add(path, "config/%s/%s" % (folder, below), "state")

        sensitive = [(where["key_dir"] / name, name) for name in SENSITIVE_FILES
                     if (where["key_dir"] / name).is_file() and not (where["key_dir"] / name).is_symlink()]
        if where["plugins"]:
            sensitive += [(path, "plugins/" + below) for path, below in _regular_files(where["plugins"])]
        info = {"included": False}
        if passphrase and sensitive:
            token, kdf = _seal(sensitive, passphrase)
            archive.writestr(SENSITIVE_MEMBER, token)
            info = {"included": True, "kdf": kdf, "names": [name for _, name in sensitive]}
            entries.append({"path": SENSITIVE_MEMBER, "kind": "sensitive", "size": len(token),
                            "sha256": hashlib.sha256(token).hexdigest()})
        elif sensitive:
            info = {"included": False, "skipped": True}
            notes.append("The encryption keys, Google files and plugins are not in this backup: "
                         "no passphrase was given. Saved mail and LDAP passwords have to be entered again after a restore, "
                         "and Book sources cannot open its saved connections without its key.")
        manifest = {
            "format": FORMAT, "kind": KIND, "created": now.isoformat(timespec="seconds"),
            "created_local": now.astimezone().isoformat(timespec="seconds"),
            "cwng_version": constants.INSTALLED_VERSION,
            "library": {"dir": library.get("dir"), "split": bool(library.get("split")), "split_dir": library.get("split_dir")},
            "options": {"fonts": bool(fonts), "annotations": bool(annotations)},
            "integrity": integrity, "sensitive": info, "notes": notes, "files": entries,
        }
        archive.writestr(MANIFEST, json.dumps(manifest, indent=2))
        # Shown by `unzip -z`, for anyone looking at the file without opening it.
        archive.comment = ("Calibre-Web-NextGen configuration backup, %s. Key files: %s." % (
            now.strftime("%d/%m/%Y %H:%M UTC"),
            "included, locked with the passphrase" if info["included"]
            else "left out, no passphrase was given" if info.get("skipped") else "none to include")).encode("ascii")
    return manifest


def describe(path, manifest=None):
    """One list entry for an archive: what a person needs to tell backups apart."""
    path = Path(path)
    entry = {"name": path.name, "size": path.stat().st_size, "readable": True}
    try:
        if manifest is None:
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read(MANIFEST))
        if manifest.get("kind") != KIND:
            raise ValueError("not a backup")
        sensitive = manifest.get("sensitive", {})
        members = {item["path"] for item in manifest.get("files", [])}
        entry.update({
            "created": manifest["created"], "version": manifest.get("cwng_version", ""),
            "encrypted": bool(sensitive.get("included")),
            "options": manifest.get("options", {}),
            "secrets": "included" if sensitive.get("included") else "left_out" if sensitive.get("skipped") else "none",
            "unhealthy": sorted(name for name, verdict in manifest.get("integrity", {}).items() if verdict != "ok"),
            "missing": sorted(label for label in DATABASES if "databases/" + label not in members),
        })
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        entry.update({"readable": False, "created": None, "version": "", "encrypted": False,
                      "options": {}, "secrets": "none", "unhealthy": [], "missing": []})
    return entry


def listing():
    """Every backup in the folder, newest first."""
    folder = archives_dir()
    if not folder.is_dir():
        return []
    found = [describe(path) for path in folder.iterdir() if NAME.match(path.name) and path.is_file() and not path.is_symlink()]
    return sorted(found, key=lambda entry: entry["name"], reverse=True)


def resolve(name):
    """The path of a listed backup. A name that is not in the folder's own format is refused."""
    if not isinstance(name, str) or not NAME.match(name):
        raise BackupError("not_found", _("That backup does not exist."), 404)
    path = archives_dir() / name
    if path.is_symlink() or not path.is_file():
        raise BackupError("not_found", _("That backup does not exist."), 404)
    return path


def delete(name):
    path = resolve(name)
    with _Lock(path.parent):
        try:
            path.unlink()
        except OSError as error:
            raise BackupError("delete", _("The backup could not be deleted: %(error)s", error=error.strerror), 500)
