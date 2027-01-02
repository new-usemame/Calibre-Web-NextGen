# SPDX-License-Identifier: GPL-3.0-or-later
"""Book requests that can outlive a catalog selection."""
import re
import time
import unicodedata
import uuid

from sqlalchemy import select, text

from ... import constants, ub, logger
from . import admission, runtime
from .catalog import CatalogService
from .contracts import DIRECT_FORMATS, MOBI_MEDIA_TYPE
from .newznab import IndexerService
from .shelfmark import ShelfmarkService, WAIT_SECONDS
from .storage import Conflict, NotFound, _serialize_write

W = ub.AcquisitionWish.__table__
FIELDS = 'id title author state created_at updated_at searched_at found job_id connection_id book_id'.split()
HOUR = 3600
DAY = 86400
_FEED_UNTIL = {}


def _words(value):
    plain = ''.join(c for c in unicodedata.normalize('NFKD', value.casefold())
                    if not unicodedata.combining(c))
    return re.findall(r'[^\W_]+', plain)


def _public(row):
    return {key: row[key] for key in FIELDS}


def _reopen(conn):
    ended = (" FROM acquisition_wish WHERE state='ordered' AND job_id IN "
             "(SELECT id FROM acquisition_job WHERE state IN ('failed','cancelled','rejected'))")
    # An update takes the write lock even when it changes nothing, and pages ask every few seconds.
    if conn.exec_driver_sql('SELECT 1' + ended + ' LIMIT 1').first():
        conn.exec_driver_sql("UPDATE acquisition_wish SET state='open',updated_at=? "
                             'WHERE id IN (SELECT id' + ended + ')', (time.time(),))


def listing(owner=None):
    with runtime.open_database(ub.app_DB_path) as engine, engine.begin() as conn:
        _reopen(conn)
        if owner is None:
            rows = conn.exec_driver_sql(
                "SELECT w.*,u.name FROM acquisition_wish w JOIN user u ON u.id=w.user_id "
                "WHERE w.state='open' AND (u.role & ?)=0 ORDER BY w.created_at", (admission.ORDER_ROLES,)).mappings()
            return [dict(_public(row), user_id=row.user_id, requested_by=row.name) for row in rows]
        rows = conn.execute(select(W).where(W.c.user_id == owner,
            (W.c.state == 'open') | (W.c.state.in_(('declined', 'arrived')) & (W.c.updated_at >= time.time()-30*DAY))
        ).order_by(W.c.created_at.desc())).mappings()
        return [_public(row) for row in rows]


def wish_key(title, author):
    return '|'.join(''.join(_words(s)) for s in (title, author))


def ask(owner, title=None, author='', connection_id=None):
    if connection_id is not None and (
            not isinstance(connection_id, str) or not connection_id.strip() or len(connection_id) > 36):
        raise admission.AdmissionError('invalid_request')
    rows, created = _store(owner, [(title, author)], connection_id)
    return rows[0], 201 if created else 200


def ask_many(owner, books):
    if (not isinstance(books, list) or not 1 <= len(books) <= 40
            or any(not isinstance(b, dict) or set(b) != {'title', 'author'} for b in books)):
        raise admission.AdmissionError('invalid_request')
    return _store(owner, [(b['title'], b['author']) for b in books], None)[0]


def _under_way(owner):
    return select(W).where(W.c.user_id == owner, (W.c.state == 'open') | (W.c.state == 'ordered') & text(
        "job_id IN (SELECT id FROM acquisition_job WHERE state!='imported')"))


def asked(owner):
    """What this person waits for, as keys of wish_key()."""
    with runtime.open_database(ub.app_DB_path) as engine, engine.connect() as conn:
        return {row.key for row in conn.execute(_under_way(owner)).mappings()}


def _store(owner, books, connection_id):
    for title, author in books:
        if not all(isinstance(s, str) and len(s.strip()) <= 512 for s in (title, author)) or not title.strip():
            raise admission.AdmissionError('invalid_request')
    keys = [wish_key(*book) for book in books]
    with runtime.open_database(ub.app_DB_path) as engine, engine.begin() as conn:
        _serialize_write(conn)
        _reopen(conn)
        active = _under_way(owner)
        rows = conn.execute(active).mappings().all()
        existing = {row.key: _public(row) for row in rows}
        new = {}
        for key, (title, author) in zip(keys, books):
            if key not in existing and key not in new:
                new[key] = dict(user_id=owner, title=title.strip(), author=author.strip(),
                                key=key, connection_id=connection_id)
        if new:
            if sum(row.state == 'open' for row in rows) + len(new) > 100:
                raise Conflict()
            conn.execute(W.insert(), list(new.values()))
            for row in conn.execute(active.where(W.c.key.in_(new))).mappings():
                existing[row.key] = _public(row)
        return [existing[key] for key in keys], bool(new)


