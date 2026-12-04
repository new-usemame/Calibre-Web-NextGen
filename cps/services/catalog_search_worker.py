"""Select and load catalog search pages on private read-only SQLite connections."""
import hashlib
import os
import sqlite3
import struct
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from ..catalog_files import CatalogFile, CatalogOpenChanged, guard_catalog_open
from ..db import _register_sqlite_udfs
from ..sqlite_utils import network_share_mode_enabled


class SearchBusy(Exception):
    pass


@dataclass(frozen=True)
class SearchPage:
    total: int
    ids: list[int]
    hydrated: tuple | None
    visibility_current: Callable[[], bool]
    check_source: Callable[[], None]

    @contextmanager
    def validate_source(self):
        self.check_source()
        try:
            yield
        finally:
            self.check_source()


# Give an already-admitted search a short chance to finish during bursts.
_ADMISSION_WAIT_SECONDS = 0.25
_pool = None
_admission = None
_running = None


@dataclass(frozen=True)
class _CatalogSource:
    attachments: dict[str, CatalogFile]

    def check(self):
        try:
            for file in self.attachments.values():
                file.check()
        except CatalogOpenChanged as exc:
            raise SearchBusy from exc


@contextmanager
def _reader(source, *, snapshot=True):
    # The production engine uses StaticPool. Borrowing it here would still
    # block unrelated reads on its serialized SQLite connection.
    engine = create_engine("sqlite:///file::memory:?uri=true", poolclass=NullPool)
    try:
        with engine.connect() as conn:
            _register_sqlite_udfs(conn.connection, None)
            if not snapshot:
                conn.exec_driver_sql("PRAGMA busy_timeout = 0")
            with guard_catalog_open(tuple(source.attachments.values()), watch=True):
                for schema, file in source.attachments.items():
                    conn.exec_driver_sql("ATTACH DATABASE ? AS " + schema,
                                         (Path(file.resolved).as_uri() + "?mode=ro",))
            conn.exec_driver_sql("PRAGMA query_only = ON")
            if snapshot:
                conn.exec_driver_sql("BEGIN")
            yield conn
    except CatalogOpenChanged as exc:
        raise SearchBusy from exc
    except OperationalError as exc:
        # A file can be unavailable just for ATTACH, even if its pathname
        # is back by the time the final identity check runs.
        code = getattr(exc.orig, "sqlite_errorcode", 0)
        if code & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_CANTOPEN):
            raise SearchBusy from exc
        raise
    finally:
        engine.dispose()


def _visibility_digest(conn, visibility):
    # Fixed-width integers in ID order keep the digest independent of an
    # index's traversal order. Stream large selections in bounded batches.
    signatures = []
    for statement in visibility:
        digest = hashlib.sha256()
        ordered = statement.order_by(statement.selected_columns.id)
        for ids in conn.execute(ordered).scalars().partitions(2048):
            digest.update(struct.pack(f"<{len(ids)}q", *ids))
        signatures.append(digest.digest())
    return signatures


def _read(source, count, page, combined, visibility, hydrate):
    with _reader(source) as conn:
        snapshot = _visibility_digest(conn, visibility or ())
        rows = conn.execute(combined).all() if combined is not None else None
        if rows:
            total, ids = rows[0][1], [row[0] for row in rows]
        else:
            # An empty page beyond the end still owes the exact total.
            total = conn.execute(count).scalar_one()
            ids = conn.execute(page).scalars().all() if rows is None else []
        return total, ids, snapshot, hydrate(conn, ids) if hydrate is not None else None


def _read_visibility(source, visibility):
    with _reader(source) as conn:
        return _visibility_digest(conn, visibility)


def _read_selection(source, count, page, limit):
    with _reader(source) as conn:
        ids = conn.execute(page).scalars().all()
        # Select all starts at offset zero with distinct IDs. Only the limit
        # probe can hide a change in the total beyond the selected IDs.
        total = len(ids) if len(ids) < limit else conn.execute(count).scalar_one()
        return total, ids


def _data_version(connection, schema):
    # Read on a dedicated observer outside any transaction. On the writing
    # connection data_version misses its own commits, and total_changes moves
    # at statement execution, potentially well before COMMIT.
    return connection.exec_driver_sql(f"PRAGMA {schema}.data_version").scalar_one()


