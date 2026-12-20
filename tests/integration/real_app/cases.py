"""Explicitly invoked in isolation by test_real_app.py."""
import pytest

pytestmark = pytest.mark.integration


def test_second_app_preserves_live_runtime(real_app):
    import sys
    import threading
    import _thread
    import cps
    from cps import services
    from cps.services.background_scheduler import BackgroundScheduler

    updater = cps.updater_thread
    scheduler = BackgroundScheduler._instance
    assert scheduler is not None
    assert updater.is_alive()
    assert scheduler.scheduler.running
    scheduler_thread = scheduler.scheduler._thread
    assert scheduler_thread.is_alive()
    assert isinstance(cps._process_runtime_lock, _thread.RLock)
    assert not cps._process_runtime_lock._is_owned()
    # Nonblocking acquisition from a different OS thread checks ownership and
    # release without risking a deadlock or invoking the factory off-thread.
    def foreign_acquire():
        acquired = cps._process_runtime_lock.acquire(blocking=False)
        acquisitions.append(acquired)
        if acquired:
            cps._process_runtime_lock.release()

    acquisitions = []
    with cps._process_runtime_lock:
        probe = threading.Thread(target=foreign_acquire)
        probe.start()
        probe.join(timeout=2)
        assert not probe.is_alive()
    assert acquisitions == [False]

    ownership = []
    def profile(frame, event, arg):
        if event == "call" and frame.f_code is cps.create_app.__wrapped__.__code__:
            ownership.append(cps._process_runtime_lock._is_owned())

    previous = sys.getprofile()
    try:
        sys.setprofile(profile)
        second = cps.create_app(cps.config, services)
    finally:
        sys.setprofile(previous)
    assert second is not real_app
    assert ownership == [True]
    assert cps.updater_thread is updater and updater.is_alive()
    assert BackgroundScheduler._instance is scheduler
    assert scheduler.scheduler.running
    assert scheduler.scheduler._thread is scheduler_thread
    assert scheduler_thread.is_alive()
    assert sum(t is updater for t in threading.enumerate()) == 1
    assert sum(isinstance(t, type(updater)) for t in threading.enumerate()) == 1
    assert sum(t.name == scheduler_thread.name for t in threading.enumerate()) == 1
    assert not cps._process_runtime_lock._is_owned()
    probe = threading.Thread(target=foreign_acquire)
    probe.start()
    probe.join(timeout=2)
    assert not probe.is_alive()
    assert acquisitions == [False, True]
    print("LIFECYCLE second: updater_alive=True updater_count=1 scheduler_running=True "
          "scheduler_thread_count=1 same_runtime=True factory_lock_owned=True "
          "foreign_acquire_held=False foreign_acquire_after=True")



def test_real_bootstrap(real_app):
    from cps.reverseproxy import ReverseProxied, TrustedProxyPeers

    import cps

    assert cps.config.db_configured
    assert real_app.blueprints
    assert isinstance(real_app.wsgi_app, TrustedProxyPeers)
    assert isinstance(real_app.wsgi_app.app, ReverseProxied)
    assert "csrf" in real_app.extensions
    assert real_app.error_handler_spec
    response = real_app.test_client().get("/login")
    assert response.status_code == 200
    assert b"csrf_token" in response.data


def test_dashboard_icon_is_served_without_signing_in(real_app):
    # #2616: dashboards (Homepage, Heimdall) fetch this icon with no session,
    # so the real app must hand it to an anonymous client as SVG.
    response = real_app.test_client().get("/static/CalibreWebNextgen-square.svg")
    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"
    assert b"<svg" in response.data


def blueprint_probes(app):
    """Choose a real rule per blueprint; fail closed on unsupported converters."""
    from uuid import UUID
    from werkzeug.routing import IntegerConverter, FloatConverter, UUIDConverter

    adapter = app.url_map.bind("localhost")
    for name in app.blueprints:
        rules = [r for r in app.url_map.iter_rules()
                 if r.endpoint.rsplit(".", 1)[0] == name]
        if not rules:
            assert name == "jinjia", f"New routeless blueprint needs a behavioral check: {name}"
            assert app.jinja_env.filters["shortentitle"]("fixture", 20) == "fixture"
            continue
        candidates = sorted(rules, key=lambda r: (
            "GET" not in r.methods, not r.endpoint.endswith(".authorized"),
            len(r.arguments), r.rule))
        for rule in candidates:
            values = dict(rule.defaults or {})
            for key in rule.arguments - values.keys():
                converter = rule._converters[key]
                if isinstance(converter, IntegerConverter):
                    values[key] = 1
                elif isinstance(converter, FloatConverter):
                    values[key] = 1.0
                elif isinstance(converter, UUIDConverter):
                    values[key] = UUID(int=1)
                else:
                    values[key] = "fixture"
            method = "GET" if "GET" in rule.methods else "POST"
            path = adapter.build(rule.endpoint, values, method=method)
            endpoint, _ = adapter.match(path, method=method)
            if endpoint == rule.endpoint:
                yield name, method, path
                break
        else:
            pytest.fail(f"No reachable rule for {name}")