def close(identifier, owner=None):
    with runtime.open_database(ub.app_DB_path) as engine, engine.begin() as conn:
        _reopen(conn)
        row = conn.execute(select(W).where(W.c.id == identifier)).mappings().first()
        if not row or owner is not None and row.user_id != owner:
            raise NotFound()
        if row.state != 'open':
            raise Conflict()
        changes = dict(state='withdrawn' if owner is not None else 'declined', updated_at=time.time())
        conn.execute(W.update().where(W.c.id == identifier).values(**changes))
        return dict(_public(row), **changes)


def order(repo, identifier, actor, connection_id=None, offer_id=None, idempotency_key=None):
    with repo.engine.begin() as conn:
        _serialize_write(conn)
        _reopen(conn)
        role = admission.account_role(repo.engine, actor) or 0
        row = conn.execute(select(W).where(W.c.id == identifier)).mappings().first()
        if not row or not role & constants.ROLE_ADMIN and row.user_id != actor:
            raise NotFound()
        if not role & admission.ORDER_ROLES:
            raise admission.AdmissionError('forbidden')
        owner = row.user_id
        if not all(isinstance(v, str) and v.strip() and len(v) <= 128
                   for v in (connection_id, offer_id, idempotency_key)):
            raise admission.AdmissionError('invalid_request')
        jobs = repo.tables.jobs
        if row.state == 'ordered':
            previous = conn.execute(select(jobs).where(jobs.c.id == row.job_id,
                jobs.c.owner_id == owner, jobs.c.connection_id == connection_id)).first()
            if previous:
                if previous.idempotency_key != idempotency_key:
                    chosen = repo.offer_payload(actor, offer_id, connection_id).offer
                    if chosen != repo.offer_payload(owner, previous.offer_id, connection_id).offer:
                        raise Conflict()
                return repo.get_job(owner, row.job_id)
        if row.state != 'open':
            raise Conflict()
        payload = repo.offer_payload(actor, offer_id, connection_id).offer
        revision = repo.connection_config(connection_id).revision
        if owner != actor:
            offer_id = str(uuid.uuid4())
            repo._store_offers(owner, connection_id, [(offer_id, payload)], lifetime=900,
                               expected_revision=revision, transaction=conn)
        job = admission.create_request(repo, owner, connection_id=connection_id, offer_id=offer_id,
                                       idempotency_key=idempotency_key, transaction=conn, reuse_file=True)
        now = time.time()
        # A file this person has asked for before is the same job, also one that ended badly.
        again = job.state in ('failed', 'cancelled', 'rejected')
        if again or job.state in ('awaiting_approval', 'queued'):
            conn.execute(jobs.update().where(jobs.c.id == job.id).values(
                state='failed' if again else 'queued', cancel_requested=False, approved_by=actor,
                add_to_my_library=True, updated_at=now))
        conn.execute(W.update().where(W.c.id == identifier).values(
            state='ordered', job_id=job.id, updated_at=now))
    if again:
        repo.retry(owner, job.id)
    return repo.get_job(owner, job.id)


def browse(repo, owner, source, service, *, hide=False, **options):
    result = service.browse(owner, source.id, **options)
    allowed = admission.configured_media_types(repo.engine)
    formats = {desc[0] for media, desc in DIRECT_FORMATS.items() if media in allowed}
    client_formats = bool(formats & {'EPUB', 'PDF'})
    if source.adapter == 'newznab' and 'MOBI' in formats:
        config = repo.connection_config(source.id).config
        client_formats = client_formats or MOBI_MEDIA_TYPE in admission.allowed_client_media_types(
            repo, config.get('client_id'), allowed_media_types=allowed)
    keys, titles = repo.requested_by_others(owner, source.id)
    with repo.engine.connect() as conn:
        titles |= {title.casefold().strip() for title in conn.execute(
            select(W.c.title).where(W.c.state == 'open', W.c.user_id != owner)).scalars()}
    if hide:
        result.pop('manual', None)
    for publication in _publications(result):
        asked = publication.get('identity') in keys or publication.get('title', '').casefold().strip() in titles
        if hide:
            if asked:
                publication['already_requested'] = True
            publication['offers'] = []
            publication['navigation'] = [nav for nav in publication.get('navigation', [])
                                         if 'releases' not in nav.get('relations', [])]
            continue
        publication['offers'] = [offer for offer in publication.get('offers', [])
            if offer.get('format') in formats or offer.get('format') in ('NZB', 'Torrent') and client_formats]
        if publication['offers'] and asked:
            publication['already_requested'] = True
    return result


