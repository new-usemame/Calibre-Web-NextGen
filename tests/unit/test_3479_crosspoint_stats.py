# SPDX-License-Identifier: GPL-3.0-or-later
import hashlib

import pytest

from cps.services import app_passwords
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit
URL = '/kosync/api/v1/stats/'


@pytest.fixture
def world(monkeypatch, tmp_path):
    w = LibraryWorld(monkeypatch, tmp_path)
    w.enable_web()
    user = w.add_user('alice')
    w.add_user('bob')
    _, password = app_passwords.mint(user.id, 'Reader', session=w.session)
    w.session.commit()
    w.headers = {'x-auth-user': 'alice', 'x-auth-key': hashlib.md5(password.encode()).hexdigest()}
    yield w
    w.close()


def test_authenticate_proves_extension_support(world):
    response = world.client.get(URL + 'summary', headers=world.headers)
    assert response.status_code == 200 and response.data.lstrip().startswith(b'{')
    assert response.get_json()['seconds'] == 0


def test_retry_and_overlapping_daily_time_count_once(world):
    items = [dict(session_id=str(t), document='a' * 32, started_at=t, ended_at=t + 600,
                  seconds=600, utc_offset_minutes=-300) for t in (1767225600, 1767226800)]
    for _ in range(2):
        reply = world.client.put(URL + 'sessions', headers=world.headers, json=dict(device_id='d', items=items))
        assert reply.get_json()['accepted_session_ids'] == [i['session_id'] for i in items]
    reply = world.client.put(URL + 'counters/global', headers=world.headers, json=dict(
        device_id='d', counter_id='b' * 32, seconds=1200,
        daily=[dict(date='2025-12-31', seconds=1200, counter_id='c' * 32)]))
    assert reply.get_json()['accepted_daily'] == 1
    url = '/api/v1/reading-year?year=2025&tz=America/New_York'
    alice = world.browser('alice')
    assert alice.get(url).get_json()['crosspoint_minutes'] == 20
    assert 'crosspoint_minutes' not in alice.get(url.replace('America/New_York', 'UTC')).get_json()
    assert 'crosspoint_minutes' not in world.browser('bob').get(url).get_json()


def test_reset_preserves_lifetime_and_ignores_stale_snapshots(world):
    for cid, seconds in [('a', 600), ('b', 120), ('a', 60), ('b', 120)]:
        reply = world.client.put(URL + 'counters/global', headers=world.headers,
                                 json=dict(device_id='d', counter_id=cid * 32, seconds=seconds))
        assert reply.get_json()['counter_ids'] == 1
    assert world.client.get(URL + 'summary', headers=world.headers).get_json()['seconds'] == 720
