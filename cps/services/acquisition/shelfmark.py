# SPDX-License-Identifier: GPL-3.0-or-later
"""Shelfmark (#1785): one connection that finds books and downloads them.

A file search asks each of its sources separately and goes on in the background: one
behind a browser check can take minutes, and must not hold back the others.

Shelfmark files a download under its release's own id, lists it in /api/status
by that id, and refuses a second order while the first is there. So a look at
the status decides whether to order, also after a lost answer, and the
finished file is fetched over HTTP by the same id.
"""
from dataclasses import replace
import hashlib
import json
import re
import threading
import time
from urllib.parse import urlencode, urljoin, urlsplit

from .catalog import connection_config as transport_config, policy
from .contracts import DIRECT_FORMATS
from .http import TransportError, normalized_url, run_transfer
from .sabnzbd import ClientError
from .storage import NotFound

MEDIA_TYPE = 'application/x-shelfmark-release'
MAX_RESULTS = 60  # from each source
# Shelfmark's own limit for one search is 300 seconds unless its admin changed it.
SOURCE_LIMITS = {'read_timeout': 300.0, 'deadline': 300.0}
WAIT_SECONDS = 10  # one request of the page, well below what a reverse proxy allows
KEEP_SECONDS = 300  # a finished search, so that coming back to it is immediate
MAX_SEARCHES = 12  # at a time, for everybody together
ALL_SOURCES = '*'
MAX_RELEASE_BYTES = 32 * 1024
FORMATS = {label for label, _extension in DIRECT_FORMATS.values()}
STATES = ('queued', 'resolving', 'locating', 'downloading', 'complete', 'error', 'cancelled')
# Shelfmark restarting or a dropped connection, not an answer.
UNREACHABLE = ('source_unreachable', 'transfer_timeout', 'source_busy')


def connection_config(value):
    if not isinstance(value, dict):
        raise ClientError('invalid_connection')
    secret = value.get('secret') or ''
    if not isinstance(secret, str) or len(secret) > 512:
        raise ClientError('invalid_authentication')
    # A Shelfmark without a sign-in needs no key.
    config = transport_config(dict(value, auth_kind='bearer' if secret.strip() else 'none', username='', secret=secret.strip()))
    if urlsplit(config['endpoint']).query:
        raise ClientError('invalid_connection')
    # The key belongs to this server alone.
    config['credential_origins'] = [config['endpoint']] if secret.strip() else []
    return config


def _text(value, limit=512):
    return ' '.join(value.split())[:limit] if isinstance(value, str) else ''