def test_blueprint_requests(real_app):
    import json

    rows = []
    for name, method, path in blueprint_probes(real_app):
        response = real_app.test_client().open(path, method=method)
        assert response.status_code < 500, (name, method, path, response.status_code)
        row = {"blueprint": name, "method": method, "path": path,
               "status": response.status_code, "mimetype": response.mimetype,
               "location": response.headers.get("Location"),
               "json": response.get_json(silent=True)}
        # Werkzeug's test client presents REMOTE_ADDR 127.0.0.1; a request through
        # a container's published port arrives from the bridge gateway. A route that
        # reads the client address therefore answers differently through the two
        # probes for a reason that is not a difference in the application. Ask each
        # route directly, from a documentation-range address (RFC 5737), so the
        # Docker comparison can exclude exactly the routes that demonstrably care
        # rather than a hand-maintained list. No assertion here: a route is entitled
        # to refuse a stranger, and this probe only classifies.
        stranger = real_app.test_client().open(
            path, method=method, environ_base={"REMOTE_ADDR": "192.0.2.10"})
        row["client_address_sensitive"] = (
            stranger.status_code != row["status"]
            or stranger.mimetype != row["mimetype"]
            or stranger.headers.get("Location") != row["location"]
            or stranger.get_json(silent=True) != row["json"])
        rows.append(row)
        print("BLUEPRINT", name, method, path, response.status_code, response.mimetype)
    assert len(rows) == len(real_app.blueprints) - 1

    # Comparing the app to its own enumeration cannot notice a blueprint that
    # stopped being registered: the loop simply gets shorter and every remaining
    # answer still holds. MEASURED -- deleting the OPDS registration outright left
    # this suite green before this check existed. The committed list is the only
    # thing here that does not come from the app itself.
    import pathlib
    pinned = json.loads(pathlib.Path(__file__).with_name("blueprints.json").read_text())
    expected = pinned["always"]
    # Conditional blueprints are registered only when their condition holds, and
    # this fixture boots with the shipped defaults. Their absence is not an error
    # and their presence is not an error -- they are listed so the gap is visible
    # rather than silent, and so an unexpected NEW blueprint still fails below.
    conditional = [name for names in pinned["conditional"].values() for name in names]
    actual = sorted(real_app.blueprints)
    missing = [name for name in expected if name not in actual]
    added = [name for name in actual if name not in expected and name not in conditional]
    assert not missing, (
        "blueprint(s) no longer registered: %s. If the removal is intended, delete "
        "them from tests/integration/real_app/blueprints.json in the same commit."
        % missing)
    assert not added, (
        "new blueprint(s) not in the pinned list: %s. Add them to "
        "tests/integration/real_app/blueprints.json so a later disappearance is a diff."
        % added)

    print("REAL_APP_WIRE=" + json.dumps(rows, sort_keys=True))


def test_registration_is_load_bearing(real_app):
    """A bare factory has no login route; registration must change the wire."""
    import cps
    from cps import services
    from cps.main import register_blueprints

    bare = cps.create_app(cps.config, services)
    assert bare.test_client().get("/login").status_code == 404
    # Flask forbids registering after the first request: use another fresh app.
    registered = cps.create_app(cps.config, services)
    register_blueprints(registered)
    response = registered.test_client().get("/login")
    assert response.status_code == 200
    assert b"csrf_token" in response.data
    assert registered.test_client().post("/login", data={}).status_code == 400
    assert real_app.test_client().post("/login", data={}).status_code == 400


