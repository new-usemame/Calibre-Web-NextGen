# SPDX-License-Identifier: GPL-3.0-or-later
"""A file the library does not take is reported and kept, never just gone (#2802)."""

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import cps
from cps import constants
from cps.services import ingest_results
from tests.unit import test_2544_ingest_no_guessed_book_id as ingest_world
from tests.unit.koreader_library_world import LibraryWorld
from tests.unit.test_ingest_folder_labels import _load_calibre_helper as calibre_helper

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SERVICE = ROOT / "scripts" / "services" / "cwa-ingest-service.sh"
ingest_processor = ingest_world.ingest_processor


# --- the Calibre helper -----------------------------------------------------

class _Cache:
    """One library book that already has a PDF."""

    def __init__(self):
        self.changed = []

    def data_for_find_identical_books(self):
        return None

    def formats(self, _book_id):
        return ("PDF",)

    def add_format(self, book_id, *_args, **_kwargs):
        self.changed.append(("format", book_id))

    def add_books(self, *_args, **_kwargs):
        self.changed.append(("book", 8))
        return [8], []

    def dump_metadata(self, book_ids):
        self.changed.append(("dump", set(book_ids)))


@pytest.mark.parametrize("setting, marked", [
    ("ignore", []), ("disabled", []), ("new_record", [{8}]), ("overwrite", [{7}]),
])
def test_only_a_book_that_took_the_file_is_marked_as_holding_it(monkeypatch, tmp_path, setting, marked):
    helper = calibre_helper(monkeypatch)
    marks = []
    monkeypatch.setattr(helper, "find_identical_books", lambda *_a: {7})
    monkeypatch.setattr(helper, "attach_marker", lambda _cache, ids, _digest: marks.append(set(ids)))
    cache = _Cache()

    added, updated, books = helper.add_with_automerge(cache, object(), "PDF", "x.pdf", setting, "d" * 64)

    assert marks == marked
    if not marked:
        assert (added, updated, books) == (set(), set(), {7})
        assert cache.changed == []


# --- the importer -----------------------------------------------------------

class _ResultsDb(ingest_world._ImportDb):
    def __init__(self):
        super().__init__()
        self.results = []

    def ingest_result_add(self, **row):
        self.results.append(row)


@pytest.fixture
def world(ingest_processor, monkeypatch, tmp_path):
    """main() over a real processor whose Calibre helper is replaced."""
    module = ingest_processor
    processor, touched = ingest_world._processor(module, tmp_path, monkeypatch)
    source = tmp_path / "Field Guide.pdf"
    source.write_bytes(b"the newer edition")
    processed = tmp_path / "processed"
    monkeypatch.setattr(module, "backup_destinations",
                        {"failed": str(processed / "failed"), "not_added": str(processed / "not_added")})
    monkeypatch.setattr(module, "failed_backup_dir", lambda: str(processed / "failed"))
    for name in ("_acquire_process_lock_or_exit", "mark_ingest_batch_active", "clear_ingest_batch_active"):
        monkeypatch.setattr(module, name, lambda: None)
    monkeypatch.setattr(module, "initialize_runtime", lambda: True)

    processor.filepath = str(source)
    processor.filename = processor.original_filename = source.name
    processor.input_format = processor.target_format = "pdf"
    processor.is_target_format = True
    processor.ingest_ignored_formats = []
    processor.convert_ignored_formats = []
    processor.convert_retained_formats = []
    processor.auto_convert_on = False
    processor.can_convert = True
    processor.uploader_user_id = None
    processor.cwa_settings.update(
        auto_ingest_automerge="ignore", auto_backup_imports=True, ingest_timeout_minutes=1)
    processor.db = _ResultsDb()
    processor.is_file_in_use = lambda *_a, **_k: True
    processor.is_supported_audiobook = lambda: False
    processor.set_library_permissions = lambda: None
    processor.delete_current_file = lambda: source.unlink(missing_ok=True)
    processor.record_original_filename = lambda added=True: None

    def helper_says(**result):
        processor._run_calibre_transaction = (
            lambda _staged, _identity, _imported, _source, _metadata, action:
            {"status": "inspect", "formats": []} if action == "inspect"
            else {"added_ids": [], "updated_ids": [], "book_ids": [], **result})

    monkeypatch.setattr(module, "NewBookProcessor", lambda _path: processor)
    processor.helper_says = helper_says
    processor.source, processor.processed, processor.touched = source, processed, touched
    processor.run = lambda: module.main(str(source))
    processor.module = module
    return processor


