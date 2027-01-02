# SPDX-License-Identifier: GPL-3.0-or-later
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine

from tests.unit.test_acquisition_api import api, post_job

BASE = '/api/v1/acquisition'
ADMIN = '/api/v1/admin/acquisition'
WISHES = BASE + '/wishes'


@pytest.fixture
def library(monkeypatch):
    from contextlib import contextmanager
    from cps.services import event_hooks
    engine = create_engine('sqlite://')
    conn = engine.connect()
    for table in ('books(id INTEGER, title TEXT)', 'authors(id INTEGER, name TEXT)', 'books_authors_link(book INTEGER, author INTEGER)'):
        conn.exec_driver_sql('CREATE TABLE ' + table)
    conn.exec_driver_sql("INSERT INTO authors VALUES(1,'Frank Herbert'),(2,'Else| Somebody')")

    @contextmanager
    def opened():
        yield SimpleNamespace(session=conn)
    monkeypatch.setattr(event_hooks, '_library', opened)

    def add(book, title, author=1):
        conn.exec_driver_sql('INSERT INTO books VALUES(?,?)', (book, title))
        conn.exec_driver_sql('INSERT INTO books_authors_link VALUES(?,?)', (book, author))
    return add


def test_ask_once_and_keep_other_readers_out(api):
    from cps import constants
    client, repo, actor, *_ = api
    first = client.post(WISHES, json={'title': ' Élan!', 'author': 'A. Smith'})
    assert first.status_code == 201
    again = client.post(WISHES, json={'title': 'elan', 'author': 'asmith'})
    assert again.status_code == 200 and again.json == first.json
    path = WISHES + '/' + first.json['id']
    actor.id = 3
    with repo.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE user SET role=role|? WHERE id=3', (constants.ROLE_ACQUISITION_AUTO_APPROVE,))
    assert client.get(WISHES).json['wishes'] == []
    assert client.post(path + '/withdraw').status_code == 404
    assert client.post(path + '/order', json={}).status_code == 404
    actor.id = 2
    assert client.post(path + '/withdraw').json['state'] == 'withdrawn'


def test_books_only(api, monkeypatch):
    client, repo, actor, module, source, *_ = api
    cfg = SimpleNamespace(_book_sources={'enabled_managed': True}, save=lambda: None)
    monkeypatch.setattr(module, 'config', cfg)
    actor.id = 1
    assert client.patch(ADMIN, json={'book_requests': True}).json['book_requests']
    assert not client.get(BASE).json['book_requests']
    actor.id = 2
    assert client.get(BASE).json['book_requests']
    assert post_job(api).status_code == 403
    monkeypatch.setattr(module.CatalogService, 'browse', lambda *a, **kw: {'publications': [{
        'offers': [{'format': 'EPUB'}], 'navigation': [{'relations': [rel]} for rel in ('releases', 'related')]}]})
    book = client.get(BASE + '/catalog', query_string={'connection': source.id}).json['publications'][0]
    assert book == {'offers': [], 'navigation': [{'relations': ['related']}]}


@pytest.mark.parametrize('already_requested', [False, True])
def test_order_for_reader_and_reopen_after_failure(api, already_requested):
    client, repo, actor, module, source, offer, _ = api
    if already_requested:
        assert post_job(api).json['state'] == 'awaiting_approval'
    wish = client.post(WISHES, json={'title': 'Known book'}).json
    actor.id = 1
    assert client.get(ADMIN + '/wishes').json['wishes'] == [dict(wish, user_id=2, requested_by='Reader')]
    path = WISHES + '/' + wish['id'] + '/order'
    payload = repo.offer_payload(2, offer, source.id).offer
    body = dict(connection_id=source.id, offer_id=repo.create_offer(1, source.id, payload), idempotency_key='ask')
    result = client.post(path, json=body)
    assert result.status_code == 202 and client.post(path, json=body).json == result.json
    job, = repo.list_jobs(2)
    assert job.state == 'queued' and job.add_to_my_library and not repo.list_jobs(1)
    assert repo.offer_payload(2, job.offer_id, source.id).offer == payload
    actor.id = 2
    assert not client.get(WISHES).json['wishes']
    with repo.engine.begin() as conn:
        assert conn.exec_driver_sql('SELECT approved_by FROM acquisition_job').scalar_one() == 1
        conn.exec_driver_sql("UPDATE acquisition_job SET state='failed'")
    assert client.get(WISHES).json['wishes'][0]['state'] == 'open'
    assert client.get(WISHES).json['wishes'][0]['job_id'] == job.id
    # Picking the file that failed tries it again instead of answering with the old failure.
    actor.id = 1
    assert client.post(path, json=dict(body, idempotency_key='once more')).json['state'] == 'queued'
    assert len(repo.list_jobs(2)) == 1