def _publications(result):
    for section in [result] + result.get('groups', []):
        yield from section.get('publications', [])


ARTICLES = frozenset('the a an der die das le la les el los las il lo de het een o os as'.split())
# What may follow the title in the name of a file.
AFTER = frozenset("""a by epub pdf mobi azw3 ebook retail novel roman edition illustrated unabridged english german deutsch
    french francais spanish espanol italian italiano dutch nederlands portuguese portugues polish polski""".split())


def _title_matches(wish, title, authors=()):
    """Is this the book itself, and not another with these words in its title?"""
    authors = _words(' '.join(authors or ()))
    by = _words(wish.author)
    if not by:
        return {*_words(title), *authors}.issuperset(_words(wish.title) or [None])
    surname = _words(re.split(r'[,&]', wish.author)[0])[-1:]
    if surname and authors and surname[0] not in authors + _words(title):
        return False
    names = {*by, *authors}
    # "Sapiens: A Brief History" is often just "Sapiens", and a series can stand in front.
    return any(_has_title(title, _words(part), names) for part in {wish.title, *wish.title.split(':')})


def _matches(wish, publication):
    return bool(publication.get('offers')) and _title_matches(
        wish, publication.get('title', ''), publication.get('authors'))


def _has_title(title, wanted, names):
    while len(wanted) > 1 and wanted[0] in ARTICLES:
        wanted = wanted[1:]
    if not wanted:
        return False
    # "Frank Herbert - Dune (1965)", "Frank.Herbert.Dune.1965.EPUB" and "Dune: A Novel", not "Children of Dune".
    for start in [0] + [m.end() for m in re.finditer(r' - | – |[:/|()\[\]]', title)]:
        words = _words(title[start:])
        for first in range(len(words)):
            if words[first:first + len(wanted)] == wanted:
                ends = re.match(r'\W*?(?:$| - | – |[:/|()\[\],])', _rest(title[start:], first + len(wanted)))
                follows = words[first + len(wanted):][:1]
                if ends or not follows or follows[0].isdigit() or follows[0] in AFTER or follows[0] in names:
                    return True
            if words[first] not in names and words[first] not in ARTICLES:
                break
    return False


def _rest(text, count):
    """What stands after the first `count` words."""
    ends = [m.end() for m in re.finditer(r'[^\W_]+', text)]
    return text[ends[count - 1]:] if count <= len(ends) else ''


def _notice_arrivals(engine):
    """A wished book can also come in by hand: then nobody has to look for it any more."""
    from ..event_hooks import _library
    from ..new_from_authors import normal, same_author, title_forms
    with engine.connect() as conn:
        open_ones = conn.execute(select(W).where(W.c.state == 'open')).mappings().all()
    if not open_ones:
        return
    with _library() as library:
        newest = library.session.execute(text('SELECT max(id) FROM books')).scalar() or 0
        known = [wish.newest_book for wish in open_ones if wish.newest_book is not None]
        rows = library.session.execute(text(
            'SELECT b.id,b.title,a.name FROM books b JOIN books_authors_link l ON l.book=b.id '
            'JOIN authors a ON a.id=l.author WHERE b.id>:known ORDER BY b.id'),
            {'known': min(known)}).all() if known and min(known) < newest else []
    for wish in open_ones:
        if wish.newest_book == newest:
            continue
        changes = {'newest_book': newest}
        names = [name for name in re.split(r'\s*&\s*', wish.author) if name]
        for book, title, author in rows if wish.newest_book is not None else ():
            forms = title_forms(title) | title_forms(re.split(r': | \(', title)[0])
            if book > wish.newest_book and forms & title_forms(wish.title) and (not names or any(
                    same_author(name, author.replace('|', ',')) or normal(name) == normal(' '.join(reversed(author.split('|'))))
                    for name in names)):
                changes.update(state='arrived', book_id=book, updated_at=time.time())
                break
        with engine.begin() as conn:
            conn.execute(W.update().where(W.c.id == wish.id, W.c.state == 'open').values(**changes))