class ShelfmarkClient:
    def __init__(self, config, *, transfer=run_transfer):
        self.config, self.transfer = config, transfer

    def url(self, path, **params):
        base = self.config['endpoint'].rstrip('/')
        if base.endswith('/api'):
            base = base[:-4]
        return f'{base}/api/{path}' + ('?' + urlencode(params) if params else '')

    def call(self, path, *, limits=None, body=None, accepted=(200,), checkpoint=lambda: None, **params):
        options = {}
        if body is not None:
            options = {'body': json.dumps(body).encode(), 'headers': {'Content-Type': 'application/json'}}
        document = self.transfer(self.url(path, **params),
            replace(policy(self.config), max_redirects=0, **(limits or {})),
            max_bytes=8 * 1024 * 1024, checkpoint=checkpoint, accepted_statuses=accepted, **options)
        try:
            return document.status, json.loads(document.body)
        except (ValueError, UnicodeError):
            raise ClientError('invalid_client_response') from None

    def statuses(self, *, checkpoint=lambda: None):
        _, value = self.call('status', checkpoint=checkpoint)
        if not isinstance(value, dict) or any(not isinstance(tasks, dict) for tasks in value.values()):
            raise ClientError('invalid_client_response')
        return value

    def probe(self):
        self.statuses()
        _, sources = self.call('release-sources')
        if not isinstance(sources, list):
            raise ClientError('invalid_client_response')
        return {'title': 'Shelfmark', 'protocol': 'shelfmark', 'browse': True,
            'search_advertised': True, 'direct_download_advertised': False}

    def sources(self):
        """{name: label} of the sources that are switched on and have ebooks."""
        _, rows = self.call('release-sources')
        if not isinstance(rows, list):
            raise ClientError('invalid_client_response')
        found = {row['name']: _text(row.get('display_name'), 80) or row['name'] for row in rows
            if isinstance(row, dict) and row.get('enabled') and isinstance(row.get('name'), str)
            and re.fullmatch(r'[\w-]{1,64}', row['name'])
            and 'ebook' in (row.get('supported_content_types') or ['ebook'])}
        return found or {ALL_SOURCES: ''}

    def books(self, term):
        """Book lookup is optional. Older servers and restricted keys can still search files."""
        try:
            status, value = self.call('metadata/search', limits={'deadline': 15}, query=term, limit=20, content_type='ebook')
        except TransportError:
            return []
        rows = value.get('books') if status == 200 and isinstance(value, dict) else None
        return rows[:20] if isinstance(rows, list) else []

    def search(self, query, source=ALL_SOURCES):
        """What one source has, or None when this key's account may not see it."""
        only = {} if source == ALL_SOURCES else {'source': source}
        params = query if isinstance(query, dict) else dict(provider='manual', book_id='cwng', title=query, manual_query=query)
        status, value = self.call('releases', limits=SOURCE_LIMITS, accepted=(200, 403), content_type='ebook', **params, **only)
        if status == 403:
            return None
        releases = value.get('releases') if isinstance(value, dict) else None
        if not isinstance(releases, list):
            raise ClientError('invalid_client_response')
        return [row for row in releases if isinstance(row, dict)
            and all(isinstance(row.get(key), str) and row[key] for key in ('source', 'source_id'))
            # Only ebooks were asked for, and each source has its own word for them: 'book' from Prowlarr.
            and 'audio' not in str(row.get('content_type') or '').lower()
            and len(json.dumps(row)) <= MAX_RELEASE_BYTES][:MAX_RESULTS]

    def state(self, release, *, checkpoint=lambda: None):
        """This release's state in the queue, or None when it isn't there."""
        for state, tasks in self.statuses(checkpoint=checkpoint).items():
            task = tasks.get(release['source_id'])
            if isinstance(task, dict) and state in STATES:
                if task.get('source') not in (None, release['source']):
                    raise ClientError('client_job_mismatch')
                return state
        return None

    def order(self, release, *, checkpoint=lambda: None):
        status, answer = self.call('releases/download', body=release,
            accepted=(200, 400, 403, 404, 409, 500), checkpoint=checkpoint)
        if status == 200:
            return
        message = answer.get('error') if isinstance(answer, dict) else None
        if isinstance(message, str) and 'already in the download queue' in message:
            return
        raise ClientError('client_error')

    def fetch(self, release, destination, *, max_bytes, checkpoint=lambda: None):
        """False when Shelfmark has no file for this release any more."""
        try:
            self.transfer(self.url('localdownload', id=release['source_id']), policy(self.config, download=True),
                destination=destination, max_bytes=max_bytes, checkpoint=checkpoint)
        except TransportError as error:
            if error.code != 'source_http_error':
                raise
            destination.unlink(missing_ok=True)
            return False
        return True


def release_identity(release):
    return hashlib.sha256(json.dumps([release['source'], release['source_id']]).encode()).hexdigest()