def test_book_that_came_in_by_hand(api, library, monkeypatch):
    from cps.services.acquisition import wishes
    client, repo, actor, module, *_ = api
    monkeypatch.setattr(module, '_visible', lambda ids: ids)
    monkeypatch.setattr(wishes, '_search', lambda *args: 0)
    library(1, 'Dune')
    client.post(WISHES, json=dict(title='Dune', author='Frank Herbert'))
    wishes.look_again()
    library(2, 'Dune', author=2)
    library(3, 'Children of Dune')
    wishes.look_again()
    assert client.get(WISHES).json['wishes'][0]['state'] == 'open'
    library(4, 'Dune: A Novel')
    wishes.look_again()
    wish, = client.get(WISHES).json['wishes']
    assert (wish['state'], wish['book_id']) == ('arrived', 4)


@pytest.mark.parametrize('fits,title,authors', [
    (True, 'Frank.Herbert.Dune.1965.Retail.EPUB-GRP', []), (True, 'Dune: A Novel', ['Herbert, Frank']),
    (False, 'Children of Dune', ['Frank Herbert']), (False, 'Frank Herbert - Dune Messiah (1969)', []),
    (False, 'Dune', ['Somebody Else'])])
def test_found_means_this_book(fits, title, authors):
    from cps.services.acquisition.wishes import _matches
    wish = SimpleNamespace(title='Dune', author='Frank Herbert')
    assert _matches(wish, dict(title=title, authors=authors, offers=[1])) is fits


def test_search_and_waiting(api, library, monkeypatch):
    from cps import constants, ub
    from cps.api import auth
    from cps.services.acquisition import wishes
    from cps.services import library_events
    client, repo, actor, module, source, _, database = api
    broken = repo.create_connection('offline', 'opds', {}, enabled=True)
    calls = []

    def browse(self, owner, identifier, selection=None, query=None):
        calls.append((owner, identifier, selection, query))
        if identifier == broken.id:
            raise TimeoutError()
        if not query:
            return {'searches': [{'selection': 'search'}]}
        return {'publications': [dict(title=t, authors=['A Smith'], offers=[{'format': 'EPUB'}])
                                 for t in ('The Other Book', 'The Lost Book')]}

    monkeypatch.setattr(module.CatalogService, 'browse', browse)
    wish = client.post(WISHES, json=dict(title='Lost Book', author='A Smith')).json
    admin = ub.User(id=1, name='Admin', locale='en', theme=1, role=constants.ROLE_ADMIN)
    monkeypatch.setattr(auth, 'current_user', admin)
    monkeypatch.setattr(auth, '_has_highlights', lambda user: False)
    waiting = lambda: client.get('/api/v1/auth/me').json['book_requests_waiting']
    assert waiting() == 1
    wishes.look_again()
    wishes.look_again()
    assert len(calls) == 3 and (2, source.id, 'search', 'Lost Book') in calls
    found = client.get(WISHES).json['wishes'][0]
    assert found['found'] == waiting() == 1
    with repo.engine.begin() as conn:
        assert len(library_events._waiting(conn, wish['created_at'], found['searched_at'], 1)) == 1
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=0')
    repo.set_connection_enabled(source.id, False)
    wishes.look_again()
    assert client.get(WISHES).json['wishes'][0]['found'] == 1
    with repo.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE acquisition_wish SET found=0')
    assert waiting() == 0