def test_native_lock_stalls_greenlets(real_app):
    """Characterize the forward constraint in this disposable process only."""
    import threading
    import gevent
    from gevent import monkey
    import cps

    assert not monkey.is_module_patched("threading")
    held = threading.Event()
    contending = threading.Event()
    release = threading.Event()
    events = []

    def owner():
        with cps._process_runtime_lock:
            held.set()
            # The bounded wait starts once the contender is at the lock, so a
            # slow scheduler cannot let it run out first. It is bounded so the
            # lock is released even though the blocked hub never runs the
            # observer that would release it.
            contending.wait(timeout=5)
            release.wait(timeout=0.5)
            events.append("os_release")

    thread = threading.Thread(target=owner)
    thread.start()
    assert held.wait(timeout=2)

    def contender():
        events.append("lock_wait")
        contending.set()
        with cps._process_runtime_lock:
            events.append("lock_acquired")

    def observer():
        events.append("greenlet_ran")
        release.set()

    jobs = [gevent.spawn(contender), gevent.spawn(observer)]
    gevent.joinall(jobs, timeout=3, raise_error=True)
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert all(job.ready() for job in jobs)
    assert events == ["lock_wait", "os_release", "lock_acquired", "greenlet_ran"]
    print("LOCK native unpatched: " + " -> ".join(events))

def test_duplicate_resolution_confirms_the_preview_through_real_routes(real_app):
    """The SPA wire preserves editions and rejects a stale plan before deleting.

    Uses real authentication, CSRF, metadata/app databases, duplicate indexing,
    backups and deletion. A newly imported copy must survive an old confirmation;
    a fresh confirmation deletes only its listed losers and keeps their backup.
    """
    from datetime import datetime
    from pathlib import Path
    from cps import calibre_db, db
    from cps.duplicates import CWA_DB, duplicate_resolution_root
    from cps.duplicate_index import rebuild_duplicate_index

    client = real_app.test_client()
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    assert client.post('/api/v1/auth/login', json={
        'username': 'admin', 'password': 'admin123',
    }, headers={'X-CSRFToken': token}).status_code == 200
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    headers = {'X-CSRFToken': token}
    preview_url = '/duplicates/preview-resolution'
    execute_url = '/duplicates/execute-resolution'
    assert client.post(execute_url, json={'strategy': 'newest'}).status_code == 400
    import kobo_fixture
    kobo_fixture.create_reader()
    reader = kobo_fixture.login(real_app.test_client())
    reader_token = reader.get('/api/v1/auth/csrf').get_json()['csrf_token']
    for url in (preview_url, execute_url):
        response = reader.post(url, json={'strategy': 'newest'},
                               headers={'X-CSRFToken': reader_token})
        assert response.status_code == 403, response.get_data(as_text=True)
    for url in (preview_url, execute_url):
        for payload in ([], {'strategy': 'invalid'}, {'expected_preview': None}):
            # A null preview is invalid only on execute; preview ignores it.
            if url == preview_url and isinstance(payload, dict) and 'expected_preview' in payload:
                continue
            response = client.post(url, json=payload, headers=headers)
            assert response.status_code == 400, response.get_data(as_text=True)

    def add_copy(day, publisher):
        with real_app.app_context():
            calibre_db.ensure_session()
            date = datetime(2024, 1, day)
            book = db.Books('Preview fixture', 'Preview fixture', 'Fixture Author',
                            date, date, '1.0', date, f'Fixture/Copy {day}', None, [], [])
            author = calibre_db.session.query(db.Authors).filter_by(name='Fixture Author').first()
            book.authors = [author or db.Authors('Fixture Author', 'Fixture Author', '')]
            book.publishers = [db.Publishers(publisher, '')]
            calibre_db.session.add(book)
            calibre_db.session.commit()
            book_id = book.id
            rebuild_duplicate_index(CWA_DB().cwa_settings)
            path = Path(real_app.config['CWA_TEST_ROOT']) / 'library' / book.path
            path.mkdir(parents=True)
            (path / 'original.txt').write_text(f'edition {day}')
            return book_id

    first = add_copy(1, 'OUP')
    second = add_copy(2, 'Penguin Classics')
    response = client.post(preview_url, json={'strategy': 'newest'}, headers=headers)
    assert response.status_code == 200
    plan = response.get_json()
    assert plan['success'], plan
    assert plan['preview'][0]['kept_book_edition'] == {'publisher': 'Penguin Classics', 'year': 2024}
    assert plan['preview'][0]['deleted_books_info'][0]['publisher'] == 'OUP'
    third = add_copy(3, 'A later edition')
    response = client.post(execute_url, json={
        'strategy': 'newest', 'expected_preview': plan['preview'],
    }, headers=headers)
    assert response.status_code == 200
    assert response.get_json()['success'] is False, response.get_json()
    with real_app.app_context():
        assert calibre_db.session.query(db.Books).count() == 3

    plan = client.post(preview_url, json={'strategy': 'newest'}, headers=headers).get_json()
    assert plan['deleted_count'] == 2, plan
    result = client.post(execute_url, json={
        'strategy': 'newest', 'expected_preview': plan['preview'],
    }, headers=headers).get_json()
    assert result['success'], result
    assert result['deleted_count'] == 2
    with real_app.app_context():
        assert [book.id for book in calibre_db.session.query(db.Books).all()] == [third]
        backup = Path(duplicate_resolution_root())
        for book_id in (first, second):
            assert list(backup.glob(f'*/book_{book_id}/original.txt')), list(backup.rglob('*'))


