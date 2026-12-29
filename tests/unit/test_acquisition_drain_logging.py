# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.unit.test_acquisition_api import api


@pytest.fixture
def drain(api, monkeypatch):
    from cps import logger
    runtime = importlib.import_module('cps.services.acquisition.runtime')
    availability = importlib.import_module('cps.services.acquisition.availability')
    monkeypatch.setattr(availability, 'worker_available', lambda: {'available': True, 'reasons': []})
    warnings = []
    monkeypatch.setattr(logger, 'create', lambda: SimpleNamespace(
        warning=lambda message, *args: warnings.append(message % args)))
    return runtime.drain_acquisition_jobs, warnings


def test_enabled_with_no_sources_is_quiet(api, drain):
    _, repo, *_, database = api
    run, warnings = drain
    with repo.engine.begin() as con:
        con.execute(text('DELETE FROM acquisition_offer'))
        con.execute(text('DELETE FROM acquisition_connection'))
    key = database.parent / 'acquisition.key'
    key.unlink()
    run()
    assert warnings == []
    assert not key.exists()


def test_failure_names_the_exception_but_not_its_message(api, drain):
    *_, database = api
    run, warnings = drain
    (database.parent / 'acquisition.key').write_text('PRIVATE')
    run()
    assert len(warnings) == 1
    assert 'SecretError' in warnings[0] and 'load_or_create_key' in warnings[0]
    assert 'PRIVATE' not in warnings[0] and 'Invalid encoded' not in warnings[0]
