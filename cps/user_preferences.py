# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Allowlisted per-user UI preferences stored in User.view_settings.

The public names are stable API identifiers; their storage paths stay an
implementation detail. Registering another boolean preference is intentionally
one line here, then a client hook call where the control lives.
"""

NAMED_BOOLEAN_PREFERENCE_PATHS = {
    "show_library_rating": ("preferences", "show_library_rating"),
    "show_personal_rating_and_review": ("preferences", "show_personal_rating_and_review"),
    "share_book_ratings": ("preferences", "share_book_ratings"),
    "discover_hidden": ("preferences", "discover_hidden"),
    "show_hidden_books": ("preferences", "show_hidden_books"),
    "card_actions_hidden": ("preferences", "card_actions_hidden"),
    "reading_tags_hidden": ("preferences", "reading_tags_hidden"),
    "series_on_cards_hidden": ("preferences", "series_on_cards_hidden"),
    "own_rating_in_lists_hidden": ("preferences", "own_rating_in_lists_hidden"),
    "covers_same_size": ("preferences", "covers_same_size"),
    # The original import name helps diagnose filenames on a detail page, but
    # is noisy in previews. Missing means the historical visible behavior.
    "show_original_filename": ("preferences", "show_original_filename"),
    # The classic grid's "Hide shelf badges on covers" toggle already stores
    # this; sharing its path keeps one answer across both UIs (#1254).
    "shelf_badges_hidden": ("cover", "hide_shelf_badges"),
    # Cards stay draggable without the grip; it is for touch and keyboard (#2475).
    "shelf_drag_handles_hidden": ("preferences", "shelf_drag_handles_hidden"),
    # The one message that asks for support was closed (services/support_policy.py).
    "support_ask_closed": ("preferences", "support_ask_closed"),
}


def shows_own_rating(user):
    """Whether book pages offer this account its own rating and review.

    The account's own choice, else what the administrator set for everyone (#3219).
    """
    from . import config

    getter = getattr(user, "get_view_property", None)
    try:
        chosen = getter(*NAMED_BOOLEAN_PREFERENCE_PATHS["show_personal_rating_and_review"]) if getter else None
    except Exception:
        chosen = None
    if type(chosen) is bool:
        return chosen
    return getattr(config, "config_hide_own_ratings", False) is not True


def serialize_named_preferences(user):
    """Return every registered preference as bool or None when never set.

    ``None`` is load-bearing: the SPA uses it to distinguish a new account that
    may need one-time localStorage adoption from an authoritative server-side
    ``False``. Malformed historical data degrades to unset instead of faulting
    /me or being coerced truthy.
    """
    getter = getattr(user, "get_view_property", None)
    result = {}
    for name, (section, prop) in NAMED_BOOLEAN_PREFERENCE_PATHS.items():
        try:
            value = getter(section, prop) if callable(getter) else None
        except Exception:
            value = None
        result[name] = value if type(value) is bool else None
    if result["show_personal_rating_and_review"] is None and not shows_own_rating(user):
        result["show_personal_rating_and_review"] = False
    return result


def set_named_preferences(user, updates):
    """Stage validated preference updates without committing the transaction."""
    setter = getattr(user, "set_view_property", None)
    if not callable(setter):
        raise AttributeError("User preference store is unavailable")
    for name, value in updates.items():
        section, prop = NAMED_BOOLEAN_PREFERENCE_PATHS[name]
        setter(section, prop, value, commit=False)


def set_checkbox_preference_from_form(user, form, name, presence_field):
    """Apply one classic checkbox only when its form explicitly owns it.

    HTML omits an unchecked checkbox, while partial/older form posts may omit
    the setting entirely. The hidden presence field separates those cases.
    Shared Guest state is never written by the profile form.
    """
    if name not in NAMED_BOOLEAN_PREFERENCE_PATHS:
        raise ValueError("Unknown preference: %s" % name)
    if presence_field not in form or getattr(user, "is_anonymous", False):
        return False
    setter = getattr(user, "set_view_property", None)
    if not callable(setter):
        raise AttributeError("User preference store is unavailable")
    section, prop = NAMED_BOOLEAN_PREFERENCE_PATHS[name]
    setter(section, prop, form.get(name) == "on", commit=False)
    return True