def _only_result(processor):
    assert len(processor.db.results) == 1, processor.db.results
    return processor.db.results[0]


def test_a_file_the_library_turns_away_is_reported_and_copied(world):
    world.helper_says(status="kept_existing", book_ids=[3])
    before = ingest_world._unrelated_row(world)

    assert world.run() == 0

    row = _only_result(world)
    assert (row["result"], row["book_id"], row["filename"]) == ("kept_existing", 3, "Field Guide.pdf")
    assert Path(row["saved_to"]).read_bytes() == b"the newer edition"
    assert not world.source.exists()
    # The book that was already there is left alone.
    assert world.touched == []
    assert world.db.entries == []
    assert ingest_world._unrelated_row(world) == before


def test_a_second_turned_away_edition_does_not_replace_the_first_copy(world):
    kept = world.processed / "not_added"
    kept.mkdir(parents=True)
    (kept / "Field Guide.pdf").write_bytes(b"an earlier one")
    world.helper_says(status="kept_existing", book_ids=[3])

    world.run()

    assert (kept / "Field Guide.pdf").read_bytes() == b"an earlier one"
    assert Path(_only_result(world)["saved_to"]).read_bytes() == b"the newer edition"


def test_turning_the_same_file_away_twice_keeps_one_copy(world):
    world.helper_says(status="kept_existing", book_ids=[3])

    for _ in range(2):
        world.source.write_bytes(b"the newer edition")
        world.run()

    first, second = world.db.results
    assert first["saved_to"] == second["saved_to"]
    assert len(list((world.processed / "not_added").iterdir())) == 1


def test_with_backups_off_the_result_says_that_no_copy_was_kept(world):
    world.cwa_settings["auto_backup_imports"] = False
    world.helper_says(status="kept_existing", book_ids=[3])

    world.run()

    assert _only_result(world)["saved_to"] is None


def test_the_file_stays_when_its_copy_cannot_be_made(world):
    world.processed.write_text("a file where the folder should be")
    world.helper_says(status="kept_existing", book_ids=[3])

    assert world.run() == 3

    assert world.source.read_bytes() == b"the newer edition"
    assert _only_result(world)["result"] == "retained"


def test_the_same_bytes_again_are_reported_as_already_imported(world):
    world._content_marker_book_ids = lambda *_a: [3]

    assert world.run() == 0

    row = _only_result(world)
    assert (row["result"], row["book_id"]) == ("already_imported", 3)
    assert Path(row["saved_to"]).is_file()


@pytest.mark.parametrize("ignored, result", [([], "imported_large_scan"), (["pdf"], "imported")])
def test_a_scan_too_large_to_convert_is_reported_as_that(world, monkeypatch, ignored, result):
    """#3293: not as a failed conversion, nor when the settings leave PDFs alone."""
    world.is_target_format, world.auto_convert_on = False, True
    world.target_format, world.convert_ignored_formats = "epub", ignored
    monkeypatch.setattr(world.module, "_is_heavy_scan", lambda _path: True)
    world.helper_says(status="added", added_ids=[7], book_ids=[7])

    assert world.run() == 0

    row = _only_result(world)
    assert (row["result"], row["book_id"]) == (result, 7)


def test_a_new_book_is_reported_and_its_upload_sidecar_removed(world):
    sidecar = Path(f"{world.source}.cwa.json")
    sidecar.write_text(json.dumps({"action": "import", "original_filename": "Field Guide.pdf"}))
    world.helper_says(status="imported", added_ids=[1], book_ids=[1])

    assert world.run() == 0

    row = _only_result(world)
    assert (row["result"], row["book_id"]) == ("imported", 1)
    assert not world.source.exists() and not sidecar.exists()