def test_author_case_edit_preserves_originals_when_folder_is_taken(real_app, monkeypatch):
    from datetime import datetime, timezone
    from pathlib import Path
    from cps import calibre_db, constants, db

    library = Path(real_app.config['CWA_TEST_ROOT']) / 'library'
    fixtures = Path(__file__).resolve().parents[2] / 'fixtures' / 'sample_books'
    monkeypatch.setattr(constants, 'CWA_METADATA_CHANGE_LOGS_DIR', str(library.parent / 'edits'))
    (library / 'BI').mkdir()
    # Where both spellings resolve to the same directory, use a legacy name
    # to keep the two source folders distinct and exercise the same collision.
    primary_folder = 'bi' if not (library / 'bi').exists() else 'bi (legacy)'

    books = {}
    with real_app.app_context():
        calibre_db.ensure_session()
        session = calibre_db.session
        primary = db.Authors('bi', 'bi', '')
        lead = db.Authors('Lead Writer', 'Lead Writer', '')
        wide = db.Authors('ＢＩ', 'ＢＩ', '')
        other = db.Authors('Other Reader', 'Reader, Other', '')
        now = datetime.now(timezone.utc)
        for title, folder, authors, author_sort, filename in (
            ('Minimal Primary', primary_folder, [primary, other], 'bi  &  Reader, Other', 'test_minimal_valid.epub'),
            ('Second Primary', primary_folder, [primary, other], 'bi & Reader, Other', 'test_noteref_links.epub'),
            ('Minimal Secondary', 'Lead Writer', [lead, primary], 'Writer, Lead & bi', 'test_rich_metadata.epub'),
            ('Minimal Wide', 'BI', [wide], 'ＢＩ', 'test_ltr_horizontal.epub'),
        ):
            book = db.Books(title, title, author_sort, now, now, '1.0', now, '', None, [], [])
            book.authors = authors
            session.add(book)
            session.flush()
            book.path = f'{folder}/{title} ({book.id})'
            stored_name = f'{title} original'
            original = (fixtures / filename).read_bytes()
            book.data.append(db.Data(book.id, 'EPUB', len(original), stored_name))
            file = library / book.path / f'{stored_name}.epub'
            file.parent.mkdir(parents=True)
            file.write_bytes(original)
            books[title] = (book.id, original, file)
        session.commit()

    client = real_app.test_client()
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    assert client.post('/api/v1/auth/login', json={
        'username': 'admin', 'password': 'admin123',
    }, headers={'X-CSRFToken': token}).status_code == 200
    headers = {'X-CSRFToken': client.get('/api/v1/auth/csrf').get_json()['csrf_token']}

    def check_originals():
        for title, (book_id, original, _) in books.items():
            response = client.get(f'/show/{book_id}/epub?lookup=1')
            assert response.status_code == 200, title
            assert response.data == original, title

    check_originals()
    edited_id = books['Minimal Secondary'][0]
    response = client.post(f'/api/v1/books/{edited_id}/metadata',
                           json={'authors': 'Lead Writer & BI'}, headers=headers)
    assert response.status_code == 200
    check_originals()
    result = response.get_json()
    assert 'errors' not in result
    assert set(result['authors'].split(' & ')) == {'Lead Writer', 'BI'}
    primary_id, primary_bytes, primary_file = books['Minimal Primary']
    metadata = client.get(f'/api/v1/books/{primary_id}/metadata').get_json()
    assert set(metadata['authors'].split(' & ')) == {'BI', 'Other Reader'}
    sort = client.get(f'/ajax/sort_value/authors/{primary_id}').get_json(force=True)
    assert sort['author_sort'] == 'BI  &  Reader, Other'
    assert primary_file.read_bytes() == primary_bytes
    _, wide_bytes, wide_file = books['Minimal Wide']
    assert wide_file.read_bytes() == wide_bytes

    # Auto-sort adopts the submitted order even if the lead has an older
    # per-author sort value that doesn't match the generated book sort.
    response = client.post('/ajax/editselectedbooks', json={
        'selections': [edited_id],
        'authors': 'Lead Writer & BI & Other Reader',
        'checkA': 'true',
    }, headers=headers)
    assert response.get_json(force=True)['success']
    with real_app.app_context():
        calibre_db.ensure_session()
        assert calibre_db.get_book(edited_id).path.split('/')[0] == 'Lead Writer'

    # A different spelling of the same directory is safe, including on APFS.
    response = client.post(f'/api/v1/books/{edited_id}/metadata',
                           json={'authors': 'LEAD WRITER & BI'}, headers=headers)
    result = response.get_json()
    assert response.status_code == 200 and 'errors' not in result
    assert set(result['authors'].split(' & ')) == {'LEAD WRITER', 'BI'}
    check_originals()

    second_primary_id = books['Second Primary'][0]
    selected = [primary_id, second_primary_id]
    response = client.post('/ajax/editselectedbooks', json={
        'selections': selected,
        'authors': 'Other Reader & BI',
        'checkA': 'false',
    }, headers=headers)
    assert response.get_json(force=True)['success']
    assert primary_file.read_bytes() == primary_bytes

    response = client.post('/ajax/editselectedbooks', json={
        'selections': selected,
        'authors': 'Other Reader & Bi',
        'checkA': 'false',
    }, headers=headers)
    assert response.get_json(force=True)['success']
    with real_app.app_context():
        calibre_db.ensure_session()
        for book_id in selected:
            assert calibre_db.get_book(book_id).path.split('/')[0] == 'Bi'
    check_originals()


