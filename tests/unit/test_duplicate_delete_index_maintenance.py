from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import copy
import pytest
import importlib.util
import pathlib
import sys


def _install_stub(name, attrs=None):
    module = ModuleType(name)
    if attrs:
        for key, value in attrs.items():
            setattr(module, key, value)
    sys.modules[name] = module
    return module


class _Logger:
    def debug(self, *args, **kwargs):
        return None

    def info(self, *args, **kwargs):
        return None

    def warning(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None

    def error_or_exception(self, *args, **kwargs):
        return None


class _Field:
    def __eq__(self, other):
        return ("eq", other)


class _Query:
    def __init__(self, calls):
        self.calls = calls

    def filter(self, *args, **kwargs):
        return self

    def delete(self):
        self.calls.append("format-delete")
        return 1


class _Session:
    def __init__(self, calls):
        self.calls = calls

    def query(self, *args, **kwargs):
        return _Query(self.calls)

    def commit(self):
        self.calls.append("commit")

    def rollback(self):
        self.calls.append("rollback")

    def close(self):
        self.calls.append("close")


class _CwaDB:
    instances = []

    def __init__(self):
        self.invalidated = False
        self.cache_updates = []
        self.cwa_settings = {"duplicate_detection_enabled": 1}
        self.resolutions = []
        self.scheduled_cancelled = []
        self.__class__.instances.append(self)

    def invalidate_duplicate_cache(self):
        self.invalidated = True
        return True

    def update_duplicate_cache(self, duplicate_groups, total_count, max_book_id=None):
        self.cache_updates.append((duplicate_groups, total_count, max_book_id))
        return True

    def close(self):
        return None

    def log_duplicate_resolution(self, **kwargs):
        self.resolutions.append(kwargs)

    def scheduled_cancel_for_book(self, book_id):
        self.scheduled_cancelled.append(book_id)
        return 0


def _clear_modules():
    for name in list(sys.modules):
        if (
            name == "cps"
            or name.startswith("cps.")
            or name == "cwa_db"
            or name == "flask"
            or name == "flask_babel"
            or name == "sqlalchemy"
            or name.startswith("sqlalchemy.")
            or name == "werkzeug"
            or name.startswith("werkzeug.")
        ):
            sys.modules.pop(name, None)


def _decorator(func=None, *args, **kwargs):
    if func is None:
        return lambda wrapped: wrapped
    return func


def _install_common_web_stubs():
    class _Blueprint:
        def __init__(self, *args, **kwargs):
            return None

        def route(self, *args, **kwargs):
            return lambda wrapped: wrapped

    _install_stub(
        "flask",
        {
            "Blueprint": _Blueprint,
            "request": SimpleNamespace(form=SimpleNamespace(to_dict=lambda: {}), headers={}, files={}),
            "flash": lambda *args, **kwargs: None,
            "redirect": lambda location: location,
            "url_for": lambda endpoint, **kwargs: f"/{endpoint}",
            "abort": lambda code: (_ for _ in ()).throw(RuntimeError(code)),
            "Response": lambda body=None, **kwargs: body,
            "jsonify": lambda *args, **kwargs: {"args": args, "kwargs": kwargs},
            "copy_current_request_context": lambda func: func,
        },
    )
    _install_stub(
        "flask_babel",
        {
            "gettext": lambda text, **kwargs: text % kwargs if kwargs else text,
            "lazy_gettext": lambda text, **kwargs: text % kwargs if kwargs else text,
            "get_locale": lambda: "en",
        },
    )
    _install_stub("werkzeug")
    _install_stub("werkzeug.utils", {"secure_filename": lambda value: value})


# Calls into the duplicate index made while a book is deleted. A full rebuild
# (get_duplicate_groups_from_index with no candidates) reloads every duplicate
# group in the library inside the request; on a large library that blocked the
# HTTP worker (#2751).
_index_calls = []
_merge_raises = []


def _record_full_rebuild(settings, include_dismissed=False, **kwargs):
    _index_calls.append(("full-rebuild", kwargs.get("candidate_book_ids")))
    return []


def _record_incremental_merge(candidate_book_ids, settings, preserve_pending=False):
    assert preserve_pending is True, "a delete must not clear a pending full scan"
    _index_calls.append(("merge", sorted(candidate_book_ids)))
    if _merge_raises:
        raise RuntimeError("merge failed")
    return {"updated": True, "pending": False, "merged_count": 0}


def _load_editbooks_module(delete_key_calls):
    _clear_modules()
    _install_common_web_stubs()

    cps = _install_stub("cps")
    logger = _install_stub("cps.logger", {"create": lambda: _Logger()})
    staged_format = SimpleNamespace(
        finalize=lambda: (True, None),
        restore=lambda: (True, None),
    )
    helper = _install_stub(
        "cps.helper",
        {
            "delete_book": lambda *args, **kwargs: (True, None),
            "stage_book_format_delete": lambda *args, **kwargs: (staged_format, None),
        },
    )
    config = _install_stub("cps.config", {"get_book_path": lambda: "/library"})
    calls = []
    calibre_db = _install_stub(
        "cps.calibre_db",
        {
            "get_filtered_book": lambda book_id, **kwargs: SimpleNamespace(id=book_id, path="Author/Title (%s)" % book_id),
            "session": _Session(calls),
        },
    )
    data_cls = SimpleNamespace(book=_Field(), format=_Field())
    db = _install_stub("cps.db", {"Data": data_cls})
    current_user = SimpleNamespace(role_delete_books=lambda: True, role_edit=lambda: True, id=1)

    cps.logger = logger
    cps.helper = helper
    cps.config = config
    cps.calibre_db = calibre_db
    cps.db = db

    for name in ("constants", "isoLanguages", "gdriveutils", "hierarchy", "uploader"):
        module = _install_stub(f"cps.{name}")
        setattr(cps, name, module)

    _install_stub("cps.ub")
    _install_stub(
        "cps.user_book_data",
        {"migrate_user_book_data": lambda *a, **k: None,
         "purge_user_book_data": lambda *a, **k: None},
    )
    _install_stub(
        "cps.kobo_sync_status",
        {
            "remove_synced_book": lambda *args, **kwargs: calls.append("kobo"),
            "change_archived_books": lambda *args, **kwargs: None,
        },
    )
    _install_stub("cps.clean_html", {"clean_string": lambda value: value})
    _install_stub("cps.services")
    _install_stub("cps.services.worker", {"WorkerThread": SimpleNamespace(get_instance=lambda: None)})

    from contextlib import contextmanager

    @contextmanager
    def _noop_lock(*args, **kwargs):
        yield

    _install_stub("cps.services.calibre_db_lock", {"metadata_db_write_lock": _noop_lock})
    _install_stub("cps.services.parallel")
    _install_stub("cps.services.hardcover_exclusions")
    _install_stub("cps.services.page_counts")
    _install_stub("cps.services.kepub_package_normalizer", {"normalize_kepub_package": lambda *a, **k: None})
    _install_stub("cps.services.pubdate_parse", {"parse_partial_pubdate": lambda value: value})
    _install_stub("cps.services.value_map", {"map_incoming": lambda field, values, *_: list(values)})
    _install_stub("cps.config_sql", {"uploads_enabled": lambda: True})
    _install_stub("cps.sqlite_utils", {"network_share_mode_enabled": lambda: False})
    _install_stub("cps.tasks")
    _install_stub("cps.tasks.upload", {"TaskUpload": object})
    _install_stub("cps.render_template", {"render_title_template": lambda *args, **kwargs: ""})
    _install_stub("cps.schedule", {"get_next_duplicate_scan_run": lambda settings: None})
    _install_stub("cps.duplicate_notice", {"duplicate_setup_notice_file": lambda user_id: "/config/cwa_duplicate_index_setup_notice_%s" % user_id})
    _install_stub("cps.redirect", {"get_redirect_location": lambda location, endpoint: location or f"/{endpoint}"})
    _install_stub("cps.file_helper", {"validate_mime_type": lambda *args, **kwargs: True})
    _install_stub("cps.cwa_functions", {"get_ingest_dir": lambda: "/ingest"})
    _install_stub(
        "cps.usermanagement",
        {"user_login_required": _decorator, "login_required_if_no_ano": _decorator},
    )
    _install_stub("cps.string_helper", {"strip_whitespaces": lambda value: value.strip(),
                                        "has_same_words": lambda sort, name: False,
                                        "replace_author_sort": lambda text, old, new: text})
    _install_stub("cps.cw_login", {"current_user": current_user, "login_required": _decorator})
    _install_stub(
        "cps.duplicate_index",
        {
            "delete_book_keys": lambda ids: delete_key_calls.append(list(ids)),
            "get_duplicate_groups_from_index": _record_full_rebuild,
            "merge_affected_groups_into_cache": _record_incremental_merge,
            "_current_max_book_id": lambda: 1,
        },
    )
    cwa_db = _install_stub("cwa_db", {"CWA_DB": _CwaDB})
    _install_stub("cps.cwa_db_loader", {"load_cwa_db": lambda: cwa_db})
    _install_stub(
        "sqlalchemy.exc",
        {
            "OperationalError": Exception,
            "IntegrityError": Exception,
            "InterfaceError": Exception,
            "InvalidRequestError": Exception,
        },
    )
    _install_stub("sqlalchemy.orm", {"with_parent": lambda *args, **kwargs: None})
    _install_stub("sqlalchemy.orm.exc", {"StaleDataError": Exception})
    _install_stub("sqlalchemy.sql")
    _install_stub("sqlalchemy.sql.expression", {"func": SimpleNamespace()})

    editbooks_path = pathlib.Path(__file__).resolve().parents[2] / "cps" / "editbooks.py"
    spec = importlib.util.spec_from_file_location("cps.editbooks", editbooks_path)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "cps"
    sys.modules["cps.editbooks"] = module
    spec.loader.exec_module(module)
    module.render_delete_book_result = lambda *args, **kwargs: "deleted"
    module.delete_whole_book = lambda book_id, book: calls.append(("whole", book_id))
    return module, calls


def _load_duplicates_module(delete_key_calls, *, user_data_commit_result=True):
    _clear_modules()
    _install_common_web_stubs()

    cps = _install_stub("cps")
    logger = _install_stub("cps.logger", {"create": lambda: _Logger()})
    calls = []
    session = _Session(calls)
    calibre_books = {}
    calibre_db = _install_stub(
        "cps.calibre_db",
        {
            "ensure_session": lambda: calls.append("ensure-session"),
            "get_book": lambda book_id: calibre_books.get(book_id),
            "session": session,
        },
    )
    constants = _install_stub(
        "cps.constants",
        {"SCRIPTS_DIR": str(pathlib.Path(__file__).resolve().parents[2] / "scripts")},
    )
    helper = _install_stub(
        "cps.helper",
        {"delete_book": lambda book, *args, **kwargs: calls.append(("files", book.id)) or (True, None)},
    )
    config = _install_stub(
        "cps.config",
        {"config_calibre_dir": "/library", "get_book_path": lambda: "/library"},
    )
    db = _install_stub("cps.db", {"Books": SimpleNamespace(id=_Field())})
    current_user = SimpleNamespace(is_authenticated=True, id=9, role_admin=lambda: True, role_edit=lambda: True)

    cps.logger = logger
    cps.calibre_db = calibre_db
    cps.constants = constants
    cps.helper = helper
    cps.config = config
    cps.db = db

    _install_stub("cps.ub", {"init_db_thread": lambda: calls.append("init-db-thread"),
                             "session_commit": lambda *a, **k: user_data_commit_result})
    _install_stub(
        "cps.user_book_data",
        {"migrate_user_book_data": lambda source, target: calls.append(("migrate", source, target)),
         "purge_user_book_data": lambda *a, **k: None},
    )
    _install_stub(
        "cps.kobo_sync_status",
        {"record_book_deletion": lambda book_id, uuid: calls.append(("tombstone", book_id))},
    )
    _install_stub("cps.csrf", {"exempt": _decorator})
    _install_stub("cps.admin", {"admin_required": _decorator})
    _install_stub("cps.usermanagement", {"login_required_if_no_ano": _decorator})
    _install_stub("cps.render_template", {"render_title_template": lambda *args, **kwargs: ""})
    _install_stub("cps.schedule", {"get_next_duplicate_scan_run": lambda settings: None})
    _install_stub("cps.duplicate_notice", {"duplicate_setup_notice_file": lambda user_id: "/config/cwa_duplicate_index_setup_notice_%s" % user_id})
    _install_stub("cps.cw_login", {"current_user": current_user})
    _install_stub(
        "cps.services.worker",
        {
            "WorkerThread": SimpleNamespace(get_instance=lambda: None),
            "STAT_FINISH_SUCCESS": "success",
            "STAT_FAIL": "fail",
            "STAT_ENDED": "ended",
            "STAT_CANCELLED": "cancelled",
        },
    )
    _install_stub("cps.services")
    _install_stub("cps.editbooks", {"delete_whole_book": lambda book_id, book: calls.append(("whole", book_id))})
    _install_stub(
        "cps.duplicate_index",
        {
            "delete_book_keys": lambda ids: delete_key_calls.append(list(ids)),
            "get_duplicate_groups_from_index": lambda settings, include_dismissed=False: [],
            "_current_max_book_id": lambda: 1,
        },
    )
    cwa_db = _install_stub("cwa_db", {"CWA_DB": _CwaDB})
    _install_stub("cps.cwa_db_loader", {"load_cwa_db": lambda: cwa_db})
    _install_stub(
        "sqlalchemy",
        {
            "func": SimpleNamespace(),
            "and_": lambda *args: args,
            "or_": lambda *args: args,
            "case": lambda *args, **kwargs: ("case", args, kwargs),
        },
    )
    _install_stub("sqlalchemy.sql")
    _install_stub("sqlalchemy.sql.expression", {"true": lambda: True, "false": lambda: False})
    _install_stub("sqlalchemy.orm", {"joinedload": lambda *args, **kwargs: None})

    duplicates_path = pathlib.Path(__file__).resolve().parents[2] / "cps" / "duplicates.py"
    spec = importlib.util.spec_from_file_location("cps.duplicates", duplicates_path)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "cps"
    sys.modules["cps.duplicates"] = module
    spec.loader.exec_module(module)
    return module, calibre_books, calls


@pytest.mark.parametrize('change', ['none', 'new-book', 'strategy', 'edition', 'empty-preview'])
def test_execute_resolution_only_deletes_the_reviewed_plan(change):
    """A late import, strategy change or edition edit must require another preview.

    Drives the route through the real planner and deletion orchestrator. A stale
    plan must fail before backups, user-data migration, tombstones or deletion.
    """
    module, books, calls = _load_duplicates_module([])
    books.update({
        i: SimpleNamespace(id=i, title='Dune', timestamp=datetime(2024, 1, i),
                           data=[], path=f'Dune {i}', publishers=[], pubdate=None)
        for i in (1, 2)
    })
    groups = [{'group_hash': 'dune', 'title': 'Dune', 'author': 'Frank Herbert',
               'books': list(books.values())}]
    module._get_duplicate_groups_for_resolution = lambda user_id: groups
    module.request.json = {'strategy': 'newest'}
    module.request.get_json = lambda **kwargs: module.request.json
    preview = copy.deepcopy(module.preview_resolution()['args'][0]['preview'])
    assert preview[0]['kept_book_id'] == 2
    assert preview[0]['deleted_book_ids'] == [1]
    assert not any(isinstance(call, tuple) for call in calls), calls

    strategy = 'newest'
    if change == 'new-book':
        books[3] = SimpleNamespace(id=3, title='Dune', timestamp=datetime(2024, 1, 3),
                                   data=[], path='Dune 3', publishers=[], pubdate=None)
        groups[0]['books'].append(books[3])
    elif change == 'strategy':
        strategy = 'oldest'
    elif change == 'edition':
        books[1].publishers = [SimpleNamespace(name='A different translation')]
    elif change == 'empty-preview':
        preview = []
    module.request.json = {'strategy': strategy, 'expected_preview': preview}
    with patch('os.path.exists', return_value=False), patch('os.makedirs') as mkdir:
        result = module.execute_resolution()['args'][0]
    deletions = [call for call in calls if isinstance(call, tuple) and call[0] == 'whole']
    if change == 'none':
        assert result['success'] is True, result
        assert deletions == [('whole', 1)]
    else:
        assert result['success'] is False, result
        assert result['deleted_count'] == 0
        assert deletions == []
        assert not any(isinstance(call, tuple) for call in calls), calls
        mkdir.assert_not_called()
    assert not module._AUTO_RESOLVE_LOCK.locked()


def test_delete_book_from_table_whole_book_refreshes_only_the_affected_groups():
    _CwaDB.instances = []
    _index_calls[:] = []
    delete_key_calls = []
    module, calls = _load_editbooks_module(delete_key_calls)

    result = module.delete_book_from_table(12, "", True)

    assert result == "deleted"
    assert ("whole", 12) in calls
    assert "commit" in calls
    # The incremental merge drops the book's keys itself, after it has read
    # which groups the book belonged to; nothing reloads the whole library.
    assert _index_calls == [("merge", [12])]
    assert all(instance.cache_updates == [] for instance in _CwaDB.instances)
    assert all(instance.invalidated is False for instance in _CwaDB.instances)


def test_delete_book_from_table_marks_cache_stale_when_the_incremental_merge_fails():
    _CwaDB.instances = []
    _index_calls[:] = []
    _merge_raises[:] = [True]
    delete_key_calls = []
    try:
        module, calls = _load_editbooks_module(delete_key_calls)
        result = module.delete_book_from_table(12, "", True)
    finally:
        _merge_raises[:] = []

    assert result == "deleted"
    assert ("whole", 12) in calls
    assert [name for name, _ in _index_calls] == ["merge"]
    assert any(instance.invalidated for instance in _CwaDB.instances)


def test_batched_delete_leaves_the_duplicate_index_to_the_batch_refresh():
    _CwaDB.instances = []
    _index_calls[:] = []
    delete_key_calls = []
    module, calls = _load_editbooks_module(delete_key_calls)

    result = module.delete_book_from_table(12, "", True, skip_cache_invalidation=True)

    assert result == "deleted"
    assert ("whole", 12) in calls
    # Keys stay until the batch merge, which needs them to find the deleted
    # book's surviving group members.
    assert _index_calls == []
    assert delete_key_calls == []
    assert all(instance.cache_updates == [] for instance in _CwaDB.instances)
    assert all(instance.invalidated is False for instance in _CwaDB.instances)


def test_bulk_delete_refreshes_the_cache_once_for_the_whole_selection():
    _CwaDB.instances = []
    _index_calls[:] = []
    delete_key_calls = []
    module, calls = _load_editbooks_module(delete_key_calls)
    queued = []
    module.request = SimpleNamespace(get_json=lambda: {"selections": [3, 4, 5]})
    module._queue_duplicate_scan_after_change = lambda book_ids=None: queued.append(list(book_ids))

    module.delete_selected_books()

    assert [call for call in calls if isinstance(call, tuple) and call[0] == "whole"] == [
        ("whole", 3), ("whole", 4), ("whole", 5)
    ]
    # One incremental merge after all the deletes, never one per book. It runs
    # here rather than only in the queued scan, which is skipped unless the
    # scan frequency is after_import.
    assert _index_calls == [("merge", [3, 4, 5])]
    assert delete_key_calls == []
    assert queued == [[3, 4, 5]]


def test_delete_book_from_table_format_only_keeps_duplicate_keys_and_invalidates_cache():
    _CwaDB.instances = []
    _index_calls[:] = []
    delete_key_calls = []
    module, calls = _load_editbooks_module(delete_key_calls)

    result = module.delete_book_from_table(12, "EPUB", True)

    assert result == "deleted"
    assert "format-delete" in calls
    assert "commit" in calls
    assert delete_key_calls == []
    assert _index_calls == []
    assert _CwaDB.instances[-1].invalidated is True


def test_auto_resolve_duplicates_deletes_duplicate_keys_and_refreshes_cache():
    _CwaDB.instances = []
    delete_key_calls = []
    module, calibre_books, calls = _load_duplicates_module(delete_key_calls)
    kept = SimpleNamespace(
        id=1,
        title="Dune",
        timestamp=datetime(2024, 1, 2, tzinfo=timezone.utc),
        data=[],
        path="Dune",
    )
    deleted = SimpleNamespace(
        id=2,
        title="Dune",
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        data=[],
        path="Dune Copy",
    )
    calibre_books[1] = kept
    calibre_books[2] = deleted

    with patch("os.path.exists", return_value=False), patch("os.makedirs"):
        result = module.auto_resolve_duplicates(
            strategy="newest",
            duplicate_groups=[
                {
                    "group_hash": "abc123",
                    "title": "Dune",
                    "author": "Frank Herbert",
                    "books": [kept, deleted],
                }
            ],
        )

    assert result["success"] is True
    assert result["deleted_count"] == 1
    assert ("whole", 2) in calls
    assert delete_key_calls == [[2]]
    assert _CwaDB.instances[-1].cache_updates == [([], 0, 1)]
    assert _CwaDB.instances[-1].invalidated is False


def test_auto_resolve_dry_run_does_not_invalidate_duplicate_cache():
    _CwaDB.instances = []
    delete_key_calls = []
    module, _calibre_books, calls = _load_duplicates_module(delete_key_calls)
    kept = SimpleNamespace(
        id=1,
        title="Dune",
        timestamp=datetime(2024, 1, 2, tzinfo=timezone.utc),
        data=[],
        path="Dune",
    )
    deleted = SimpleNamespace(
        id=2,
        title="Dune",
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        data=[],
        path="Dune Copy",
    )

    result = module.auto_resolve_duplicates(
        strategy="newest",
        dry_run=True,
        duplicate_groups=[
            {
                "group_hash": "abc123",
                "title": "Dune",
                "author": "Frank Herbert",
                "books": [kept, deleted],
            }
        ],
    )

    assert result["success"] is True
    assert result["deleted_count"] == 1
    assert result["preview"]
    assert ("whole", 2) not in calls
    assert delete_key_calls == []
    assert _CwaDB.instances[-1].invalidated is False


def test_auto_resolve_keeps_loser_when_user_data_migration_commit_fails():
    _CwaDB.instances = []
    delete_key_calls = []
    module, calibre_books, calls = _load_duplicates_module(
        delete_key_calls,
        user_data_commit_result=False,
    )
    kept = SimpleNamespace(
        id=1,
        title="Dune",
        timestamp=datetime(2024, 1, 2, tzinfo=timezone.utc),
        data=[],
        path="Dune",
    )
    deleted = SimpleNamespace(
        id=2,
        title="Dune",
        timestamp=datetime(2024, 1, 1, tzinfo=timezone.utc),
        data=[],
        path="Dune Copy",
    )
    calibre_books[1] = kept
    calibre_books[2] = deleted

    with patch("os.path.exists", return_value=False), patch("os.makedirs"):
        result = module.auto_resolve_duplicates(
            strategy="newest",
            duplicate_groups=[
                {
                    "group_hash": "abc123",
                    "title": "Dune",
                    "author": "Frank Herbert",
                    "books": [kept, deleted],
                }
            ],
        )

    assert ("migrate", 2, 1) in calls
    assert ("whole", 2) not in calls
    assert ("files", 2) not in calls
    assert delete_key_calls == []
    assert result["success"] is False
    assert result["resolved_count"] == 0
    assert result["deleted_count"] == 0
    assert any("user data migration commit failed" in error for error in result["errors"])


_modules_snapshot: dict[str, "ModuleType"] = {}


def setup_module(module):
    """Snapshot sys.modules so teardown can restore real modules that the
    test file's stubs would otherwise overwrite. Without this, downstream
    test files (e.g. test_helper.py) would either find stubbed packages
    in sys.modules or re-trigger SQLAlchemy mapper registration with
    conflicting table state."""
    _modules_snapshot.clear()
    _modules_snapshot.update(sys.modules)


def teardown_module(module):
    """Restore the pre-test sys.modules. Anything added is removed; anything
    replaced (a stub overwriting a real package) is put back to the real one."""
    for name in list(sys.modules):
        if name not in _modules_snapshot:
            sys.modules.pop(name, None)
    sys.modules.update(_modules_snapshot)