class Search:
    """One search in all of a Shelfmark's sources, collected as they answer."""
    def __init__(self, client, query):
        self.client, self.query = client, query
        self.labels, self.found, self.failed, self.running = {}, {}, set(), set()
        self.news, self.ended = threading.Condition(), None

    def start(self):
        """Ask every source that has not answered and is not being asked."""
        with self.news:
            if not self.labels:
                self.labels = self.client.sources()
            for name in [name for name in self.labels if name not in self.found and name not in self.running]:
                self.failed.discard(name)
                self.running.add(name)
                threading.Thread(target=self._ask, args=(name,), name='shelfmark-search', daemon=True).start()
            self.ended = None if self.running else time.monotonic()

    def _ask(self, name):
        rows, answered = None, False
        try:
            rows, answered = self.client.search(self.query, name), True
        except (TransportError, ClientError):
            pass  # its name is shown as one that did not answer
        finally:
            with self.news:
                self.running.discard(name)
                if not answered:
                    self.failed.add(name)
                elif rows is None:
                    del self.labels[name]
                else:
                    self.found[name] = rows
                if not self.running:
                    self.ended = time.monotonic()
                self.news.notify_all()

    def wait(self, seen, seconds):
        """(name, releases) of each source that answered and isn't in ``seen``,
        as soon as there is one; the labels still searching; those that failed."""
        with self.news:
            self.news.wait_for(lambda: self.found.keys() - seen or not self.running, seconds)
            labels = lambda names: [self.labels[name] or 'Shelfmark' for name in self.labels if name in names]
            return ([(name, rows) for name, rows in self.found.items() if name not in seen],
                labels(self.running), labels(self.failed))


_searches, _searches_lock = {}, threading.Lock()


def running_search(client, key, query):
    """The search for this in this connection, also one that somebody else started."""
    with _searches_lock:
        now = time.monotonic()
        for old in [k for k, search in _searches.items() if search.ended and now - search.ended > KEEP_SECONDS]:
            del _searches[old]
        search = _searches.get(key)
        if search is None:
            if sum(not other.ended for other in _searches.values()) >= MAX_SEARCHES:
                raise TransportError('source_busy')
            search = _searches[key] = Search(client, query)
    return search