def select_page(session, count, page, environ, *, combined=None, calibre_db=None,
                visibility=None, selection_limit=None, hydrate=None, resources=None):
    try:
        from gevent.lock import BoundedSemaphore
        from gevent.pywsgi import Input
        from gevent.threadpool import ThreadPool
    except ImportError:
        return None

    if not isinstance(environ.get("wsgi.input"), Input) or network_share_mode_enabled():
        return None
    bind = session.bind
    catalog_engine = calibre_db.engine if calibre_db is not None else None
    catalog_factory = calibre_db.session_factory if calibre_db is not None else None
    connection = session.connection()
    engine = connection.engine
    pool = engine.pool
    paths = {name: path for _, name, path in connection.exec_driver_sql("PRAGMA database_list")}
    if not paths.get("calibre") or not paths.get("app_settings"):
        return None

    if catalog_engine is not None and catalog_engine is not engine:
        raise SearchBusy
    attachments = connection.info.get("catalog_attachments")
    if not attachments:
        # Connections opened without the experiment have no attachment proof.
        return None
    if any(not file.identity or not file.identity[1] for file in attachments.values()):
        # Filesystems without a usable inode can only serve this search inline.
        return None
    if any(paths.get(schema) != file.resolved for schema, file in attachments.items()):
        raise SearchBusy
    source = _CatalogSource(attachments)
    driver = connection.connection.driver_connection

    def check_source():
        # An explicit SQLite transaction can pin data_version to an old snapshot.
        if (session.bind is not bind or engine.pool is not pool
                or session.connection().connection.driver_connection is not driver
                or driver.in_transaction
                or (calibre_db is not None and (
                    calibre_db.session is not session or calibre_db.engine is not catalog_engine
                    or calibre_db.session_factory is not catalog_factory))):
            raise SearchBusy
        source.check()

    check_source()
    global _pool, _admission, _running
    if _pool is None:
        workers = int(os.environ.get("CWNG_EXPERIMENTAL_SEARCH_THREADS", "1"))
        admitted = int(os.environ.get("CWNG_EXPERIMENTAL_SEARCH_ADMISSION", "8"))
        if not 1 <= workers <= admitted <= 32:
            raise ValueError("Expected 1 <= search threads <= search admission <= 32")
        _pool = ThreadPool(workers)
        _admission = BoundedSemaphore(admitted)
        _running = BoundedSemaphore(workers)
    if not _admission.acquire(timeout=_ADMISSION_WAIT_SECONDS):
        raise SearchBusy
    try:
        # Reserve a native slot across selection and its short verification.
        # Time spent queued should never invalidate a later SQLite snapshot.
        with _running:
            check_source()

            conn = resources.enter_context(_reader(source, snapshot=False))

            def selection_version():
                return (_data_version(conn, "calibre"), _data_version(conn, "app_settings"))

            def metadata_version():
                return _data_version(conn, "calibre")

            select_all = selection_limit is not None
            observed = selection_version() if select_all else metadata_version() if visibility else None
            try:
                total, ids, snapshot, hydrated = _pool.apply(
                    _read, (source, count, page, combined, visibility, hydrate)
                )
                if select_all:
                    # Both databases participate in the selection. A write can
                    # change the result of a JOIN without changing its SQL or
                    # binds. Verify the complete ordered selection in that case.
                    latest = selection_version()
                    if latest != observed and _pool.apply(
                        _read_selection, (source, count, page, selection_limit)
                    ) != (total, ids):
                        return SearchPage(total, ids, hydrated, lambda: False, check_source)
                    return SearchPage(total, ids, hydrated, lambda: selection_version() == latest, check_source)

                if not visibility:
                    # The snapshot stands on its own. Fence only the live
                    # page-membership check and response construction.
                    observed = metadata_version()

                # Compare access in a fresh transaction only when a writer
                # committed. Two short checks tolerate another write during
                # verification without letting churn monopolize this slot.
                for _ in range(2):
                    latest = metadata_version()
                    if observed == latest:
                        break
                    observed = latest
                    if _pool.apply(_read_visibility, (source, visibility)) != snapshot:
                        return SearchPage(total, ids, hydrated, lambda: False, check_source)

                # The handler refreshes the viewer and their materialized
                # predicates after this point. Cover that read and serialization.
                app_version = _data_version(conn, "app_settings")

                def visibility_current():
                    return (observed == metadata_version()
                            and app_version == _data_version(conn, "app_settings"))

                return SearchPage(total, ids, hydrated, visibility_current, check_source)
            finally:
                # Also check when an ATTACH or query fails during a replacement.
                check_source()
    finally:
        _admission.release()