def _search(repo, wish, source):
    # Many catalogs, ours too, look for the whole phrase in the title.
    query = (wish.title if source.adapter == 'opds' else wish.title + ' ' + wish.author).strip()[:500]
    service = {'opds': CatalogService, 'newznab': IndexerService, 'shelfmark': ShelfmarkService}[source.adapter](repo)
    selection = None
    if source.adapter == 'opds':
        home = browse(repo, wish.user_id, source, service)
        if not home.get('searches'):
            return None
        selection = home['searches'][0]['selection']
    result = browse(repo, wish.user_id, source, service, selection=selection, query=query)
    if source.adapter == 'shelfmark' and result.get('manual'):
        selection, query = result['manual']['selection'], None
        result = browse(repo, wish.user_id, source, service, selection=selection)
    seen, count = set(), 0
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        count += sum(_matches(wish, pub) for pub in _publications(result))
        seen.update(result.get('searched', []))
        if not result.get('searching') or not result.get('searched') or time.monotonic() >= deadline:
            if not seen and (result.get('searching') or result.get('unanswered')):
                return None
            return count
        result = browse(repo, wish.user_id, source, service, selection=selection, query=query, seen=seen)


def _check_feeds(repo, database):
    now = time.time()
    for key in [k for k, until in _FEED_UNTIL.items() if until <= now]:
        del _FEED_UNTIL[key]
    due = [source for source in repo.list_connections()
           if source.adapter == 'newznab'
           and now >= _FEED_UNTIL.get((source.id, getattr(source, 'revision', None)), 0)]
    if not due:
        return
    with repo.engine.connect() as conn:
        waiting = conn.execute(select(W).where(
            W.c.state == 'open', W.c.found == 0,
            W.c.searched_at.is_not(None), W.c.searched_at <= now - HOUR,
        )).mappings().all()
    allowed = {uid: admission.account_allowed(database, uid) for uid in {w.user_id for w in waiting}}
    waiting = [w for w in waiting if allowed[w.user_id]]
    if not waiting:
        return
    service = IndexerService(repo)
    matched = set()
    for source in due:
        if not admission.instance_enabled(database):
            break
        key = (source.id, getattr(source, 'revision', None))
        _FEED_UNTIL[key] = now + HOUR
        try:
            rows = service.newest(source.id)
        except Exception as error:
            logger.create().warning('Book request feed failed (%s)', type(error).__name__)
            continue
        if not rows:
            # Indexers that refuse queryless searches or return nothing are left alone for a day.
            _FEED_UNTIL[key] = now + DAY
            continue
        for wish in waiting:
            if wish.id not in matched and any(
                    _title_matches(wish, row.get('title', ''), row.get('authors')) for row in rows):
                matched.add(wish.id)
    if matched:
        with repo.engine.begin() as conn:
            conn.execute(W.update().where(
                W.c.id.in_(matched), W.c.state == 'open', W.c.found == 0
            ).values(searched_at=None))


def look_again():
    database = ub.app_DB_path
    if not database or not admission.instance_enabled(database) or not admission.has_connections(database):
        return
    with runtime.open_repository(database) as repo:
        _notice_arrivals(repo.engine)
        with repo.engine.begin() as conn:
            _reopen(conn)
        try:
            _check_feeds(repo, database)
        except Exception as error:
            logger.create().warning('Book request feed failed (%s)', type(error).__name__)
        with repo.engine.connect() as conn:
            due = conn.execute(select(W).where(W.c.state == 'open',
                W.c.searched_at.is_(None) | (W.c.searched_at < time.time()-DAY)
            ).order_by(W.c.searched_at, W.c.created_at).limit(3)).mappings().all()
        for wish in due:
            counts = []
            for source in repo.list_connections():
                if source.adapter not in ('opds', 'newznab', 'shelfmark'):
                    continue
                if not admission.instance_enabled(database) or not admission.account_allowed(database, wish.user_id):
                    break
                try:
                    count = _search(repo, wish, source)
                    if count is not None:
                        counts.append(count)
                except Exception as error:
                    logger.create().warning('Book request search failed (%s)', type(error).__name__)
            now = time.time()
            changes = dict(searched_at=now, updated_at=now)
            if counts:
                changes['found'] = sum(counts)
                if changes['found'] and not wish.found and wish.found_at is None:
                    changes['found_at'] = now
            with repo.engine.begin() as conn:
                conn.execute(W.update().where(W.c.id == wish.id, W.c.state == 'open').values(**changes))