class ShelfmarkService:
    def __init__(self, repository, *, transfer=run_transfer):
        self.repository, self.transfer = repository, transfer

    def browse(self, owner_id, connection_id, *, selection=None, query=None, seen=()):
        """``seen`` names the sources whose results the page already has."""
        snapshot = self.repository.connection_config(connection_id)
        files = None
        if selection is not None:
            payload = self.repository.offer_payload(owner_id, selection, connection_id).offer
            if payload.get('kind') == 'shelfmark_files' and query is None:
                files = payload
                query = files['term']
            elif payload.get('kind') != 'shelfmark_search':
                raise NotFound('Search selection is unavailable')
        if query is not None and (not isinstance(query, str) or not query.strip() or len(query) > 500):
            raise TransportError('invalid_search')
        page = self.repository.offer_page(owner_id, connection_id, expected_revision=snapshot.revision)
        result = {'title': 'Shelfmark', 'protocol': 'shelfmark', 'publications': [], 'navigation': [],
            'pagination': [], 'groups': [], 'facets': [],
            'searches': [{'title': '', 'selection': page.add({'kind': 'shelfmark_search'})}]}
        if query is not None:
            term = ' '.join(query.split())
            client = ShelfmarkClient(snapshot.config, transfer=self.transfer)
            book = files and files.get('book')
            if not files and not seen:
                for row in client.books(term):
                    publication = self._book(client, page, term, row)
                    if publication:
                        result['publications'].append(publication)
            if book or result['publications']:
                result['manual'] = {'title': term, 'relations': [],
                    'selection': page.add({'kind': 'shelfmark_files', 'term': term})}
            if result['publications']:
                page.save()
                return result
            if book:
                result.update(title=book['title'], authors=files['authors'])
            identity = (book['provider'], book['book_id']) if book else term.casefold()
            key = (connection_id, snapshot.revision, identity)
            search = running_search(client, key, book or term)
            if not seen or not search.labels:
                try:
                    search.start()
                except Exception:
                    # Nothing was asked yet, so the next try begins afresh.
                    with _searches_lock:
                        _searches.pop(key, None)
                    raise
            answers, searching, failed = search.wait(set(seen), WAIT_SECONDS)
            shown = [self._publication(client, page, connection_id, snapshot.revision, release, search.labels.get(name))
                for name, releases in answers for release in releases]
            # What can be added comes first; each half keeps Shelfmark's order.
            result['publications'] = sorted(shown, key=lambda row: not row['offers'])
            result.update(searched=[name for name, _releases in answers], searching=searching, unanswered=failed)
        page.save()
        return result

    def _book(self, client, page, term, row):
        if not isinstance(row, dict):
            return None
        title = _text(row.get('title'))
        provider, identifier = row.get('provider'), row.get('provider_id')
        if not title or not all(isinstance(value, str) and 0 < len(value) <= limit and value == _text(value)
                for value, limit in ((provider, 64), (identifier, 256))):
            return None
        names = row.get('authors')
        authors = list(filter(None, (_text(name, 128) for name in names[:10]))) if isinstance(names, list) else []
        book = dict(provider=provider, book_id=identifier, title=title, author=', '.join(authors))
        selection = page.add({'kind': 'shelfmark_files', 'term': term, 'book': book, 'authors': authors})
        year, position = row.get('publish_year'), row.get('series_position')
        year = str(year) if type(year) is int and 0 < year <= 9999 else ''
        series = _text(row.get('series_name'), 200)
        if series and type(position) in (int, float) and 0 <= position < 100000:
            series += f' #{position:g}'
        return {'title': title, 'identity': selection, 'authors': authors, 'languages': [], 'offers': [],
            'description': ' · '.join(filter(None, (year, series))),
            'cover': self._cover(client, page, row.get('cover_url')),
            'navigation': [{'title': title, 'relations': ['releases'], 'selection': selection}]}

    def _cover(self, client, page, cover):
        if isinstance(cover, str) and cover and len(cover) < 2048:
            try:
                return page.add({'kind': 'cover', 'href': normalized_url(urljoin(client.url(''), cover))})
            except (ValueError, TransportError):
                pass

    def _publication(self, client, page, connection_id, revision, release, label):
        extra = release.get('extra') if isinstance(release.get('extra'), dict) else {}
        title = _text(release.get('title')) or 'Untitled release'
        key = self.repository.box.display_identity(json.dumps([connection_id, revision, release_identity(release)]))
        author, language = _text(extra.get('author')), _text(release.get('language'), 16)
        origin = _text(release.get('indexer') or label or release['source'].replace('_', ' '), 80)
        row = {'title': title, 'identity': key, 'authors': [author] if author else [],
            'languages': [language] if re.fullmatch(r'[a-z]{2,3}(-[A-Za-z]+)?', language) else [],
            'description': ' · '.join(filter(None, (_text(release.get('format'), 16).upper(), _text(release.get('size'), 32), origin))),
            'offers': [], 'navigation': [],
            'cover': self._cover(client, page, extra.get('preview'))}
        kind = _text(release.get('format'), 16).upper()
        if not kind:
            # Torrent and Usenet names often don't tell; the file is checked once it's here.
            kind = {'torrent': 'Torrent', 'nzb': 'NZB', 'usenet': 'NZB'}.get(release.get('protocol'))
        if kind == 'MOBI' and client.config.get('allow_mobi') is not True:
            row['unavailable_reason'] = 'unsupported_release'
        elif kind in FORMATS or kind in ('Torrent', 'NZB'):
            row['offers'] = [{'format': kind, 'label': None, 'identity': key, 'relation': 'download',
                'offer_id': page.add({'kind': 'acquisition', 'transport': 'shelfmark', 'media_type': MEDIA_TYPE,
                    'title': title, 'release_key': key, 'release': release,
                    'client_id': connection_id, 'client_revision': revision})}]
        else:
            row['unavailable_reason'] = 'unsupported_release'
        return row