def test_bulk_case_edit_keeps_lead_with_custom_author_sort(real_app, monkeypatch):
    # #3087 review: with automatic sort off, a case edit regenerated the lead's
    # sort but left the book's custom token, so the coauthor became the lead
    # and the book moved under the coauthor's folder.
    from datetime import datetime, timezone
    from pathlib import Path
    from cps import calibre_db, constants, db

    library = Path(real_app.config['CWA_TEST_ROOT']) / 'library'
    fixtures = Path(__file__).resolve().parents[2] / 'fixtures' / 'sample_books'
    monkeypatch.setattr(constants, 'CWA_METADATA_CHANGE_LOGS_DIR', str(library.parent / 'edits'))
    original = (fixtures / 'test_minimal_valid.epub').read_bytes()
    with real_app.app_context():
        calibre_db.ensure_session()
        session = calibre_db.session
        alice = db.Authors('Alice Smith', 'Smith family, Alice', '')
        bob = db.Authors('Bob Baker', 'Baker, Bob', '')
        now = datetime.now(timezone.utc)
        book = db.Books('Custom Sort', 'Custom Sort', 'Smith family, Alice & Baker, Bob',
                        now, now, '1.0', now, '', None, [], [])
        book.authors = [alice, bob]
        session.add(book)
        # A coauthor sharing Alice's custom sort keeps that token on a book
        # that isn't edited; only Alice's own generated token changes there.
        house = db.Authors('Bob Jones', 'Smith family, Alice', '')
        joint = db.Books('Joint', 'Joint', 'Smith family, Alice & Smith, Alice',
                         now, now, '1.0', now, '', None, [], [])
        joint.authors = [house, alice]
        session.add(joint)
        # A coauthor whose custom sort equals Alice's generated sort keeps it.
        carol = db.Authors('Carol Smith', 'Smith, Alice', '')
        swapped = db.Books('Swapped', 'Swapped', 'Smith, Alice & Smith family, Alice',
                           now, now, '1.0', now, '', None, [], [])
        swapped.authors = [carol, alice]
        session.add(swapped)
        # Two equal tokens: one is the house author's, one is Alice's.
        shared = db.Books('Shared', 'Shared', 'Smith family, Alice & Smith family, Alice',
                          now, now, '1.0', now, '', None, [], [])
        shared.authors = [house, alice]
        session.add(shared)
        session.flush()
        joint.path = f'Bob Jones/Joint ({joint.id})'
        swapped.path = f'Carol Smith/Swapped ({swapped.id})'
        shared.path = f'Bob Jones/Shared ({shared.id})'
        joint_id, swapped_id, shared_id = joint.id, swapped.id, shared.id
        book_id = book.id
        book.path = f'Alice Smith/Custom Sort ({book_id})'
        book.data.append(db.Data(book_id, 'EPUB', len(original), 'Custom Sort'))
        file = library / book.path / 'Custom Sort.epub'
        file.parent.mkdir(parents=True)
        file.write_bytes(original)
        session.commit()

    client = real_app.test_client()
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    assert client.post('/api/v1/auth/login', json={
        'username': 'admin', 'password': 'admin123',
    }, headers={'X-CSRFToken': token}).status_code == 200
    headers = {'X-CSRFToken': client.get('/api/v1/auth/csrf').get_json()['csrf_token']}
    response = client.post('/ajax/editselectedbooks', json={
        'selections': [book_id],
        'authors': 'ALICE SMITH & Bob Baker',
        'checkA': 'false',
    }, headers=headers)
    assert response.get_json(force=True)['success']
    with real_app.app_context():
        calibre_db.ensure_session()
        edited = calibre_db.get_book(book_id)
        assert edited.path.split('/')[0] == 'ALICE SMITH', edited.path
        assert [a.name for a in calibre_db.order_authors([edited])] == ['ALICE SMITH', 'Bob Baker']
        assert calibre_db.get_book(joint_id).author_sort == 'Smith family, Alice & SMITH, ALICE'
        assert calibre_db.get_book(swapped_id).author_sort == 'Smith, Alice & SMITH, ALICE'
        assert calibre_db.get_book(shared_id).author_sort == 'Smith family, Alice & SMITH, ALICE'
    download = client.get(f'/show/{book_id}/epub?lookup=1')
    assert download.status_code == 200 and download.data == original


