# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""Regression tests for hybrid duplicate SQL prefilter with co-authors (#3238).

When one copy of a book lists a second author (e.g. ``Shelley, Mary & Editor, Ed``)
and the other lists only the primary author (``Shelley, Mary``),
``find_duplicate_candidate_ids_sql`` took ``substr(..., 1, instr(..., '&') - 1)``
without trimming the trailing space before ``&``. SQLite grouped the two rows into
separate single-book groups and dropped both, causing hybrid scans and
``get_unresolved_duplicate_count`` to miss the duplicate pair.
"""

import importlib.util
import pathlib
import sys
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import Column, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.sql.expression import true

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _isolate_sys_modules():
    """Restore sys.modules after loading cps.duplicates with lightweight stubs."""
    saved = sys.modules.copy()
    yield
    for name in list(sys.modules):
        if name not in saved:
            del sys.modules[name]
    for name, module in saved.items():
        if sys.modules.get(name) is not module:
            sys.modules[name] = module


def _install_stub(name, attrs=None):
    module = ModuleType(name)
    for key, value in (attrs or {}).items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def _load_duplicates_with_sqlite():
    base = declarative_base()

    class Books(base):
        __tablename__ = "books"
        id = Column(Integer, primary_key=True)
        title = Column(String)
        author_sort = Column(String)

    engine = create_engine("sqlite:///:memory:")
    base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()

    class _Logger:
        def debug(self, *args, **kwargs):
            return None

        def info(self, *args, **kwargs):
            return None

        def warning(self, *args, **kwargs):
            return None

        def error(self, *args, **kwargs):
            return None

    class _Blueprint:
        def __init__(self, *args, **kwargs):
            return None

        def route(self, *args, **kwargs):
            return lambda fn: fn

    _install_stub("cps")
    _install_stub("cps.db", {"Books": Books})
    _install_stub("cps.calibre_db", {"session": session})
    _install_stub("cps.logger", {"create": lambda: _Logger()})
    _install_stub("cps.ub", {"session": None, "DismissedDuplicateGroup": object()})
    _install_stub("cps.csrf", {"exempt": lambda fn: fn})
    _install_stub("cps.config")
    _install_stub("cps.constants")
    _install_stub("cps.helper")
    _install_stub("cps.user_book_data")
    _install_stub("cps.services")
    _install_stub(
        "cps.services.worker",
        {
            "WorkerThread": object,
            "STAT_FINISH_SUCCESS": 0,
            "STAT_FAIL": 1,
            "STAT_ENDED": 2,
            "STAT_CANCELLED": 3,
        },
    )
    _install_stub("cps.admin", {"admin_required": lambda fn: fn})
    _install_stub("cps.usermanagement", {"login_required_if_no_ano": lambda fn: fn})
    _install_stub("cps.render_template", {"render_title_template": lambda *a, **k: ""})
    _install_stub("cps.schedule", {"get_next_duplicate_scan_run": lambda settings: None})
    _install_stub("cps.duplicate_notice", {"duplicate_setup_notice_file": lambda u: ""})
    _install_stub(
        "cps.cw_login",
        {
            "current_user": SimpleNamespace(
                is_authenticated=False,
                id=1,
                role_admin=lambda: False,
                role_edit=lambda: False,
            )
        },
    )
    _install_stub(
        "flask",
        {
            "Blueprint": _Blueprint,
            "jsonify": lambda *a, **k: None,
            "request": object(),
            "abort": lambda *a, **k: None,
        },
    )
    _install_stub("flask_babel", {"gettext": lambda text: text})
    cwa_db = _install_stub("cwa_db", {"CWA_DB": lambda: SimpleNamespace(cwa_settings={})})
    _install_stub("cps.cwa_db_loader", {"load_cwa_db": lambda: cwa_db})

    duplicates_path = pathlib.Path(__file__).resolve().parents[2] / "cps" / "duplicates.py"
    spec = importlib.util.spec_from_file_location("cps.duplicates", duplicates_path)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "cps"
    sys.modules["cps.duplicates"] = module
    spec.loader.exec_module(module)
    module.get_common_filters = lambda user_id=None, allow_show_global=False, **kw: true()
    return module, Books, session, engine


@pytest.fixture()
def sqlite_dup():
    module, books_cls, session, engine = _load_duplicates_with_sqlite()
    try:
        yield module, books_cls, session
    finally:
        session.close()
        engine.dispose()


def test_sql_prefilter_matches_single_and_coauthored_primary_author(sqlite_dup):
    dup, Books, session = sqlite_dup
    session.add_all([
        Books(id=1, title="Frankenstein", author_sort="Shelley, Mary"),
        Books(id=2, title="Frankenstein", author_sort="Shelley, Mary & Editor, Ed"),
        Books(id=3, title="Frankenstein", author_sort="Shelley, Percy & Editor, Ed"),
    ])
    session.commit()

    assert dup.find_duplicate_candidate_ids_sql(use_title=True, use_author=True) == {1, 2}
    assert dup.find_duplicate_candidate_ids_sql(use_title=False, use_author=True) == {1, 2}


def test_sql_prefilter_trims_extra_spaces_and_strips_author_prefix_in_title(sqlite_dup):
    dup, Books, session = sqlite_dup
    session.add_all([
        Books(id=1, title="Dune", author_sort="Herbert, Frank"),
        Books(id=2, title="Herbert, Frank, Dune", author_sort="Herbert, Frank   & Son, Brian"),
        Books(id=3, title="Dune Messiah", author_sort="Herbert, Frank & Son, Brian"),
    ])
    session.commit()

    assert dup.find_duplicate_candidate_ids_sql(use_title=True, use_author=True) == {1, 2}
    assert dup.find_duplicate_candidate_ids_sql(use_title=False, use_author=True) == {1, 2, 3}


def test_sql_prefilter_does_not_group_distinct_primary_authors(sqlite_dup):
    dup, Books, session = sqlite_dup
    session.add_all([
        Books(id=1, title="Shared Title", author_sort="Shelley, Mary & Editor, Ed"),
        Books(id=2, title="Shared Title", author_sort="Shelley, Percy & Editor, Ed"),
        Books(id=3, title="Shared Title", author_sort="Shelley, Mary&Other, Author"),
    ])
    session.commit()

    assert dup.find_duplicate_candidate_ids_sql(use_title=True, use_author=True) == {1, 3}
