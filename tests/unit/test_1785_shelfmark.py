# SPDX-License-Identifier: GPL-3.0-or-later
"""Shelfmark as a source (#1785): never ordered twice, whatever gets lost on the way."""
import importlib
import importlib.util
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import MetaData, create_engine

path = Path(__file__).resolve().parents[2] / 'cps/services/acquisition'
spec = importlib.util.spec_from_file_location('_shelfmark_tests', path / '__init__.py', submodule_search_locations=[str(path)])
package = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = package
spec.loader.exec_module(package)
s, k, m, w, h = (importlib.import_module(f'{spec.name}.{name}') for name in ('storage', 'secrets', 'shelfmark', 'worker', 'http'))

RELEASE = {'source': 'prowlarr', 'source_id': 'guid/1?x', 'title': 'A Book', 'format': 'epub', 'size': '1 MB',
    'language': 'en', 'content_type': 'book', 'extra': {'author': 'An Author', 'preview': '/api/covers/1'}}


class Shelfmark:
    """The parts of its API that CWNG uses, with a queue keyed like the real one."""
    def __init__(self):
        self.queue, self.orders, self.file, self.lose_answer = {}, 0, None, False
        self.sources, self.asked = {'prowlarr': lambda: [dict(RELEASE, source_id='3', content_type='audiobook'), RELEASE,
            dict(RELEASE, source_id='2', format='azw3')]}, []

    def __call__(self, url, policy, *, destination=None, body=None, **_):
        assert policy.authorization == 'Bearer KEY'
        call = url.split('/api/')[1].split('?')[0]
        answer = lambda value, status=200: SimpleNamespace(status=status, body=json.dumps(value).encode())
        if call == 'status':
            tasks = {}
            for key, state in self.queue.items():
                tasks.setdefault(state, {})[key] = {'source': 'prowlarr'}
            return answer(tasks)
        if call == 'release-sources':
            return answer([{'name': name, 'display_name': name.title(), 'enabled': True} for name in self.sources]
                + [{'name': 'off', 'display_name': 'Off', 'enabled': False},
                   {'name': 'audio', 'display_name': 'Audio', 'enabled': True, 'supported_content_types': ['audiobook']}])
        if call == 'releases':
            name = parse_qs(urlsplit(url).query)['source'][0]
            self.asked.append(name)
            found = self.sources[name]()
            return answer({'releases': found}) if found is not None else answer({'error': 'Not for you'}, 403)
        if call == 'releases/download':
            key = json.loads(body)['source_id']
            if self.queue.get(key) not in (None, 'error', 'cancelled'):
                return answer({'error': 'Release is already in the download queue'}, 500)
            self.orders += 1
            self.queue[key] = 'queued'
            if self.lose_answer:
                self.lose_answer = False
                raise h.TransportError('transfer_timeout')
            return answer({'status': 'queued'})
        if self.file is None:
            raise h.TransportError('source_http_error')
        destination.write_bytes(self.file)


@pytest.fixture
def shop(tmp_path, monkeypatch):
    m._searches.clear()
    engine = create_engine('sqlite:///' + str(tmp_path / 'app.db'))
    metadata = MetaData(); tables = s.define_tables(metadata); metadata.create_all(engine)
    now = [1000.0]
    repo = s.Repository(engine, tables, k.SecretBox(b'x' * 32), clock=lambda: now[0])
    config = m.connection_config({'endpoint': 'https://shelfmark.example', 'secret': 'KEY'})
    connection = repo.create_connection('Shelfmark', 'shelfmark', config, enabled=True)
    monkeypatch.setattr(w, 'validate_book', lambda *a, **kw: None)
    (tmp_path / 'ingest').mkdir()
    server = Shelfmark()
    worker = w.AcquisitionWorker(repo, tmp_path / 'staging', tmp_path / 'ingest', allowed=lambda owner: True, transfer=server)

    def request(owner=1):
        found = m.ShelfmarkService(repo, transfer=server).browse(owner, connection.id, query='a book')['publications']
        return repo.create_job(owner, found[0]['offers'][0]['offer_id'], f'key-{owner}', requires_approval=False), found

    def step():
        now[0] += 31
        return worker.run_once()
    yield SimpleNamespace(repo=repo, connection=connection, server=server, request=request, step=step)
    engine.dispose()


def test_a_slow_source_does_not_hold_back_the_others(shop):
    ready = threading.Event()
    def slow():
        ready.wait(20)
        return [dict(RELEASE, source='slow', source_id='s')]
    def broken():
        raise h.TransportError('source_busy')
    shop.server.sources |= {'slow': slow, 'broken': broken, 'private': lambda: None}
    service = m.ShelfmarkService(shop.repo, transfer=shop.server)
    look = lambda seen=(): service.browse(1, shop.connection.id, query='A  Book', seen=seen)
    try:
        first = look()
        assert first['searched'] == ['prowlarr'] and len(first['publications']) == 2
        assert 'Slow' in first['searching']
    finally:
        ready.set()
    rest = look(first['searched'])
    assert rest['searched'] == ['slow'] and len(rest['publications']) == 1
    # Whoever may not see a source isn't told that it failed.
    for thread in threading.enumerate():
        if thread.name == 'shelfmark-search':
            thread.join(5)
    end = look(['prowlarr', 'slow'])
    assert (end['publications'], end['searching'], end['unanswered']) == ([], [], ['Broken'])
    # Searching again asks only the one that did not answer.
    shop.server.asked.clear()
    shop.server.sources['broken'] = lambda: []
    look()
    assert shop.server.asked == ['broken']


def test_a_result_becomes_a_book_in_ingest(shop):
    job, found = shop.request()
    assert found[0]['authors'] == ['An Author'] and found[1]['unavailable_reason'] == 'unsupported_release'
    assert shop.step().state == 'downloading'
    shop.server.queue['guid/1?x'], shop.server.file = 'complete', b'PK book'
    assert shop.step().state == 'importing'
    assert shop.server.orders == 1


def test_a_lost_answer_and_a_second_person_do_not_order_twice(shop):
    shop.request()
    shop.server.lose_answer = True
    assert shop.step().state == 'downloading'
    assert shop.step().state == 'downloading'
    shop.request(owner=2)
    assert shop.repo.requested_by_others(2, shop.connection.id)[1] == {'a book'}
    for _ in range(4):
        shop.step()
    assert shop.server.orders == 1


def test_a_finished_download_shelfmark_no_longer_lists_is_still_fetched(shop):
    shop.request(); shop.step()
    shop.server.queue.clear(); shop.server.file = b'PK book'
    assert shop.step().state == 'importing'


@pytest.mark.parametrize('state,code', [('error', 'client_job_failed'), ('complete', 'shelfmark_file_moved'), (None, 'client_job_missing')])
def test_a_failure_says_why_and_a_retry_orders_again(shop, state, code):
    job, _ = shop.request(); shop.step()
    shop.server.queue = {'guid/1?x': state} if state else {}
    failed = shop.step()
    assert (failed.state, failed.error_code) == ('failed', code)
    assert shop.server.orders == 1
    if state != 'complete':
        shop.repo.retry(1, job.id)
        assert shop.step().state == 'downloading' and shop.server.orders == 2