def test_bulk_title_edit_whose_save_fails_leaves_the_book_readable(real_app, monkeypatch):
    # #3135: the files moved, the save failed and rolled the folder back in the
    # catalog, and the book could no longer be opened.
    from datetime import datetime, timezone
    from pathlib import Path
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import Session
    from cps import calibre_db, constants, db

    library = Path(real_app.config['CWA_TEST_ROOT']) / 'library'
    fixtures = Path(__file__).resolve().parents[2] / 'fixtures' / 'sample_books'
    monkeypatch.setattr(constants, 'CWA_METADATA_CHANGE_LOGS_DIR', str(library.parent / 'edits'))
    original = (fixtures / 'test_minimal_valid.epub').read_bytes()
    with real_app.app_context():
        calibre_db.ensure_session()
        session = calibre_db.session
        author = db.Authors('Dana Reed', 'Reed, Dana', '')
        now = datetime.now(timezone.utc)
        book = db.Books('Locked Out', 'Locked Out', 'Reed, Dana', now, now, '1.0', now, '', None, [], [])
        book.authors = [author]
        session.add(book)
        session.flush()
        book_id = book.id
        book.path = f'Dana Reed/Locked Out ({book_id})'
        book.data.append(db.Data(book_id, 'EPUB', len(original), 'Locked Out - Dana Reed'))
        file = library / book.path / 'Locked Out - Dana Reed.epub'
        file.parent.mkdir(parents=True)
        file.write_bytes(original)
        session.commit()

    client = real_app.test_client()
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    assert client.post('/api/v1/auth/login', json={
        'username': 'admin', 'password': 'admin123',
    }, headers={'X-CSRFToken': token}).status_code == 200
    headers = {'X-CSRFToken': client.get('/api/v1/auth/csrf').get_json()['csrf_token']}

    from cps import editbooks
    real_commit = Session.commit
    real_mark = editbooks.helper.mark_book_modified
    armed, failures = [], []

    def mark_book_modified(*args, **kwargs):
        armed.append(True)  # the bulk edit marks the book just before saving it
        return real_mark(*args, **kwargs)

    def commit(self):
        if armed and not failures:
            failures.append(True)
            raise OperationalError('COMMIT', {}, Exception('database is locked'))
        return real_commit(self)

    monkeypatch.setattr(editbooks.helper, 'mark_book_modified', mark_book_modified)
    monkeypatch.setattr(Session, 'commit', commit)
    response = client.post('/ajax/editselectedbooks', json={
        'selections': [book_id], 'title': 'Unlocked',
    }, headers=headers)
    monkeypatch.setattr(Session, 'commit', real_commit)
    assert failures, 'the save never failed, so the test did not exercise the rollback'
    assert not response.get_json(force=True)['success']
    with real_app.app_context():
        calibre_db.ensure_session()
        assert calibre_db.get_book(book_id).path == f'Dana Reed/Locked Out ({book_id})'
    download = client.get(f'/show/{book_id}/epub?lookup=1')
    assert download.status_code == 200 and download.data == original


