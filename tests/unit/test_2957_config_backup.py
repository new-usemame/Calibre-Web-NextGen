"""Configuration backups (#2957): what goes into the archive, what stays out, and the secrets."""
import hashlib
import json
import sqlite3
import zipfile
from datetime import datetime, timezone

import pytest

from cps import constants
from cps.services import config_backup

KEY = b"canary-encryption-key-0123456789-abcdefghij="
BOOK_SOURCES_KEY = b"canary-book-sources-key-9876543210-zyxwvutsrq="
PASSPHRASE = "correct horse battery"


def _database(path, rows):
    connection = sqlite3.connect(str(path))
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("CREATE TABLE t (v TEXT)")
    connection.executemany("INSERT INTO t VALUES (?)", [(row,) for row in rows])
    connection.commit()
    return connection  # left open: its newest rows still sit in the -wal file


@pytest.fixture
def server(tmp_path, monkeypatch):
    config = tmp_path / "config"
    config.mkdir()
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(constants, "CONFIG_DIR", str(config))
    held = [_database(config / "app.db", ["admin"]), _database(config / "cwa.db", ["settings"]),
            _database(library / "metadata.db", ["Dune"])]
    (config / ".key").write_bytes(KEY)
    (config / "acquisition.key").write_bytes(BOOK_SOURCES_KEY)
    (config / "client_secrets.json").write_text('{"canary": "oauth-secret"}')
    (config / "user_profiles.json").write_text("{}")
    (config / ".cwa_migrations").mkdir()
    (config / ".cwa_migrations" / "done").write_text("1")
    (config / "reader-fonts").mkdir()
    (config / "reader-fonts" / "a.woff2").write_bytes(b"font")
    (config / "annotation-backups" / "1").mkdir(parents=True)
    (config / "annotation-backups" / "1" / "2.json.gz").write_bytes(b"notes")
    # What must never be in an archive.
    (config / "calibre-web.log").write_text("log line")
    (config / "thumbnails").mkdir()
    (config / "thumbnails" / "t.jpg").write_bytes(b"jpg")
    (config / "processed_books").mkdir()
    (config / "processed_books" / "b.epub").write_bytes(b"book")
    where = config_backup.locations(config / "app.db", config / "cwa.db", library / "metadata.db", config)
    where["plugins"] = None
    yield where, {"dir": str(library), "split": True, "split_dir": "/mnt/calibre"}
    for connection in held:
        connection.close()


def _members(path):
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _make(server, **options):
    where, library = server
    entry = config_backup.create(where, library, **options)
    return entry, config_backup.archives_dir() / entry["name"]


@pytest.mark.unit
def test_a_database_that_is_being_written_is_copied_with_its_newest_rows(server, tmp_path):
    entry, path = _make(server)
    (tmp_path / "out").mkdir()
    with zipfile.ZipFile(path) as archive:
        archive.extract("databases/app.db", tmp_path / "out")
    rows = sqlite3.connect(str(tmp_path / "out" / "databases" / "app.db")).execute("SELECT v FROM t").fetchall()
    assert rows == [("admin",)]
    assert entry["missing"] == [] and entry["unhealthy"] == []


@pytest.mark.unit
def test_only_the_listed_files_are_in_the_archive(server):
    _, path = _make(server)
    names = set(_members(path))
    assert {"manifest.json", "databases/app.db", "databases/cwa.db", "databases/metadata.db",
            "config/user_profiles.json", "config/.cwa_migrations/done",
            "config/reader-fonts/a.woff2", "config/annotation-backups/1/2.json.gz"} <= names
    assert not [name for name in names if any(bit in name for bit in ("log", "thumbnails", "processed_books", "backup/archives"))]


@pytest.mark.unit
def test_earlier_backups_do_not_end_up_inside_the_next_one(server):
    first, _ = _make(server, now=datetime(2030, 1, 1, tzinfo=timezone.utc))
    second, path = _make(server, now=datetime(2030, 1, 2, tzinfo=timezone.utc))
    assert [item["name"] for item in config_backup.listing()] == [second["name"], first["name"]]
    assert not any(config_backup.BASE in name for name in _members(path))


@pytest.mark.unit
def test_without_a_passphrase_no_key_or_secret_is_in_the_archive(server):
    entry, path = _make(server)
    assert entry["secrets"] == "left_out" and entry["encrypted"] is False
    everything = b"".join(_members(path).values())
    assert KEY not in everything and BOOK_SOURCES_KEY not in everything and b"oauth-secret" not in everything
    assert config_backup.SENSITIVE_MEMBER not in _members(path)


@pytest.mark.unit
def test_with_a_passphrase_the_secrets_are_there_but_only_encrypted(server):
    entry, path = _make(server, passphrase=PASSPHRASE)
    assert entry["secrets"] == "included" and entry["encrypted"] is True
    everything = b"".join(_members(path).values())
    assert KEY not in everything and BOOK_SOURCES_KEY not in everything and b"oauth-secret" not in everything
    opened = config_backup.open_sensitive(path, PASSPHRASE)
    assert opened[".key"] == KEY and opened["acquisition.key"] == BOOK_SOURCES_KEY
    assert b"oauth-secret" in opened["client_secrets.json"]
    with pytest.raises(config_backup.BackupError) as wrong:
        config_backup.open_sensitive(path, "not the passphrase")
    assert wrong.value.code == "wrong_passphrase"


