# SPDX-License-Identifier: GPL-3.0-or-later
import pytest

from tests.unit.test_share_place_device_setting import (
    OWNER, STRANGER, _device, engine, reread, session,
)

pytestmark = pytest.mark.unit
BOARD = "/api/admin/devices/"


@pytest.fixture(scope="module")
def board_app(babel_request_app):
    from cps import annotations
    babel_request_app.register_blueprint(annotations.annotations_bp)
    return babel_request_app


@pytest.fixture
def client(board_app, session, monkeypatch):
    from cps import admin, ub
    monkeypatch.setattr(ub, "session", session)
    monkeypatch.setattr(ub, "session_commit", session.commit)
    monkeypatch.setattr(admin, "current_user", ub.User(id=99, role=1))
    return board_app.test_client()


def test_admin_queues_kobo_sync_and_withdraws_it(client, session, reread, monkeypatch):
    from cps import ub
    monkeypatch.setenv("CWNG_SHARE_PLACE_GATES", "1")
    device = _device(session)
    session.add(ub.KoboReadingState(user_id=OWNER, book_id=42,
                                    current_bookmark=ub.KoboBookmark(progress_percent=35)))
    session.commit()
    nudges = session.query(ub.KoboSharePlaceNudge).filter_by(device_id=device.id, book_id=42)
    for value in (True, False):
        assert client.patch(BOARD + device.public_id, json={"share_place": value}).status_code == 200
        saved = reread(device.public_id)
        assert saved.share_place is value and saved.share_place_enabled_at
        assert nudges.count() == int(value)


def test_bulk_requires_one_owner_and_skips_always_shared(client, session, reread):
    devices = [_device(session), _device(session, kind="webreader"),
               _device(session, kind="koreader"), _device(session, user_id=STRANGER)]
    url = BOARD + "share-place"
    assert client.post(url, json={"share_place": True}).status_code == 400
    for value in (True, False):
        assert client.post(url, json={"user_id": OWNER, "share_place": value}).status_code == 200
        assert [reread(d.public_id).share_place for d in devices] == [value, value, False, False]


def test_regular_user_cannot_change_devices(client, session):
    from cps import admin
    admin.current_user.role = 0
    body = {"user_id": OWNER, "share_place": True}
    assert client.patch(BOARD + _device(session).public_id, json=body).status_code == 403
    assert client.post(BOARD + "share-place", json=body).status_code == 403