@pytest.mark.parametrize("copy_works", [True, False])
def test_an_unsupported_file_is_copied_or_left_in_place(world, copy_works):
    world.is_target_format = world.can_convert = False
    if not copy_works:
        world.processed.write_text("a file where the folder should be")

    world.run()

    if copy_works:
        row = _only_result(world)
        assert row["result"] == "failed"
        assert Path(row["saved_to"]).read_bytes() == b"the newer edition"
    else:
        assert world.source.read_bytes() == b"the newer edition"
        assert _only_result(world)["result"] == "retained"


def test_a_second_rejected_file_of_the_same_name_does_not_replace_the_first(world):
    """The failed folder may hold the only copy there is (#3177)."""
    world.is_target_format = world.can_convert = False
    for content in (b"first file", b"second file", b"first file"):
        world.source.write_bytes(content)
        world.run()

    copies = [Path(row["saved_to"]) for row in world.db.results]
    assert [copy.read_bytes() for copy in copies] == [b"first file", b"second file", b"first file"]
    assert len(list((world.processed / "failed").iterdir())) == 2


def test_a_copy_that_breaks_off_leaves_the_file_and_no_half_copy(world, monkeypatch):
    world.is_target_format = world.can_convert = False

    def disk_full(_source, target, **_kwargs):
        Path(target).write_bytes(b"the ne")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(world.module.shutil, "copy", disk_full)

    assert world.run() == 3

    assert world.source.read_bytes() == b"the newer edition"
    assert list((world.processed / "failed").iterdir()) == []
    assert _only_result(world)["result"] == "retained"


@pytest.mark.parametrize("name, reason", [
    ("A. Author - Titlepdf", "The file name has no extension"),
    ("Field Guide.xyz", "XYZ files are not supported"),
])
def test_the_reason_names_a_format_only_when_the_file_has_one(world, name, reason):
    world.is_target_format = world.can_convert = False
    world.filename = name
    world.run()
    assert _only_result(world)["detail"].startswith(reason)


def test_an_import_survives_a_results_table_that_cannot_be_written(world):
    def broken(**_row):
        raise sqlite3.OperationalError("database is locked")

    world.db.ingest_result_add = broken
    world.helper_says(status="imported", added_ids=[1], book_ids=[1])

    assert world.run() == 0
    assert not world.source.exists()


# --- the ingest service -----------------------------------------------------

@pytest.mark.skipif(sys.platform == "darwin", reason="the service needs bash 4")
@pytest.mark.parametrize("copy_works", [True, False])
def test_a_timed_out_file_is_moved_or_left_in_place(tmp_path, copy_works):
    watch, processed = tmp_path / "watch", tmp_path / "processed"
    watch.mkdir()
    processed.mkdir()
    source = watch / "Huge Scan.pdf"
    source.write_bytes(b"pages")
    failed = processed / "failed"
    env = {
        **os.environ, "WATCH_FOLDER": str(watch), "CWA_INGEST_SERVICE_TEST_MODE": "1",
        "CWA_INGEST_RETRY_QUEUE": str(tmp_path / "q"), "CWA_INGEST_STATUS_FILE": str(tmp_path / "s"),
        "CWA_INGEST_PROCESSING_DIR": str(tmp_path / "p"), "CWA_INGEST_RECENT_DIR": str(tmp_path / "r"),
        "CWA_DB_PATH": str(tmp_path), "CWA_PYTHON": sys.executable,
    }
    if copy_works:
        failed.mkdir()
    else:
        failed.write_text("a file where the folder should be")
    done = subprocess.run(
        ["bash", "-c", f'source "{SERVICE}" >/dev/null; FAILED_BOOKS_DIR="$2"; '
                       'set_aside_timed_out_file "$1" safety_timeout', "_", str(source), str(failed)],
        env=env, capture_output=True, text=True, timeout=60)

    with sqlite3.connect(tmp_path / "cwa.db") as con:
        rows = con.execute("SELECT filename, result, saved_to FROM cwa_ingest_results").fetchall()
    assert len(rows) == 1, done.stderr
    filename, result, saved_to = rows[0]
    assert filename == "Huge Scan.pdf"
    if copy_works:
        assert result == "timed_out"
        assert Path(saved_to).read_bytes() == b"pages"
        assert not source.exists()
    else:
        assert (result, saved_to) == ("retained", None)
        assert source.read_bytes() == b"pages"


