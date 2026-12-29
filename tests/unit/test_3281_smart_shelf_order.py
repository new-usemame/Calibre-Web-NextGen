# SPDX-License-Identifier: GPL-3.0-or-later
"""#3281: each person's own smart-shelf order, set on the Smart shelves page."""
import pytest
from sqlalchemy.exc import OperationalError

from tests.unit.smart_shelf_world import ANN, BEN, SmartShelfWorld

pytestmark = pytest.mark.unit


@pytest.fixture()
def world(monkeypatch):
    built = SmartShelfWorld(monkeypatch)
    yield built
    built.close()


def _save(world, order):
    return world.client.post('/order', json={'order': order})


def test_one_saved_order_drives_page_and_sidebar_for_that_person_only(world):
    assert world.names() == world.names('/list?manage=1') == ['Apples', 'Bananas', 'Cherries']
    answer = _save(world, [3, 1, 2])
    assert (answer.status_code, answer.json) == (200, {'order': [3, 1, 2], 'order_mode': 'manual'})
    world.session.expire_all()
    assert world.names() == world.names('/list?manage=1') == ['Cherries', 'Apples', 'Bananas']
    # The rest of the preferences in the same column survive.
    assert world.session.get(world.ub.User, ANN).view_settings['sidebar'] == {'order': ['hot']}
    world.sign_in(BEN)
    assert world.names() == ['Cherries', 'Diary']


def test_new_and_newly_shared_shelves_go_last_and_unshared_ones_vanish(world):
    _save(world, [3, 2, 1])
    world.session.add(world.ub.MagicShelf(id=5, user_id=ANN, name='Aardvarks'))
    world.session.get(world.ub.MagicShelf, 4).is_public = 1
    world.session.commit()
    assert world.names() == ['Cherries', 'Bananas', 'Apples', 'Diary', 'Aardvarks']
    world.session.get(world.ub.MagicShelf, 3).is_public = 0
    world.session.commit()
    assert world.names() == ['Bananas', 'Apples', 'Diary', 'Aardvarks']


def test_a_deleted_shelf_does_not_leave_its_place_to_the_next_one_made(world):
    """SQLite reuses the highest id, for the owner and for everyone it was shared with."""
    world.session.add(world.ub.MagicShelf(id=5, user_id=ANN, name='Elder', is_public=1))
    world.session.commit()
    _save(world, [5, 2, 1, 3])
    world.sign_in(BEN)
    _save(world, [5, 4, 3])
    world.sign_in(ANN)
    assert world.client.post('/delete/5').json == {'success': True}
    reborn = world.ub.MagicShelf(user_id=ANN, name='Fresh', is_public=1)
    world.session.add(reborn)
    world.session.commit()
    assert reborn.id == 5
    assert world.names() == ['Bananas', 'Apples', 'Cherries', 'Fresh']
    world.sign_in(BEN)
    assert world.names() == ['Diary', 'Cherries', 'Fresh']


def test_deleting_an_account_frees_its_shelves_places_in_other_peoples_order(world):
    from cps import user_account_data
    world.session.add(world.ub.MagicShelf(id=5, user_id=BEN, name='Shared', is_public=1))
    world.session.commit()
    _save(world, [5, 2, 3, 1])
    user_account_data.purge_user_account(BEN, session=world.session)
    world.session.commit()
    assert world.session.get(world.ub.User, ANN).view_settings['magic_shelves']['order'] == [2, 1]


def test_somebody_elses_private_shelf_answers_exactly_like_one_that_never_existed(world):
    private, missing = _save(world, [4, 2, 1]), _save(world, [999, 2, 1])
    assert private.status_code == missing.status_code == 200
    assert private.json == missing.json == {'order': [2, 1, 3], 'order_mode': 'manual'}
    assert world.session.get(world.ub.User, ANN).view_settings['magic_shelves']['order'] == [2, 1, 3]


def test_null_goes_back_to_a_to_z(world):
    _save(world, [3, 2, 1])
    assert _save(world, None).json == {'order': [1, 2, 3], 'order_mode': 'name_asc'}
    assert world.names() == ['Apples', 'Bananas', 'Cherries']


@pytest.mark.parametrize('body', [None, [], {}, {'order': '3,1'}, {'order': ['3']}, {'order': [True]},
                                  {'order': {'3': 1}}])
def test_malformed_orders_are_refused_and_change_nothing(world, body):
    _save(world, [3, 1, 2])
    assert world.client.post('/order', json=body).status_code == 400
    assert world.names() == ['Cherries', 'Apples', 'Bananas']


def test_a_guest_cannot_set_the_order_every_guest_would_see(world):
    from cps import constants
    guest = world.ub.User(id=2, name='Guest', role=constants.ROLE_ANONYMOUS, view_settings={})
    world.session.add(guest)
    world.session.commit()
    world.sign_in(2)
    assert _save(world, [3]).status_code == 401
    assert world.session.get(world.ub.User, 2).view_settings == {}


def test_a_save_that_does_not_land_says_so_and_keeps_the_old_order(world, monkeypatch):
    _save(world, [3, 1, 2])
    with monkeypatch.context() as patch:
        def locked():
            raise OperationalError('UPDATE user', {}, Exception('database is locked'))
        patch.setattr(world.session, 'commit', locked)
        assert _save(world, [2, 1, 3]).status_code == 500
    assert world.names() == ['Cherries', 'Apples', 'Bananas']


def test_the_other_pickers_follow_a_chosen_order_and_are_unchanged_without_one(world):
    from cps.services import device_book_scope, discover_source
    ann = world.sign_in(ANN)
    # Today's e-reader list compares case, so 'aubergines' is last there.
    world.session.add(world.ub.MagicShelf(id=5, user_id=ANN, name='aubergines'))
    world.session.commit()

    def pickers():
        ereader = device_book_scope.choices(ann, world.session)['magic_shelves']
        discover = [s for s in discover_source.settings_payload(ann)['sources'] if s['kind'] == 'smart']
        return [s['name'] for s in ereader], [s['name'] for s in discover]

    assert pickers() == (['Apples', 'Bananas', 'aubergines'],
                         ['Apples', 'aubergines', 'Bananas', 'Cherries'])
    _save(world, [3, 2, 5, 1])
    assert pickers() == (['Bananas', 'aubergines', 'Apples'],
                         ['Cherries', 'Bananas', 'aubergines', 'Apples'])
