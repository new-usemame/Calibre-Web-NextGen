# SPDX-License-Identifier: GPL-3.0-or-later
from types import SimpleNamespace

import pytest

from .test_acquisition_api import api
from cps.services.acquisition.file_config import apply_book_sources
from cps.services.acquisition.runtime import open_repository

ADMIN = '/api/v1/admin/acquisition'
SOURCE = 'id: shelf, type: shelfmark, name: Shelf, endpoint: http://shelf:8084'


@pytest.fixture
def start(api, monkeypatch, tmp_path):
    client, repo, actor, module, manual, _, database = api
    actor.id = 1
    config = SimpleNamespace(config_acquisition_enabled=True)
    monkeypatch.setattr(module, 'config', config)
    path = tmp_path / 'sources.yaml'
    monkeypatch.setenv('BOOK_SOURCES_FILE', str(path))

    def load(entries):
        path.write_text('enabled: true\nsources: [' + entries + ']')
        apply_book_sources(database, config)
        return [row for row in repo.list_connections(include_disabled=True) if row.id != manual.id]
    return load


def test_restart_preserves_revision_and_recovers_key(api, start, tmp_path):
    token = tmp_path / 'key'
    token.write_text('private-value\n')
    entry = '{' + SOURCE + ', private_network: true, secret_file: ' + str(token) + '}'
    row, = start(entry)
    assert row.enabled and row.file_managed
    assert start(entry) == [row]
    (tmp_path / 'acquisition.key').unlink()
    assert start(entry) == [row]
    with open_repository(api[-1]) as repo:
        config = repo.connection_config(row.id).config
        assert config['secret'] == 'private-value'
        assert config['private_networks'] and config['private_origins'] == [config['endpoint']]


def test_bad_source_keeps_old_settings_and_reports_only_field(api, start, caplog):
    row, = start('{' + SOURCE + '}')
    rows = start('{' + SOURCE + ', enabled: false, typo: PRIVATE, secret: PRIVATE},'
                 '{id: other, name: Books, type: opds, endpoint: https://example.org}')
    assert row in rows and len(rows) == 2
    response = api[0].get(ADMIN)
    warning, = response.get_json()['file_warnings']
    assert 'sources[1].typo' in warning and warning in caplog.text
    assert 'PRIVATE' not in caplog.text + response.get_data(as_text=True)


def test_admin_locks_end_when_source_removed(api, start):
    client = api[0]
    row, = start('{' + SOURCE + '}')
    url = ADMIN + '/connections/' + row.id
    for response in (client.patch(ADMIN, json={'enabled': False}), client.patch(url, json={'enabled': False}),
                     client.patch(url, json={'label': 'New'}), client.delete(url)):
        assert response.status_code == 409
        assert response.get_json()['error']['message'] == 'Set in the config file'
    released, = start('')
    assert not released.enabled and not released.file_managed
    assert client.delete(url).status_code == 200
    assert len(api[1].list_connections()) == 1