# --- the records ------------------------------------------------------------

def test_a_file_that_is_tried_again_keeps_one_row(temp_cwa_db):
    for result in ("retrying", "retrying", "imported"):
        temp_cwa_db.ingest_result_add(ingest_path="/in/a.epub", filename="a.epub", result=result)
    # Another file that later has the same path is its own row.
    temp_cwa_db.ingest_result_add(ingest_path="/in/a.epub", filename="a.epub", result="kept_existing")

    assert [row["result"] for row in temp_cwa_db.get_ingest_results()] == ["kept_existing", "imported"]


def test_old_records_are_dropped(temp_cwa_db):
    temp_cwa_db.INGEST_RESULTS_KEPT = 3
    for number in range(6):
        temp_cwa_db.ingest_result_add(ingest_path=f"/in/{number}", filename=str(number), result="imported")

    assert [row["filename"] for row in temp_cwa_db.get_ingest_results()] == ["5", "4", "3"]


# --- what people see --------------------------------------------------------

@pytest.fixture
def people(monkeypatch, tmp_path, temp_cwa_db):
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    uploader = world.add_user("uploader")
    other = world.add_user("other")
    world.add_user("admin").role |= constants.ROLE_ADMIN
    world.session.commit()
    monkeypatch.setattr(ingest_results, "calibre_db", cps.calibre_db)
    world.add_book(1, "Field Guide")
    temp_cwa_db.ingest_result_add(
        ingest_path="/in/new_1_x.pdf", filename="guide.pdf", result="kept_existing", book_id=1,
        saved_to="/config/processed_books/not_added/guide.pdf", detail="a raw error",
        uploader_user_id=uploader.id)
    temp_cwa_db.ingest_result_add(
        ingest_path="/in/dropped.epub", filename="dropped.epub", result="imported", book_id=999)
    yield world, uploader, other
    world.close()


def _items(world, name):
    response = world.browser(name).get("/api/v1/ingest-results")
    assert response.status_code == 200
    assert "no-store" in response.headers["Cache-Control"]
    return response.get_json()["items"]


def test_people_see_their_own_uploads_without_server_paths(people):
    world, _uploader, _other = people

    item, = _items(world, "uploader")

    assert item["filename"] == "guide.pdf"
    assert item["added"] is False
    assert item["book"] == {"id": 1, "title": "Field Guide"}
    assert "copy of your file was kept" in item["message"]
    assert item["saved_to"] is None and item["detail"] is None
    assert _items(world, "other") == []


def test_the_uploader_is_told_why_a_scan_was_not_converted(people, temp_cwa_db):
    world, uploader, _other = people
    temp_cwa_db.ingest_result_add(
        ingest_path="/in/new_2_x.pdf", filename="scan.pdf", result="imported_large_scan", book_id=1,
        uploader_user_id=uploader.id)

    scan = _items(world, "uploader")[0]

    assert scan["added"] is True
    assert "scanned pages are too large" in scan["message"]


def test_an_admin_sees_every_file_and_where_its_copy_is(people):
    world, _uploader, _other = people

    dropped, uploaded = _items(world, "admin")

    assert dropped["filename"] == "dropped.epub"
    assert dropped["book"] is None, "a book that is gone is not linked"
    assert uploaded["saved_to"].endswith("not_added/guide.pdf")
    assert uploaded["detail"] == "a raw error"