def _readable_book(real_app, monkeypatch, title, author_name):
    """A saved book with a real file, and a signed-in client."""
    from datetime import datetime, timezone
    from pathlib import Path
    from cps import calibre_db, constants, db

    library = Path(real_app.config['CWA_TEST_ROOT']) / 'library'
    fixtures = Path(__file__).resolve().parents[2] / 'fixtures' / 'sample_books'
    monkeypatch.setattr(constants, 'CWA_METADATA_CHANGE_LOGS_DIR', str(library.parent / 'edits'))
    original = (fixtures / 'test_minimal_valid.epub').read_bytes()
    with real_app.app_context():
        calibre_db.ensure_session()
        session = calibre_db.session
        now = datetime.now(timezone.utc)
        book = db.Books(title, title, author_name, now, now, '1.0', now, '', None, [], [])
        book.authors = [db.Authors(author_name, author_name, '')]
        session.add(book)
        session.flush()
        book_id = book.id
        book.path = f'{author_name}/{title} ({book_id})'
        book.data.append(db.Data(book_id, 'EPUB', len(original), f'{title} - {author_name}'))
        file = library / book.path / f'{title} - {author_name}.epub'
        file.parent.mkdir(parents=True)
        file.write_bytes(original)
        session.commit()

    client = real_app.test_client()
    token = client.get('/api/v1/auth/csrf').get_json()['csrf_token']
    assert client.post('/api/v1/auth/login', json={
        'username': 'admin', 'password': 'admin123',
    }, headers={'X-CSRFToken': token}).status_code == 200
    headers = {'X-CSRFToken': client.get('/api/v1/auth/csrf').get_json()['csrf_token']}

    def check_unchanged():
        with real_app.app_context():
            calibre_db.ensure_session()
            calibre_db.session.expire_all()
            saved = calibre_db.get_book(book_id)
            assert (saved.title, saved.path) == (title, f'{author_name}/{title} ({book_id})')
        download = client.get(f'/show/{book_id}/epub?lookup=1')
        assert download.status_code == 200 and download.data == original

    check_unchanged()
    return book_id, client, headers, check_unchanged


def test_classic_edit_that_fails_after_the_move_leaves_the_book_readable(real_app, monkeypatch):
    # The files move before the rest of the form is read. A field that can't be
    # used rolled the catalog back and left the files in the new folder.
    book_id, client, headers, check_unchanged = _readable_book(
        real_app, monkeypatch, 'Half Edited', 'Erin Cole')
    from cps import editbooks
    moves = []
    real_move = editbooks.helper.update_dir_structure

    def update_dir_structure(*args, **kwargs):
        error = real_move(*args, **kwargs)
        moves.append(error)
        return error

    monkeypatch.setattr(editbooks.helper, 'update_dir_structure', update_dir_structure)
    client.post(f'/admin/book/{book_id}', data={
        'title': 'Fully Edited', 'authors': 'Erin Cole', 'author_sort': 'Erin Cole',
        'rating': 'not a number',
    }, headers=headers)
    assert moves == [False], 'the files never moved, so the test did not exercise the failure'
    check_unchanged()


def test_inline_title_and_author_edits_are_not_saved_when_the_move_fails(real_app, monkeypatch):
    # The edit answered "failed" and still saved the new title or author.
    book_id, client, headers, check_unchanged = _readable_book(
        real_app, monkeypatch, 'Stuck Folder', 'Finn Dale')
    from cps import editbooks
    monkeypatch.setattr(editbooks.helper, 'update_dir_structure',
                        lambda *args, **kwargs: 'permission denied')
    for field, value in (('title', 'Loose Folder'), ('authors', 'Gail Eames')):
        response = client.post(f'/api/v1/books/{book_id}/metadata',
                               json={field: value}, headers=headers)
        assert response.get_json()['errors'] == {field: 'permission denied'}
        check_unchanged()


