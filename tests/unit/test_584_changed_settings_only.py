# SPDX-License-Identifier: GPL-3.0-or-later
"""The new UI saves the settings that changed; the classic form sends all it shows (#584)."""
from types import SimpleNamespace

from cps import admin
from cps.config_sql import ConfigSQL


def test_a_checkbox_that_was_not_touched_keeps_its_value(monkeypatch):
    stored = SimpleNamespace(config_uploading=1, config_public_reg=1)
    stored.set_from_dictionary = lambda *args: ConfigSQL.set_from_dictionary(stored, *args)
    monkeypatch.setattr(admin, "config", stored)

    changed = admin._ChangedSettings({"config_uploading": ""})
    admin._config_checkbox_int(changed, "config_uploading")
    admin._config_checkbox_int(changed, "config_public_reg")
    assert (stored.config_uploading, stored.config_public_reg) == (0, 1)

    # In the classic form a box that is missing was cleared.
    admin._config_checkbox_int({"config_uploading": "on"}, "config_public_reg")
    assert stored.config_public_reg == 0