@pytest.mark.unit
def test_the_file_name_and_zip_comment_say_whether_the_key_files_are_locked_in(server):
    locked, locked_path = _make(server, passphrase=PASSPHRASE, now=datetime(2030, 1, 1, tzinfo=timezone.utc))
    open_, open_path = _make(server, now=datetime(2030, 1, 2, tzinfo=timezone.utc))
    assert locked["name"] == "20300101-000000Z-Calibre-Web-NextGen-config-backup-passphrase.zip"
    assert open_["name"] == "20300102-000000Z-Calibre-Web-NextGen-config-backup-no-passphrase.zip"
    assert b"included, locked with the passphrase" in zipfile.ZipFile(locked_path).comment
    assert b"left out, no passphrase was given" in zipfile.ZipFile(open_path).comment


@pytest.mark.unit
def test_a_passphrase_with_no_key_files_to_lock_is_not_claimed_in_the_name(server):
    where, _ = server
    for name in config_backup.SENSITIVE_FILES:
        (where["key_dir"] / name).unlink(missing_ok=True)
    entry, path = _make(server, passphrase=PASSPHRASE)
    assert entry["name"].endswith("-no-passphrase.zip") and entry["secrets"] == "none"
    assert b"none to include" in zipfile.ZipFile(path).comment


@pytest.mark.unit
def test_two_backups_in_the_same_second_are_refused_whatever_their_marker(server):
    moment = datetime(2030, 1, 1, tzinfo=timezone.utc)
    _make(server, now=moment)
    with pytest.raises(config_backup.BackupError) as again:
        config_backup.create(*server, passphrase=PASSPHRASE, now=moment)
    assert again.value.code == "busy"


@pytest.mark.unit
def test_a_short_passphrase_is_refused_before_anything_is_written(server):
    with pytest.raises(config_backup.BackupError) as short:
        config_backup.create(*server, passphrase="short")
    assert short.value.code == "passphrase" and short.value.status == 400
    assert config_backup.listing() == []


@pytest.mark.unit
def test_the_two_optional_folders_can_be_left_out(server):
    _, path = _make(server, fonts=False, annotations=False)
    assert not [name for name in _members(path) if "reader-fonts" in name or "annotation-backups" in name]
    assert json.loads(_members(path)["manifest.json"])["options"] == {"fonts": False, "annotations": False}


@pytest.mark.unit
def test_the_manifest_records_where_the_library_was_and_hashes_every_file(server):
    where, library = server
    _, path = _make(server)
    manifest = json.loads(_members(path)["manifest.json"])
    assert manifest["library"] == {"dir": library["dir"], "split": True, "split_dir": "/mnt/calibre"}
    members = _members(path)
    for item in manifest["files"]:
        assert hashlib.sha256(members[item["path"]]).hexdigest() == item["sha256"]


@pytest.mark.unit
def test_a_missing_library_database_is_reported_not_fatal(server):
    where, library = server
    where["metadata_db"].unlink()
    entry, _ = _make(server)
    assert entry["missing"] == ["metadata.db"]


@pytest.mark.unit
def test_links_inside_the_folders_are_not_followed(server, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret outside the config")
    (tmp_path / "config" / "reader-fonts" / "link.txt").symlink_to(outside)
    _, path = _make(server)
    assert b"secret outside the config" not in b"".join(_members(path).values())


@pytest.mark.unit
def test_only_names_in_the_folders_own_format_can_be_downloaded_or_deleted(server, tmp_path):
    entry, _ = _make(server)
    (config_backup.archives_dir() / "notes.zip").write_text("not a backup")
    assert [item["name"] for item in config_backup.listing()] == [entry["name"]]
    for bad in ("../../app.db", "notes.zip", "20260101-000000Z-x.zip", "20260101-000000Z-Calibre-Web-NextGen-config-backup.zip", entry["name"] + "/..", None):
        with pytest.raises(config_backup.BackupError) as refused:
            config_backup.resolve(bad)
        assert refused.value.status == 404
    config_backup.delete(entry["name"])
    assert config_backup.listing() == []


@pytest.mark.unit
def test_a_backup_cannot_start_while_another_is_being_made(server):
    folder = config_backup._prepare_folder()
    with config_backup._Lock(folder):
        with pytest.raises(config_backup.BackupError) as busy:
            config_backup.create(*server)
    assert busy.value.code == "busy" and busy.value.status == 409
    assert config_backup.create(*server)["readable"]


@pytest.mark.unit
def test_a_damaged_database_is_still_backed_up_and_flagged(server, monkeypatch):
    real = config_backup._snapshot
    monkeypatch.setattr(config_backup, "_snapshot", lambda source, directory, name: (real(source, directory, name)[0], "row 3 missing"))
    entry, path = _make(server)
    assert entry["unhealthy"] == ["app.db", "cwa.db", "metadata.db"]
    assert "databases/app.db" in _members(path)


@pytest.mark.unit
def test_what_a_backup_that_was_cut_short_left_behind_is_removed(server):
    """A server stopped halfway leaves unlocked copies of the databases."""
    _entry, kept = _make(server, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
    folder = config_backup.archives_dir()
    (folder / ".snap-old").mkdir()
    (folder / ".snap-old" / "app.db").write_bytes(b"users")
    (folder / ".abc.part").write_bytes(b"half a zip")

    _entry, made = _make(server)

    assert sorted(path.name for path in folder.iterdir()) == sorted([".lock", kept.name, made.name])
