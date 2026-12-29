"""The new Display page sends only what changed through the classic form, which
clears every box it doesn't find. Whatever it would clear has to go along."""
from types import SimpleNamespace

import pytest

from cps import constants
from cps.api import admin_display


@pytest.mark.unit
def test_a_change_takes_along_what_the_classic_form_would_clear(monkeypatch):
    offered, gone = constants.SIDEBAR_AUTHOR, constants.SIDEBAR_SERIES
    monkeypatch.setattr(admin_display, "config", SimpleNamespace(config_default_show=offered | gone))
    monkeypatch.setattr(admin_display, "sidebar_entries", lambda: [(offered, "Authors"), (constants.DETAIL_RANDOM, "Random")])
    now = {"config_books_per_page": 30, "default_roles": ["viewer_role"], "default_sidebar": [str(offered)],
           "config_sortable_custom_columns": ["3", "5"], "config_author_sort_as_written": True,
           "config_ignore_file_sort": False, "config_custom_css": "x"}

    form = admin_display._as_form({"config_books_per_page": 30}, now)
    assert form.to_dict(flat=False) == {
        "config_books_per_page": ["30"], "viewer_role": ["on"], "show_%d" % offered: ["on"],
        "show_%d" % gone: ["on"], "config_sortable_custom_columns": ["3", "5"]}

    # Two boxes of one card: turning one off must not lose the other.
    form = admin_display._as_form({"config_ignore_file_sort": False}, now)
    assert (form["sort_settings_present"], form["config_author_sort_as_written"]) == ("1", "on")
    assert "config_ignore_file_sort" not in form