def test_upgrade_after_acquisition_already_enabled(tmp_path):
    from cps import ub
    engine = create_engine('sqlite:///' + str(tmp_path / 'app.db'))
    with engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE user(id INTEGER PRIMARY KEY, role INTEGER)')
        conn.exec_driver_sql('CREATE TABLE settings(config_acquisition_enabled INTEGER)')
        conn.exec_driver_sql('INSERT INTO settings VALUES(1)')
    ub.migrate_acquisition_schema(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql('DROP TABLE acquisition_wish')
        conn.exec_driver_sql('ALTER TABLE settings DROP COLUMN config_acquisition_book_requests')
    ub.migrate_acquisition_schema(engine)
    with engine.connect() as conn:
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM acquisition_wish').scalar() == 0
        assert conn.exec_driver_sql('SELECT config_acquisition_enabled,config_acquisition_book_requests FROM settings').one() == (1, 0)
    engine.dispose()


CAPS = (b'<caps><searching><book-search available="yes" supportedParams="q,author,title"/></searching>'
        b'<categories><category id="7000"><subcat id="7020"/></category></categories></caps>')


def _indexer_world(api, monkeypatch, responder):
    from urllib.parse import parse_qs, urlsplit
    from cps.services.acquisition import http, newznab, wishes
    client, repo, _, _, opds, *_ = api
    repo.set_connection_enabled(opds.id, False)
    sab = repo.create_connection('SAB', 'sabnzbd', {}, enabled=True)
    cfg = newznab.connection_config({'endpoint': 'https://idx.example/api', 'secret': 'KEY',
                                     'category': '7020', 'client_id': sab.id})
    repo.create_connection('Idx', 'newznab', cfg, enabled=True)
    clock, calls = [10_000_000.0], []
    wishes._FEED_UNTIL.clear()
    monkeypatch.setattr(wishes.time, 'time', lambda: clock[0])
    def transfer(url, policy, **kwargs):
        params = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        calls.append(params)
        return http.FetchedDocument(CAPS if params.get('t') == 'caps' else responder(params), url, 'text/xml')
    real = newznab.IndexerService
    monkeypatch.setattr(wishes, 'IndexerService', lambda r, **kw: real(r, transfer=transfer, **kw))
    return client, repo, clock, calls


def test_indexer_feed_wakes_only_matching_request_hourly(api, library, monkeypatch):
    from cps.services.acquisition import wishes
    rss = (b'<rss><channel><item><title>Frank.Herbert.Dune.1965.Retail.EPUB</title>'
           b'<enclosure url="https://idx.example/get?id=1" type="application/x-nzb"/></item>'
           b'<item><title>Dan Simmons - Hyperion EPUB</title>'
           b'<enclosure url="https://idx.example/get?id=2" type="application/x-nzb"/></item></channel></rss>')
    client, repo, clock, calls = _indexer_world(api, monkeypatch, lambda p: rss)
    dune = client.post(WISHES, json=dict(title='Dune', author='Frank Herbert')).json['id']
    other = client.post(WISHES, json=dict(title='Foundation', author='Isaac Asimov')).json['id']
    recent = client.post(WISHES, json=dict(title='Hyperion', author='Dan Simmons')).json['id']
    with repo.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=? WHERE id IN (?,?)', (clock[0] - 7200, dune, other))
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=? WHERE id=?', (clock[0] - 1800, recent))
    wishes.look_again()
    feeds = lambda: [c for c in calls if c.get('t') == 'book' and 'q' not in c]
    assert len(feeds()) == 1 and feeds()[0]['cat'] == '7020' and feeds()[0]['limit'] == '100'
    assert [c['q'] for c in calls if 'q' in c] == ['Dune Frank Herbert']
    by_id = {w['id']: w for w in client.get(WISHES).json['wishes']}
    assert (by_id[dune]['found'], by_id[other]['found'], by_id[recent]['found']) == (1, 0, 0)
    assert by_id[other]['searched_at'] == clock[0] - 7200 and by_id[recent]['searched_at'] == clock[0] - 1800
    clock[0] += 1800; wishes.look_again(); assert len(feeds()) == 1
    clock[0] += 1800; wishes.look_again(); assert len(feeds()) == 2


@pytest.mark.parametrize('body', [b'<error code="200" description="Missing q"/>', b'<rss><channel/></rss>'])
def test_refusing_indexer_left_alone_for_a_day(api, library, monkeypatch, body):
    from cps.services.acquisition import wishes
    client, repo, clock, calls = _indexer_world(api, monkeypatch, lambda p: body)
    client.post(WISHES, json=dict(title='Dune', author='Frank Herbert'))
    with repo.engine.begin() as conn:
        offers = conn.exec_driver_sql('SELECT COUNT(*) FROM acquisition_offer').scalar()
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=?', (clock[0] - 7200,))
    wishes.look_again()
    feeds = lambda: [c for c in calls if c.get('t') == 'book' and 'q' not in c]
    assert len(feeds()) == 1
    with repo.engine.begin() as conn:
        assert conn.exec_driver_sql('SELECT COUNT(*) FROM acquisition_offer').scalar() == offers
        clock[0] += 23 * 3600
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=?', (clock[0] - 7200,))
    wishes.look_again(); assert len(feeds()) == 1
    clock[0] += 3600; wishes.look_again(); assert len(feeds()) == 2


def test_indexer_feed_skips_when_nothing_waiting(api, library, monkeypatch):
    from cps.services.acquisition import wishes
    client, repo, clock, calls = _indexer_world(api, monkeypatch, lambda p: b'<rss><channel/></rss>')
    wishes.look_again()
    client.post(WISHES, json=dict(title='Dune', author='Frank Herbert'))
    with repo.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE acquisition_wish SET searched_at=?, found=1', (clock[0] - 7200,))
    wishes.look_again()
    with repo.engine.begin() as conn:
        conn.exec_driver_sql('UPDATE acquisition_wish SET found=0')
        conn.exec_driver_sql('UPDATE user SET role=0 WHERE id=2')
    wishes.look_again()
    assert calls == []
