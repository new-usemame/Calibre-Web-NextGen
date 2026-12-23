# SPDX-License-Identifier: GPL-3.0-or-later
"""Two people, their smart shelves in a real app.db schema, and the routes that list them."""
import inspect

import flask
from flask_babel import Babel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ANN, BEN = 7, 9


class SmartShelfWorld:
    """Ann owns Apples and Bananas; Ben shares Cherries and keeps Diary private."""

    def __init__(self, monkeypatch):
        from cps import ub, web, magic_shelf
        from cps.api import magicshelves as api

        self.ub = ub
        self._monkeypatch = monkeypatch
        self._modules = (api, web, magic_shelf)
        self._engine = create_engine('sqlite://')
        ub.Base.metadata.create_all(self._engine)
        self.session = sessionmaker(bind=self._engine)()
        self.session.add_all([
            ub.User(id=ANN, name='ann', view_settings={'sidebar': {'order': ['hot']}}),
            ub.User(id=BEN, name='ben', view_settings={}),
            ub.MagicShelf(id=1, user_id=ANN, name='Apples'),
            ub.MagicShelf(id=2, user_id=ANN, name='Bananas'),
            ub.MagicShelf(id=3, user_id=BEN, name='Cherries', is_public=1),
            ub.MagicShelf(id=4, user_id=BEN, name='Diary', is_public=0),
        ])
        self.session.commit()
        monkeypatch.setattr(ub, 'session', self.session)
        app = flask.Flask(__name__)
        app.config.update(TESTING=True, SECRET_KEY='test')
        Babel(app)
        for rule, view, methods in (
                ('/list', api.list_magic_shelves, ['GET']),
                ('/order', api.set_magic_shelf_order, ['POST']),
                ('/delete/<int:shelf_id>', web.delete_magic_shelf, ['POST'])):
            app.add_url_rule(rule, view_func=inspect.unwrap(view), methods=methods)
        self.client = app.test_client()
        self.sign_in(ANN)

    def sign_in(self, user_id):
        user = self.session.get(self.ub.User, user_id)
        for module in self._modules:
            self._monkeypatch.setattr(module, 'current_user', user)
        return user

    def names(self, url='/list'):
        return [shelf['name'] for shelf in self.client.get(url).json['items']]

    def close(self):
        self.session.close()
        self._engine.dispose()