def test_classic_sidebar_library_opens_the_classic_listing(real_app, monkeypatch):
    from bs4 import BeautifulSoup

    from cps import spa

    monkeypatch.setattr(spa, "spa_available", lambda: True)
    client = real_app.test_client()
    token = client.get("/api/v1/auth/csrf").json["csrf_token"]
    login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                        headers={"X-CSRFToken": token})
    assert login.status_code == 200

    browser = {"Accept": "text/html", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
    hot = client.get("/hot/stored/", headers=browser)
    assert hot.status_code == 200
    sidebar = BeautifulSoup(hot.data, "html.parser").select_one("#nav_new a")

    library = client.get(sidebar["href"], headers=browser)
    assert library.status_code == 200
    assert BeautifulSoup(library.data, "html.parser").select_one("#nav_new.active")

    home = client.get("/", headers=browser)
    assert home.status_code == 302
    assert home.location.rstrip("/") == "/app"


def test_classic_picker_reuses_exact_category_without_renaming_neighbor(real_app):
    import json
    import sqlite3
    from pathlib import Path

    from cps import calibre_db, config, db, ub
    from kobo_fixture import create_book

    library = Path(real_app.config["CWA_TEST_ROOT"]) / "library"
    catalog = library / "metadata.db"
    with sqlite3.connect(catalog) as connection:
        connection.executescript("""
            INSERT INTO custom_columns (id,label,name,datatype,is_multiple,normalized)
                VALUES (77,'genre_picker','Genre','text',1,1);
            CREATE TABLE custom_column_77 (id INTEGER PRIMARY KEY, value TEXT NOT NULL COLLATE NOCASE UNIQUE);
            CREATE TABLE books_custom_column_77_link
                (book INTEGER, value INTEGER, PRIMARY KEY (book,value));
        """)
    calibre_db.reconnect_db(config, ub.app_DB_path)
    source = create_book("Source category")
    neighbor = create_book("Unrelated category")
    target = create_book("Selected category")
    typed_target = create_book("Typed category")
    author = db.Authors("Fixture", "Fixture")
    for book in (target, typed_target):
        book.authors = [author]
        book.author_sort = "Fixture"
    for book in (source, neighbor, target, typed_target):
        (library / book.path).mkdir(parents=True, exist_ok=True)

    exact, similar = "Shelf_\r\nLocal ", "ShelfX\r\nLocal"
    category = db.cc_classes[77]
    source.custom_column_77 = [category(value=exact), category(value="Alpha")]
    neighbor.custom_column_77 = [category(value=similar), category(value="WordsX")]
    calibre_db.session.commit()
    source_id, neighbor_id, target_id, typed_id = source.id, neighbor.id, target.id, typed_target.id
    originals = {row.value: row.id for row in source.custom_column_77}

    client = real_app.test_client()
    token = client.get("/api/v1/auth/csrf").json["csrf_token"]
    login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin123"},
                        headers={"X-CSRFToken": token})
    assert login.status_code == 200
    token = client.get("/api/v1/auth/csrf").json["csrf_token"]
    def submit(book_id, visible, encoded=None):
        form = {"csrf_token": token, "authors": "Fixture", "comments": "", "custom_column_77": visible}
        if encoded is not None:
            form["custom_column_77_picker"] = encoded
        response = client.post(f"/admin/book/{book_id}", data=form, content_type="multipart/form-data")
        assert response.status_code in (200, 302)

    submit(target_id, exact + ", alpha", json.dumps([exact, "alpha"]))
    submit(typed_id, "Words_", "{")
    with sqlite3.connect(catalog) as connection:
        links = connection.execute("""
            SELECT links.book, category.id, category.value
            FROM books_custom_column_77_link AS links
            JOIN custom_column_77 AS category ON category.id = links.value
        """).fetchall()
    assert {(row, value) for book, row, value in links if book == target_id} == {
        (originals[value], value) for value in (exact, "Alpha")
    }
    assert {value for book, _, value in links if book == source_id} == {exact, "Alpha"}
    assert {value for book, _, value in links if book == neighbor_id} == {similar, "WordsX"}
    assert [value for book, _, value in links if book == typed_id] == ["Words_"]
