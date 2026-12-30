# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import os
import threading
import time

from . import db, ub, logger
from .cw_login import current_user
from flask_babel import lazy_gettext as N_
from sqlalchemy import and_, or_
from sqlalchemy.exc import SQLAlchemyError
from datetime import datetime, timedelta, timezone

log = logger.create()

MAGIC_SHELF_ORDER_MODES = {
    'manual',
    'name_asc',
    'name_desc',
    'book_count_desc',
    'book_count_asc',
    'created_desc',
    'created_asc',
    'modified_desc',
    'modified_asc',
}

DEFAULT_MAGIC_SHELF_ORDER_MODE = 'name_asc'


def is_magic_shelf_owner(shelf, user):
    """Return whether an authenticated user owns ``shelf``."""
    return bool(user.is_authenticated and shelf.user_id == user.id)


def can_edit_magic_shelf(shelf, user):
    """Classic edit permission: owner or administrator."""
    return bool(user.is_authenticated and (
        is_magic_shelf_owner(shelf, user) or user.role_admin()
    ))


def can_duplicate_magic_shelf(shelf, user):
    """Classic duplicate permission: owner or any viewer of a public shelf."""
    return bool(user.is_authenticated and (
        is_magic_shelf_owner(shelf, user) or shelf.is_public
    ))


def has_magic_shelf_delete_authority(shelf, user):
    """Role/ownership portion of the classic delete decision."""
    return bool(user.is_authenticated
                and (is_magic_shelf_owner(shelf, user)
                     or (shelf.is_public == 1 and user.role_edit_shelfs())))


def can_delete_magic_shelf(shelf, user):
    """Classic delete permission, including the system-shelf prohibition."""
    return bool(has_magic_shelf_delete_authority(shelf, user)
                and not getattr(shelf, 'is_system', False))


def can_kobo_sync_magic_shelf(shelf, user):
    """Kobo selects smart shelves by owner, so this action is owner-only."""
    return is_magic_shelf_owner(shelf, user)


# The rule engine and both editors consume this definition.  Keep database
# bindings private; build_rule_schema() strips them before serving JSON.
_TEXT_OPERATORS = (
    'equal', 'not_equal', 'contains', 'not_contains', 'begins_with',
    'not_begins_with', 'ends_with', 'not_ends_with', 'is_empty',
    'is_not_empty',
)
_NUMBER_OPERATORS = (
    'equal', 'not_equal', 'less', 'less_or_equal', 'greater',
    'greater_or_equal', 'between', 'not_between', 'is_empty',
    'is_not_empty',
)
_DATE_OPERATORS = (
    'in_last_days', 'not_in_last_days', 'equal', 'not_equal', 'less',
    'less_or_equal', 'greater', 'greater_or_equal', 'between',
    'not_between', 'is_empty', 'is_not_empty',
)
_ABSOLUTE_DATE_OPERATORS = _DATE_OPERATORS[2:]
_SELECT_OPERATORS = ('equal', 'not_equal')
_OPTIONAL_SELECT_OPERATORS = _SELECT_OPERATORS + ('is_empty', 'is_not_empty')

_NATIVE_RULE_FIELDS = (
    {'id': 'title', 'label': 'Title', 'type': 'string', 'description': 'The book title',
     'operators': _TEXT_OPERATORS, '_binding': (db.Books, 'title')},
    {'id': 'author', 'label': 'Author', 'type': 'string', 'description': 'Author name',
     'operators': _TEXT_OPERATORS, '_binding': (db.Authors, 'name')},
    {'id': 'tag', 'label': 'Tag', 'type': 'string', 'description': 'Book tags/genres', 'multiple': True,
     'operators': _TEXT_OPERATORS, '_binding': (db.Tags, 'name')},
    {'id': 'series', 'label': 'Series', 'type': 'string', 'description': 'Series name',
     'operators': _TEXT_OPERATORS, '_binding': (db.Series, 'name')},
    {'id': 'publisher', 'label': 'Publisher', 'type': 'string', 'description': 'Publisher name',
     'operators': _TEXT_OPERATORS, '_binding': (db.Publishers, 'name')},
    {'id': 'language', 'label': 'Language', 'type': 'string', 'input': 'select',
     'description': 'Book language', 'operators': _SELECT_OPERATORS,
     '_binding': (db.Languages, 'lang_code')},
    {'id': 'format', 'label': 'Format', 'type': 'string', 'input': 'select',
     'description': 'File formats the book has', 'operators': _OPTIONAL_SELECT_OPERATORS,
     '_binding': (db.Data, 'format')},
    {'id': 'rating', 'label': 'Library rating', 'type': 'integer', 'input': 'select',
     'values': {value: value for value in range(1, 11)},
     'description': 'Calibre library rating (1-10)', 'operators': _NUMBER_OPERATORS,
     '_binding': (db.Ratings, 'rating')},
    {'id': 'pubdate', 'label': 'Publication Date', 'type': 'datetime',
     'validation': {'format': 'YYYY-MM-DD'}, 'description': 'Original publication date',
     'operators': _DATE_OPERATORS, '_binding': (db.Books, 'pubdate')},
    {'id': 'timestamp', 'label': 'Date Added', 'type': 'datetime',
     'validation': {'format': 'YYYY-MM-DD'}, 'description': 'When the book was added',
     'operators': _DATE_OPERATORS, '_binding': (db.Books, 'timestamp')},
    {'id': 'last_modified', 'label': 'Last Modified', 'type': 'datetime',
     'validation': {'format': 'YYYY-MM-DD'}, 'description': 'When the book was last modified',
     'operators': _DATE_OPERATORS, '_binding': (db.Books, 'last_modified')},
    {'id': 'has_cover', 'label': 'Has Cover', 'type': 'integer', 'input': 'radio',
     'values': {1: 'Yes', 0: 'No'}, 'description': 'Whether the book has cover art',
     'operators': _SELECT_OPERATORS, '_binding': (db.Books, 'has_cover')},
    {'id': 'series_index', 'label': 'Series Index', 'type': 'double',
     'description': 'Position in series', 'operators': _NUMBER_OPERATORS,
     '_binding': (db.Books, 'series_index')},
    {'id': 'comments', 'label': 'Description', 'type': 'string',
     'description': 'Book description/comments', 'operators': _TEXT_OPERATORS,
     '_binding': (db.Comments, 'text')},
    {'id': 'read_status', 'label': 'Read Status', 'type': 'integer', 'input': 'radio',
     'values': {0: 'Unread', 2: 'Currently Reading', 1: 'Read',
                3: 'Did not finish', 4: 'On hold'},
     'description': 'Book reading status', 'operators': _SELECT_OPERATORS,
     '_binding': ('custom_column', 'read_status')},
    {'id': 'hardcover_id', 'label': 'Has Hardcover ID', 'type': 'integer', 'input': 'radio',
     'values': {1: 'Yes', 0: 'No'}, 'description': 'Whether the book has a Hardcover identifier',
     'operators': _SELECT_OPERATORS, '_binding': ('identifier', 'hardcover-id')},
)

_RULE_OPERATORS = (
    {'type': 'in_last_days', 'label': 'In the past N days', 'nb_inputs': 1,
     'multiple': False, 'apply_to': ['datetime']},
    {'type': 'not_in_last_days', 'label': 'Not in the past N days', 'nb_inputs': 1,
     'multiple': False, 'apply_to': ['datetime']},
    {'type': 'equal', 'label': 'is', 'nb_inputs': 1},
    {'type': 'not_equal', 'label': 'is not', 'nb_inputs': 1},
    {'type': 'less', 'label': 'is before / less than', 'nb_inputs': 1},
    {'type': 'less_or_equal', 'label': 'is on or before / at most', 'nb_inputs': 1},
    {'type': 'greater', 'label': 'is after / greater than', 'nb_inputs': 1},
    {'type': 'greater_or_equal', 'label': 'is on or after / at least', 'nb_inputs': 1},
    {'type': 'between', 'label': 'is between', 'nb_inputs': 2},
    {'type': 'not_between', 'label': 'is not between', 'nb_inputs': 2},
    {'type': 'contains', 'label': 'contains', 'nb_inputs': 1},
    {'type': 'not_contains', 'label': 'does not contain', 'nb_inputs': 1},
    {'type': 'begins_with', 'label': 'begins with', 'nb_inputs': 1},
    {'type': 'not_begins_with', 'label': 'does not begin with', 'nb_inputs': 1},
    {'type': 'ends_with', 'label': 'ends with', 'nb_inputs': 1},
    {'type': 'not_ends_with', 'label': 'does not end with', 'nb_inputs': 1},
    {'type': 'is_empty', 'label': 'is empty', 'nb_inputs': 0},
    {'type': 'is_not_empty', 'label': 'is not empty', 'nb_inputs': 0},
)


def build_rule_schema(languages=None, custom_columns=None, formats=None):
    """Return the single rule-builder contract used by Classic and the SPA."""
    fields = []
    for definition in _NATIVE_RULE_FIELDS:
        field = {key: value for key, value in definition.items() if not key.startswith('_')}
        field['operators'] = list(field['operators'])
        if field['id'] == 'language':
            field['values'] = dict(languages or {})
        elif field['id'] == 'format':
            field['values'] = {name: name for name in formats or ()}
        fields.append(field)

    for column in custom_columns or []:
        datatype = column.get('datatype')
        field = {
            'id': 'custom_column_{}'.format(column['id']),
            'label': column.get('label') or 'Custom column {}'.format(column['id']),
            'description': 'Custom column',
        }
        if column.get('multiple'):
            field['multiple'] = True
        if datatype == 'bool':
            field.update(type='integer', input='radio', values={1: 'Yes', 0: 'No'},
                         operators=list(_SELECT_OPERATORS))
        elif datatype in ('int', 'rating'):
            field.update(type='integer', operators=list(_NUMBER_OPERATORS))
        elif datatype == 'float':
            field.update(type='double', operators=list(_NUMBER_OPERATORS))
        elif datatype == 'datetime':
            field.update(type='datetime', validation={'format': 'YYYY-MM-DD'},
                         operators=list(_ABSOLUTE_DATE_OPERATORS))
        elif datatype == 'enumeration' and column.get('enum_values'):
            values = {value: value for value in column['enum_values']}
            field.update(type='string', input='select', values=values,
                         operators=list(_SELECT_OPERATORS))
        else:
            field.update(type='string', operators=list(_TEXT_OPERATORS))
        fields.append(field)

    return {
        'fields': fields,
        'operators': [dict(operator) for operator in _RULE_OPERATORS],
    }


def get_rule_custom_columns():
    """Load the dynamic Calibre columns available to the rule engine."""
    from . import calibre_db

    try:
        columns = calibre_db.session.query(db.CustomColumns).filter(
            db.CustomColumns.datatype.notin_(db.cc_exceptions),
            db.CustomColumns.mark_for_delete == False,  # noqa: E712
        ).order_by(db.CustomColumns.name).all()
    except Exception:
        log.error("Failed to query custom columns for magic shelf rule builder", exc_info=True)
        return []

    result = []
    for column in columns:
        entry = {'id': column.id, 'label': column.name, 'datatype': column.datatype,
                 'multiple': bool(column.is_multiple)}
        if column.datatype == 'enumeration':
            try:
                entry['enum_values'] = column.get_display_dict().get('enum_values', [])
            except Exception:
                entry['enum_values'] = []
        result.append(entry)
    return result


def get_rule_formats():
    """Return the file formats books in this library have, as Calibre names them."""
    from . import calibre_db

    rows = calibre_db.session.query(db.Data.format).distinct().all()
    return sorted({name.upper() for (name,) in rows if name})


def build_rule_schema_for_locale(locale):
    """Build the request-ready schema, including library-specific choices."""
    from . import calibre_db, isoLanguages
    from flask_babel import gettext

    language_map = {}
    for language in calibre_db.session.query(db.Languages).all():
        try:
            language_map[language.lang_code] = isoLanguages.get_language_name(
                locale, language.lang_code)
        except Exception:
            language_map[language.lang_code] = language.lang_code
    schema = build_rule_schema(language_map, get_rule_custom_columns(), get_rule_formats())
    for field in schema['fields']:
        if field['id'] == 'read_status':
            field['values'] = {key: gettext(label) for key, label in field['values'].items()}
    return schema


def normalize_magic_shelf_order(order_list, available_ids):
    """Normalize a magic shelf order list, appending missing IDs.

    Args:
        order_list: Iterable of shelf IDs (int/str).
        available_ids: Iterable of available shelf IDs (int).

    Returns:
        list[int]: Ordered IDs containing all available IDs exactly once.
    """
    normalized = []
    seen = set()
    available_set = set(available_ids or [])

    for item in order_list or []:
        try:
            shelf_id = int(item)
        except (TypeError, ValueError):
            continue
        if shelf_id in available_set and shelf_id not in seen:
            normalized.append(shelf_id)
            seen.add(shelf_id)

    for shelf_id in available_ids or []:
        if shelf_id not in seen:
            normalized.append(shelf_id)
            seen.add(shelf_id)

    return normalized


def _saved_order_settings(user):
    """The user's ``view_settings['magic_shelves']``, or {} when unset or malformed."""
    view_settings = getattr(user, 'view_settings', None)
    settings = view_settings.get('magic_shelves') if isinstance(view_settings, dict) else None
    return settings if isinstance(settings, dict) else {}


def saved_order_mode(user):
    """How this user orders smart shelves: one of ``MAGIC_SHELF_ORDER_MODES``."""
    mode = _saved_order_settings(user).get('order_mode')
    return (mode if isinstance(mode, str) and mode in MAGIC_SHELF_ORDER_MODES
            else DEFAULT_MAGIC_SHELF_ORDER_MODE)


def sort_for_viewer(shelves, viewer):
    """Put ``shelves`` in the viewer's one saved smart-shelf order, in place.

    Every list of smart shelves in the new UI goes through here (#2824, #3281).
    Unusable saved settings mean A to Z, never a failed list.
    """
    try:
        if saved_order_mode(viewer) in ('book_count_asc', 'book_count_desc'):
            # The count modes sort on shelf.book_count, which the classic
            # sidebar fills in before sorting; do the same.
            for shelf in shelves:
                shelf.book_count = cached_book_count_for_magic_shelf(viewer.id, shelf.id)
        sort_magic_shelves_for_user(shelves, viewer)
    except Exception as e:
        log.warning("Failed to sort magic shelves for user %s: %s", viewer.id, e)
        shelves.sort(key=lambda s: (s.name or "").casefold())


def save_order(user, order=None):
    """Set the user's own smart-shelf order. Does not commit.

    ``order`` is a list of shelf ids (manual mode); None goes back to A to Z.
    """
    view_settings = user.view_settings if isinstance(user.view_settings, dict) else {}
    settings = {'order_mode': DEFAULT_MAGIC_SHELF_ORDER_MODE}
    if order is not None:
        settings = {'order_mode': 'manual', 'order': list(order)}
    # A new dict, so SQLAlchemy sees the JSON column change.
    user.view_settings = {**view_settings, 'magic_shelves': settings}


def forget_in_saved_orders(shelf_ids, session=None):
    """Drop deleted shelves from every user's saved order. Does not commit.

    SQLite hands a deleted shelf's id to the next one created, which would
    otherwise turn up in the old shelf's place.
    """
    session = session if session is not None else ub.session
    gone = {str(shelf_id) for shelf_id in shelf_ids}
    if not gone:
        return
    for user in session.query(ub.User).all():
        settings = _saved_order_settings(user)
        order = settings.get('order')
        if not isinstance(order, list):
            continue
        kept = [shelf_id for shelf_id in order if str(shelf_id) not in gone]
        if len(kept) != len(order):
            user.view_settings = {**user.view_settings,
                                  'magic_shelves': {**settings, 'order': kept}}


def sort_magic_shelves_for_user(shelves, user):
    """Sort magic shelves for a user based on view settings."""
    settings = (getattr(user, 'view_settings', None) or {}).get('magic_shelves', {})
    order_mode = settings.get('order_mode', DEFAULT_MAGIC_SHELF_ORDER_MODE)
    if order_mode not in MAGIC_SHELF_ORDER_MODES:
        order_mode = DEFAULT_MAGIC_SHELF_ORDER_MODE

    if order_mode == 'manual':
        available_ids = [s.id for s in shelves]
        order_list = settings.get('order', [])
        normalized = normalize_magic_shelf_order(order_list, available_ids)
        index = {shelf_id: idx for idx, shelf_id in enumerate(normalized)}
        shelves.sort(key=lambda s: index.get(s.id, len(index)))
        return

    if order_mode == 'name_desc':
        shelves.sort(key=lambda s: (s.name or "").casefold(), reverse=True)
        return

    if order_mode == 'book_count_desc':
        shelves.sort(key=lambda s: int(getattr(s, 'book_count', 0) or 0), reverse=True)
        return

    if order_mode == 'book_count_asc':
        shelves.sort(key=lambda s: int(getattr(s, 'book_count', 0) or 0))
        return

    if order_mode == 'created_desc':
        min_date = datetime.min.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.created or min_date, reverse=True)
        return

    if order_mode == 'created_asc':
        max_date = datetime.max.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.created or max_date)
        return

    if order_mode == 'modified_desc':
        min_date = datetime.min.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.last_modified or min_date, reverse=True)
        return

    if order_mode == 'modified_asc':
        max_date = datetime.max.replace(tzinfo=timezone.utc)
        shelves.sort(key=lambda s: s.last_modified or max_date)
        return

    # Default: name ascending
    shelves.sort(key=lambda s: (s.name or "").casefold())


def get_visible_magic_shelves_for_user(user_id):
    """Return visible magic shelves for a given user ID."""
    hidden_items = ub.session.query(
        ub.HiddenMagicShelfTemplate.template_key,
        ub.HiddenMagicShelfTemplate.shelf_id
    ).filter(
        ub.HiddenMagicShelfTemplate.user_id == user_id
    ).all()

    hidden_template_keys = {item.template_key for item in hidden_items if item.template_key}
    hidden_shelf_ids = {item.shelf_id for item in hidden_items if item.shelf_id}

    shelves = ub.session.query(ub.MagicShelf).filter(
        or_(
            ub.MagicShelf.is_public == 1,
            ub.MagicShelf.user_id == user_id
        )
    ).all()

    filtered_shelves = []
    for shelf in shelves:
        if shelf.is_system and shelf.user_id == user_id:
            template_key = None
            for key, template in SYSTEM_SHELF_TEMPLATES.items():
                if template['name'] == shelf.name:
                    template_key = key
                    break

            if template_key is not None and template_key in hidden_template_keys:
                continue

        if shelf.is_public == 1 and shelf.user_id != user_id:
            if shelf.id in hidden_shelf_ids:
                continue

        filtered_shelves.append(shelf)

    return filtered_shelves

# System Magic Shelf Templates
# These are pre-built shelves that can be created for users as examples/templates
SYSTEM_SHELF_TEMPLATES = {
    'recently_added': {
        'name': 'Recently Added',
        # Keep ``name`` as stable English identity in app.db.  ``display_name``
        # is request-local UI copy: persisting the lazy translation would make
        # template matching and migrations depend on the user's locale.
        'display_name': N_('Recently Added'),
        'icon': '⏰',
        'description': 'Books added to your library in the last 30 days',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'timestamp',
                    'field': 'timestamp',
                    'type': 'datetime',
                    'input': 'text',
                    'operator': 'in_last_days',
                    'value': '30'
                }
            ]
        }
    },
    'highly_rated': {
        'name': 'Highly Rated',
        'display_name': N_('Highly Rated'),
        'icon': '⭐',
        'description': 'Books with a rating of 8 or higher',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'rating',
                    'field': 'rating',
                    'type': 'integer',
                    'input': 'select',
                    'operator': 'greater_or_equal',
                    'value': 8
                }
            ]
        }
    },
    # 'no_cover': {
    #     'name': 'Books Without Covers',
    #     'icon': '🗒️',
    #     'description': 'Books that are missing cover images',
    #     'rules': {
    #         'condition': 'AND',
    #         'rules': [
    #             {
    #                 'id': 'has_cover',
    #                 'field': 'has_cover',
    #                 'type': 'boolean',
    #                 'input': 'radio',
    #                 'operator': 'equal',
    #                 'value': 0
    #             }
    #         ]
    #     }
    # },
    'currently_reading': {
        'name': 'Currently Reading',
        'display_name': N_('Currently Reading'),
        'icon': '📖',
        'description': 'Books you are currently reading (synced via KOSync/Kobo)',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': 2  # STATUS_IN_PROGRESS
            }]
        }
    },
    'yet_to_read': {
        'name': 'Yet to Read',
        'display_name': N_('Yet to Read'),
        'icon': '📚',
        'description': 'Books you haven\'t read yet',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': 0  # Just check for unread
            }]
        }
    },
    'did_not_finish': {
        'name': 'Did not finish',
        'display_name': N_('Did not finish'),
        'icon': '⏭️',
        'description': 'Books you chose not to finish',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': ub.ReadBook.STATUS_DID_NOT_FINISH,
            }]
        }
    },
    'on_hold': {
        'name': 'On hold',
        'display_name': N_('On hold'),
        'icon': '⏸️',
        'description': 'Books you have paused for later',
        'rules': {
            'condition': 'AND',
            'rules': [{
                'id': 'read_status',
                'field': 'read_status',
                'type': 'integer',
                'input': 'radio',
                'operator': 'equal',
                'value': ub.ReadBook.STATUS_ON_HOLD,
            }]
        }
    },
    'recent_publications': {
        'name': 'Recent Publications',
        'display_name': N_('Recent Publications'),
        'icon': '🌱',
        'description': 'Books published in the last 2 years',
        'rules': {
            'condition': 'AND',
            'rules': [
                {
                    'id': 'pubdate',
                    'field': 'pubdate',
                    'type': 'datetime',
                    'input': 'text',
                    'operator': 'in_last_days',
                    'value': '730'
                }
            ]
        }
    },
    # 'series_incomplete': {
    #     'name': 'Incomplete Series',
    #     'icon': '📚',
    #     'description': 'Books that are part of a series',
    #     'rules': {
    #         'condition': 'AND',
    #         'rules': [
    #             {
    #                 'id': 'series',
    #                 'field': 'series',
    #                 'type': 'string',
    #                 'input': 'text',
    #                 'operator': 'is_not_empty',
    #                 'value': None
    #             }
    #         ]
    #     }
    # }

}

def system_magic_shelf_template(shelf):
    """Return the template backing a system shelf, or ``None``.

    The schema predates stable template keys on ``MagicShelf`` rows, so the
    canonical English name is still the identity used by migrations and hide
    preferences.  User-created shelves are deliberately excluded even if a
    user chose the same name as a built-in template.
    """
    if not getattr(shelf, 'is_system', False):
        return None
    shelf_name = getattr(shelf, 'name', None)
    return next(
        (template for template in SYSTEM_SHELF_TEMPLATES.values()
         if template['name'] == shelf_name),
        None,
    )


def system_magic_shelf_display_name(shelf):
    """Translate only built-in shelf display text in the active request.

    Returning the raw name for custom/legacy shelves preserves user data and
    safely handles a system row whose old name no longer maps to a template.
    """
    template = system_magic_shelf_template(shelf)
    if template is None:
        return getattr(shelf, 'name', '')
    return str(template['display_name'])

# Mapping from UI field names to database models and columns. It is derived
# from the same definitions served to both rule builders, so adding an engine
# field cannot silently leave one UI behind.
FIELD_MAP = {definition['id']: definition['_binding'] for definition in _NATIVE_RULE_FIELDS}

# Native fields the engine can filter "in the last N days" on: offered by the
# schema and stored directly on Books. Derived from the same definitions, so a
# date field added there is filtered rather than silently dropped.
_RELATIVE_DATE_FIELDS = frozenset(
    definition['id'] for definition in _NATIVE_RULE_FIELDS
    if 'in_last_days' in definition['operators'] and definition['_binding'][0] is db.Books
)

# Mapping from UI operators to SQLAlchemy functions/operators
OPERATOR_MAP = {
    # 'equals': lambda col, val: col == val,  # Not used by QueryBuilder
    'equal': lambda col, val: col == val,
    # 'not_equals': lambda col, val: col != val,  # Not used by QueryBuilder
    'not_equal': lambda col, val: col != val,
    'less': lambda col, val: col < val,
    # 'less_than': lambda col, val: col < val,  # Not used by QueryBuilder
    'less_or_equal': lambda col, val: col <= val,
    # 'less_than_equal_to': lambda col, val: col <= val,  # Not used by QueryBuilder
    'greater': lambda col, val: col > val,
    # 'greater_than': lambda col, val: col > val,  # Not used by QueryBuilder
    'greater_or_equal': lambda col, val: col >= val,
    # 'greater_than_equal_to': lambda col, val: col >= val,  # Not used by QueryBuilder
    'between': lambda col, val: col.between(*val) if isinstance(val, (list, tuple)) and len(val) == 2 else None,
    'not_between': lambda col, val: ~col.between(*val) if isinstance(val, (list, tuple)) and len(val) == 2 else None,
    'contains': lambda col, val: col.ilike(f'%{val}%') if val is not None else None,
    'not_contains': lambda col, val: ~col.ilike(f'%{val}%') if val is not None else None,
    'begins_with': lambda col, val: col.ilike(f'{val}%') if val is not None else None,
    'not_begins_with': lambda col, val: ~col.ilike(f'{val}%') if val is not None else None,
    'starts_with': lambda col, val: col.ilike(f'{val}%') if val is not None else None,  # QueryBuilder emits 'begins_with', but keep for legacy
    'ends_with': lambda col, val: col.ilike(f'%{val}') if val is not None else None,
    'not_ends_with': lambda col, val: ~col.ilike(f'%{val}') if val is not None else None,
    'is_empty': lambda col, val: col is None,
    'is_not_empty': lambda col, val: col is not None,
    'is_null': lambda col, val: col is None,
    'is_not_null': lambda col, val: col is not None,
    'in': lambda col, val: col.in_(val if isinstance(val, list) else [val]),
    'not_in': lambda col, val: ~col.in_(val if isinstance(val, list) else [val]),
}

RELATIONSHIP_MAP = {
    'author': 'authors',
    'tag': 'tags',
    'series': 'series',
    'publisher': 'publishers',
    'rating': 'ratings',
    'language': 'languages',
    'format': 'data',
    'comments': 'comments',  # For description field - requires join to Comments table
}

def build_filter_from_rule(rule, user_id=None):
    """Builds a SQLAlchemy filter condition from a single rule."""
    from . import config

    field_name = rule.get('id')
    operator_name = rule.get('operator')
    value = rule.get('value')

    if not all([field_name, operator_name]):
        return None

    # Relative date windows requested in #467. Store the duration, not a
    # frozen date, so the shelf keeps moving without an edit or migration.
    if operator_name in ('in_last_days', 'not_in_last_days'):
        if field_name not in _RELATIVE_DATE_FIELDS:
            return None
        if isinstance(value, bool):
            return None
        try:
            days = int(value)
        except (TypeError, ValueError):
            return None
        if days <= 0 or days > 36500:
            return None
        column = getattr(db.Books, FIELD_MAP[field_name][1])
        threshold = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
        condition = column >= threshold
        return ~condition if operator_name == 'not_in_last_days' else condition

    # Handle dynamic custom column fields (id: 'custom_column_<N>')
    if field_name and field_name.startswith('custom_column_'):
        try:
            cc_id = int(field_name[len('custom_column_'):])
        except ValueError:
            return None

        if cc_id not in db.cc_classes:
            log.warning(f"Custom column {cc_id} not found in cc_classes")
            return None

        cc_rel_name = f'custom_column_{cc_id}'
        if not hasattr(db.Books, cc_rel_name):
            log.warning(f"Books model has no relationship '{cc_rel_name}'")
            return None

        cc_class = db.cc_classes[cc_id]
        column = cc_class.value
        rel = getattr(db.Books, cc_rel_name)

        # Coerce value to match the column's Python type before filtering
        from . import calibre_db
        cc_col = calibre_db.session.get(db.CustomColumns, cc_id)
        if cc_col:
            if cc_col.datatype == 'bool' and value is not None:
                try:
                    value = bool(int(value))
                except (ValueError, TypeError):
                    pass
            elif cc_col.datatype == 'datetime':
                if isinstance(value, str):
                    try:
                        value = datetime.strptime(value, '%Y-%m-%d')
                    except ValueError:
                        log.warning(f"Invalid date value '{value}' for custom column {cc_id}")
                        return None
                elif isinstance(value, list):
                    parsed = []
                    for v in value:
                        try:
                            parsed.append(datetime.strptime(v, '%Y-%m-%d'))
                        except (ValueError, TypeError):
                            log.warning(f"Invalid date value '{v}' for custom column {cc_id}")
                            return None
                    value = parsed
            elif cc_col.datatype == 'enumeration':
                # The empty/not-empty operators carry no value — don't let
                # enum validation reject their None and kill the filter
                # before the operator dispatch below.
                value_free_ops = ('is_empty', 'is_null', 'is_not_empty', 'is_not_null')
                if operator_name not in value_free_ops:
                    try:
                        allowed = set(cc_col.get_display_dict().get('enum_values', []))
                    except Exception:
                        allowed = set()
                    if allowed:
                        values_to_check = value if isinstance(value, list) else [value]
                        for v in values_to_check:
                            if v not in allowed:
                                log.warning(f"Invalid enum value '{v}' for custom column {cc_id}")
                                return None

        negated_ops = {
            'not_equal': 'equal',
            'not_contains': 'contains',
            'not_begins_with': 'begins_with',
            'not_ends_with': 'ends_with',
            'not_in': 'in',
            'not_between': 'between',
        }
        try:
            if operator_name in ('is_empty', 'is_null'):
                return ~rel.any()
            elif operator_name in ('is_not_empty', 'is_not_null'):
                return rel.any()
            elif operator_name in negated_ops:
                base_op = OPERATOR_MAP.get(negated_ops[operator_name])
                if not base_op:
                    return None
                filter_expr = base_op(column, value)
                return ~rel.any(filter_expr) if filter_expr is not None else None
            else:
                operator = OPERATOR_MAP.get(operator_name)
                if not operator:
                    return None
                filter_expr = operator(column, value)
                return rel.any(filter_expr) if filter_expr is not None else None
        except Exception as e:
            log.error(f"Error building filter for custom column {cc_id}: {e}", exc_info=True)
            return None

    field_info = FIELD_MAP.get(field_name)
    if not field_info:
        return None
    
    model, column_name = field_info

    if field_name == 'author' and isinstance(value, str):
        # Calibre stores the comma of "Sanderson, Brandon" as '|'; people type what they see.
        value = value.replace(',', '|')

    # Special handling for hardcover_id identifier
    if model == 'identifier' and column_name == 'hardcover-id':
        # Value is 1 (has hardcover ID) or 0 (doesn't have hardcover ID)
        # Similar to has_cover boolean handling
        try:
            has_hardcover = bool(int(value)) if value is not None else True
        except (ValueError, TypeError):
            has_hardcover = True
        
        hardcover_condition = db.Books.identifiers.any(
            or_(
                db.Identifiers.type == 'hardcover-id',
                db.Identifiers.type == 'hardcover-slug',
                db.Identifiers.type == 'hardcover-edition'
            )
        )
        
        if operator_name == 'equal':
            # Equal to 1 (Yes) = has hardcover ID
            # Equal to 0 (No) = doesn't have hardcover ID
            return hardcover_condition if has_hardcover else ~hardcover_condition
        elif operator_name == 'not_equal':
            # Opposite of equal
            return ~hardcover_condition if has_hardcover else hardcover_condition
        else:
            # For any other operator (shouldn't happen with boolean type), default to equal
            return hardcover_condition if has_hardcover else ~hardcover_condition
    
    # Special handling for read_status custom column
    if model == 'custom_column' and column_name == 'read_status':
        use_custom_column = False
        if config.config_read_column and config.config_read_column != 0:
            if config.config_read_column in db.cc_classes:
                use_custom_column = True
            else:
                log.warning(f"Read status column {config.config_read_column} not found in cc_classes")

        if not use_custom_column:
            if user_id is not None:
                # Fallback to built-in read status
                # Value: 0 = Unread, 1 = Read/Finished, 2 = Currently Reading/In Progress
                try:
                    status_value = int(value)
                except (ValueError, TypeError):
                    return None
                if status_value not in (ub.ReadBook.STATUS_UNREAD,
                                        ub.ReadBook.STATUS_FINISHED,
                                        ub.ReadBook.STATUS_IN_PROGRESS,
                                        ub.ReadBook.STATUS_DID_NOT_FINISH,
                                        ub.ReadBook.STATUS_ON_HOLD):
                    return None

                if status_value == ub.ReadBook.STATUS_UNREAD:
                    # Preserve the historical unread meaning (including
                    # in-progress) while excluding the two explicit paused
                    # states so they do not fall into Yet to Read.
                    matching_books = ub.session.query(ub.ReadBook.book_id).filter(
                        ub.ReadBook.user_id == user_id,
                        ub.ReadBook.read_status.in_((
                            ub.ReadBook.STATUS_FINISHED,
                            ub.ReadBook.STATUS_DID_NOT_FINISH,
                            ub.ReadBook.STATUS_ON_HOLD,
                        )),
                    ).all()
                    matching_book_ids = [rb[0] for rb in matching_books]
                    condition = ~db.Books.id.in_(matching_book_ids)
                else:
                    matching_books = ub.session.query(ub.ReadBook.book_id).filter(
                        ub.ReadBook.user_id == user_id,
                        ub.ReadBook.read_status == status_value
                    ).all()
                    matching_book_ids = [rb[0] for rb in matching_books]
                    condition = db.Books.id.in_(matching_book_ids)

                if operator_name == 'equal':
                    return condition
                elif operator_name == 'not_equal':
                    return ~condition
                else:
                    return None
            else:
                log.debug("Read status column not configured and no user_id provided, skipping read_status filter")
                return None

        read_col_class = db.cc_classes[config.config_read_column]
        column = read_col_class.value

        # Read status custom columns are joined via relationship - get the dynamic relationship name
        cc_relationship = f'custom_column_{config.config_read_column}'
        if not hasattr(db.Books, cc_relationship):
            log.error(f"Books model does not have relationship '{cc_relationship}'")
            return None

        try:
            status_value = int(value)
        except (ValueError, TypeError):
            return None
        if status_value not in (ub.ReadBook.STATUS_UNREAD,
                                ub.ReadBook.STATUS_FINISHED,
                                ub.ReadBook.STATUS_IN_PROGRESS,
                                ub.ReadBook.STATUS_DID_NOT_FINISH,
                                ub.ReadBook.STATUS_ON_HOLD):
            return None

        # "Marked read" in custom-column mode means a truthy column row exists.
        cc_read = getattr(db.Books, cc_relationship).any(column == True)  # noqa: E712

        paused_ids = [row[0] for row in ub.session.query(ub.ReadBook.book_id).filter(
            ub.ReadBook.user_id == user_id,
            ub.ReadBook.read_status.in_((
                ub.ReadBook.STATUS_DID_NOT_FINISH,
                ub.ReadBook.STATUS_ON_HOLD,
            )),
        ).all()] if user_id is not None else []
        if status_value == ub.ReadBook.STATUS_IN_PROGRESS:
            # The in-progress tri-state exists only in ub.ReadBook — KOReader/
            # Kobo sync writes it there regardless of the configured read
            # column, and a boolean column can't represent it. The previous
            # bool(value) coercion collapsed 2 into True, turning "Currently
            # Reading" into "Read" whenever a custom read column was set
            # (fork #634). Marking a book read via the column never clears
            # the ReadBook row, so custom-read books are excluded explicitly.
            if user_id is None:
                log.debug("read_status in-progress rule without user_id, skipping filter")
                return None
            in_progress_ids = [rb.book_id for rb in ub.session.query(ub.ReadBook).filter(
                ub.ReadBook.user_id == user_id,
                ub.ReadBook.read_status == ub.ReadBook.STATUS_IN_PROGRESS
            ).all()]
            condition = and_(db.Books.id.in_(in_progress_ids), ~cc_read)
        elif status_value == ub.ReadBook.STATUS_DID_NOT_FINISH:
            ids = [row[0] for row in ub.session.query(ub.ReadBook.book_id).filter(
                ub.ReadBook.user_id == user_id,
                ub.ReadBook.read_status == ub.ReadBook.STATUS_DID_NOT_FINISH,
            ).all()] if user_id is not None else []
            condition = db.Books.id.in_(ids)
        elif status_value == ub.ReadBook.STATUS_ON_HOLD:
            ids = [row[0] for row in ub.session.query(ub.ReadBook.book_id).filter(
                ub.ReadBook.user_id == user_id,
                ub.ReadBook.read_status == ub.ReadBook.STATUS_ON_HOLD,
            ).all()] if user_id is not None else []
            condition = db.Books.id.in_(ids)
        elif status_value == ub.ReadBook.STATUS_FINISHED:
            condition = and_(cc_read, ~db.Books.id.in_(paused_ids))
        else:
            # Unread: no truthy column row. Books never touched have no row
            # at all, so match on absence-of-read rather than value == False
            # (the old shape hid every never-marked book from "Yet to Read").
            condition = and_(~cc_read, ~db.Books.id.in_(paused_ids))

        if operator_name == 'equal':
            return condition
        elif operator_name == 'not_equal':
            return ~condition
        else:
            return None
    else:
        if not model:
            return None
        column = getattr(model, column_name)
    
    operator = OPERATOR_MAP.get(operator_name)

    if not operator:
        return None

    # Handle relationships using .any()
    relationship_name = RELATIONSHIP_MAP.get(field_name)
    negated_relationship_ops = {
        'not_equal': 'equal',
        'not_contains': 'contains',
        'not_begins_with': 'begins_with',
        'not_ends_with': 'ends_with',
        'not_in': 'in',
        'not_between': 'between',
    }
    try:
        if relationship_name:
            # Special handling for is_empty/is_null on relationships:
            # These check for absence of relationships, not null values in related records
            if operator_name in ['is_empty', 'is_null']:
                return ~getattr(db.Books, relationship_name).any()
            elif operator_name in ['is_not_empty', 'is_not_null']:
                return getattr(db.Books, relationship_name).any()
            elif operator_name in negated_relationship_ops:
                base_operator_name = negated_relationship_ops[operator_name]
                base_operator = OPERATOR_MAP.get(base_operator_name)
                if not base_operator:
                    return None
                filter_expr = base_operator(column, value)
                if filter_expr is None:
                    return None
                return ~getattr(db.Books, relationship_name).any(filter_expr)
            else:
                filter_expr = operator(column, value)
                if filter_expr is None:
                    return None
                return getattr(db.Books, relationship_name).any(filter_expr)
        else:
            filter_expr = operator(column, value)
            return filter_expr
    except Exception as e:
        log.error(f"Error building filter for field '{field_name}', operator '{operator_name}', value '{value}': {str(e)}", exc_info=True)
        return None


def build_query_from_rules(rules_json, user_id=None):
    """
    Recursively builds a SQLAlchemy query filter from a JSON rule structure.
    """
    if not rules_json or not rules_json.get('rules'):
        return None

    condition = rules_json.get('condition', 'AND').upper()
    rules = rules_json.get('rules', [])
    
    filters = []
    for rule in rules:
        # If 'condition' is present, it's a group, recurse
        if 'condition' in rule:
            sub_filter = build_query_from_rules(rule, user_id)
            if sub_filter is not None:
                filters.append(sub_filter)
        # Otherwise, it's a rule
        else:
            rule_filter = build_filter_from_rule(rule, user_id)
            if rule_filter is not None:
                filters.append(rule_filter)

    if not filters:
        return None

    if condition == 'AND':
        return and_(*filters)
    elif condition == 'OR':
        return or_(*filters)
    
    return None


def build_strict_query(rules, user_id=None):
    """The filter for ``rules``, or None unless every one of them is usable.

    ``build_query_from_rules`` skips rules it cannot compile. That is convenient
    for a shelf, but dropping one bad branch can turn a narrow set into a broad
    one, which is wrong for a Discover source and for what fills My Library.
    """
    if not isinstance(rules, dict):
        return None
    condition = rules.get("condition", "AND")
    children = rules.get("rules")
    if (not isinstance(condition, str) or condition.upper() not in {"AND", "OR"}
            or not isinstance(children, list) or not children):
        return None

    filters = []
    for child in children:
        if not isinstance(child, dict):
            return None
        try:
            predicate = (build_strict_query(child, user_id) if "condition" in child
                         else build_filter_from_rule(child, user_id=user_id))
        except Exception:
            log.exception("Could not build a rule")
            return None
        if predicate is None:
            return None
        filters.append(predicate)
    return and_(*filters) if condition.upper() == "AND" else or_(*filters)


def rules_reference_read_status(rules_json):
    """Return True if any rule in the (possibly nested) rule set filters on
    read_status.

    Progress-driven shelves — the system 'Currently Reading' / 'Yet to Read'
    presets and any custom shelf using a read_status rule — are activity-driven,
    not browse-driven. A book the user demonstrably has reading activity on must
    not be hidden from such a shelf purely by the per-user *language* browse
    filter (fork #461). The caller uses this gate to pass
    return_all_languages=True to common_filters for these shelves, skipping ONLY
    the language clause while archived / per-user-hidden / denied-tags /
    restricted-column filters stay enforced. Browse-only custom shelves (no
    read_status rule) keep language filtering.

    build_filter_from_rule keys off rule['id']; the system templates also carry
    'field'. Either spelling counts.
    """
    if not rules_json or not rules_json.get('rules'):
        return False
    for rule in rules_json.get('rules', []):
        if 'condition' in rule:
            if rules_reference_read_status(rule):
                return True
        elif rule.get('id') == 'read_status' or rule.get('field') == 'read_status':
            return True
    return False


def get_book_ids_for_magic_shelf(shelf_id, sort_order=None, sort_param='stored', bypass_cache=False,
                                 raise_on_error=False, sort_join=(), browsing=False):
    """Return ordered book IDs for a magic shelf without loading book objects.

    raise_on_error=True re-raises a DB error instead of masking it as an empty
    result. Callers that feed this into a DESTRUCTIVE decision (the Kobo
    two-way-sync deletion path) need to tell a real "no books" from a failed
    query — a swallowed error looking like "empty" would archive books off the
    device (fork #468). Browse callers keep the default (mask → empty)."""
    try:
        from . import calibre_db
        if calibre_db._desktop_compat:
            bypass_cache = True
        # Cached membership is a Kobo generation ledger, not permission to
        # serve an old result. Re-evaluate the live query before using it:
        # membership, mode, content policy and rule data can change through
        # multiple writers, including external Calibre edits.
        query, magic_shelf = build_book_query_for_magic_shelf(
            shelf_id, sort_order=sort_order, sort_join=sort_join, browsing=browsing
        )
        if browsing and magic_shelf is not None and shows_whole_library(magic_shelf, current_user):
            # The cache is what the Kobo sync compares against. Books outside
            # the reader's library must not get into it.
            bypass_cache = True
        if query is None:
            return [], 0

        all_ids = [book_id for (book_id,) in query.with_entities(db.Books.id).all()]
        total_count = len(all_ids)

        if current_user.is_authenticated and not bypass_cache:
            existing_rows = ub.session.query(ub.MagicShelfCache).filter_by(
                shelf_id=shelf_id,
                user_id=current_user.id,
            ).all()
            # Preserve created_at only when every sort-key row belongs to the
            # same membership generation (fork #468). created_at supplies the
            # Kobo sync's "membership added" timestamp:
            # get_magic_shelf_membership_added_at
            # takes max(created_at) across the user's kobo_sync magic shelves,
            # and the Kobo sync arm re-emits the whole shelf whenever that
            # timestamp advances past the device cursor. If a 30-minute TTL
            # rebuild stamps a fresh created_at even though the books didn't
            # change, every spaced-out sync re-fires the entire shelf as a
            # ChangedEntitlement and the Kobo drops the local copies back to
            # "Download"/"Unread" — except on a back-to-back sync inside the
            # TTL window, which is exactly the reporter's symptom. Comparing
            # as sets across every current row keeps the timestamp tied to
            # membership, not to sort order (browse re-sorts must not re-fire
            # the device). One differing row proves that membership changed;
            # all other rows are then a superseded generation and must be
            # removed so a later oscillation cannot resurrect their timestamp.
            rebuilt_membership = set(all_ids)
            membership_unchanged = bool(existing_rows) and all(
                set(cache_row.book_ids or []) == rebuilt_membership
                for cache_row in existing_rows
            )
            preserved_created_at = max((
                cache_row.created_at
                for cache_row in existing_rows
                if cache_row.created_at is not None
            ), default=None) if membership_unchanged else None
            if membership_unchanged and any(
                row.sort_param == sort_param and row.book_ids == all_ids
                and row.total_count == total_count
                for row in existing_rows
            ):
                # A read/no-op must not write or advance the device watermark.
                return all_ids, total_count
            stale_cache_query = ub.session.query(ub.MagicShelfCache).filter_by(
                shelf_id=shelf_id,
                user_id=current_user.id,
            )
            if membership_unchanged:
                stale_cache_query = stale_cache_query.filter_by(sort_param=sort_param)
            stale_cache_query.delete()
            new_cache = ub.MagicShelfCache(
                shelf_id=shelf_id,
                user_id=current_user.id,
                sort_param=sort_param,
                book_ids=all_ids,
                total_count=total_count,
            )
            if preserved_created_at is not None:
                new_cache.created_at = preserved_created_at
            ub.session.add(new_cache)
            ub.session.commit()
            log.debug(f"Magic shelf {shelf_id} cache updated ({total_count} items)")

        return all_ids, total_count
    except SQLAlchemyError as e:
        log.error(f"Database error retrieving book IDs for magic shelf {shelf_id}: {e}")
        if raise_on_error:
            raise
        return [], 0


def build_book_query_for_magic_shelf(shelf_id, sort_order=None, extra_filter=None, sort_join=(),
                                     browsing=False):
    """Build a Books query for a magic shelf.

    Returns:
        tuple: (query, magic_shelf) or (None, magic_shelf)
    """
    magic_shelf = ub.session.query(ub.MagicShelf).get(shelf_id)
    if not magic_shelf:
        log.warning(f"Magic shelf with ID {shelf_id} not found")
        return None, None

    rules = magic_shelf.rules
    log.debug(
        f"Loading magic shelf '{magic_shelf.name}' (ID: {shelf_id}) with "
        f"{len(rules.get('rules', [])) if rules else 0} rules"
    )
    if not rules or not rules.get('rules'):
        log.debug(f"No rules defined for magic shelf {shelf_id}")
        return None, magic_shelf

    query_filter = build_query_from_rules(rules, user_id=magic_shelf.user_id)
    if query_filter is None:
        log.warning(f"Failed to build query filter for magic shelf {shelf_id}")
        return None, magic_shelf

    cdb = db.CalibreDB(init=True)
    # #461: a book the user has reading progress on must not be hidden from a
    # progress-driven shelf purely by the per-user language browse filter.
    # When the rule set references read_status, bypass ONLY the language clause
    # (return_all_languages=True); archived / hidden / tags / restricted stay.
    bypass_language = (ignores_language_filter(magic_shelf, current_user) if browsing
                       else rules_reference_read_status(rules))
    query = cdb.session.query(db.Books).filter(query_filter).filter(
        cdb.common_filters(
            return_all_languages=bypass_language, extra_filter=extra_filter,
            allow_show_global=browsing and shows_whole_library(magic_shelf, current_user))
    )
    if sort_join:
        query = query.outerjoin(*sort_join)
    # Fork-specific (#38, backport of CWA #1233): outerjoin Series when the
    # sort references Series-derived columns. Without this, ORDER BY
    # series.name produces empty results.
    if sort_order is not None:
        order_list = sort_order if isinstance(sort_order, list) else [sort_order]
        needs_series_join = any(
            'series' in str(getattr(expr, 'element', expr)).lower()
            for expr in order_list
        )
        if needs_series_join:
            query = query.outerjoin(db.books_series_link).outerjoin(db.Series)
        if isinstance(sort_order, list):
            for order_expr in sort_order:
                query = query.order_by(order_expr)
        else:
            query = query.order_by(sort_order)
    return query, magic_shelf

def get_books_for_magic_shelf(shelf_id, page=1, page_size=None, sort_order=None, sort_param='stored', bypass_cache=False,
                              raise_on_error=False, sort_join=(), browsing=False):
    """
    Takes a MagicShelf ID and returns a paginated list of book objects that match its rules.

    raise_on_error=True propagates a DB error instead of masking it as an empty
    result (fork #468 — the Kobo deletion path must not mistake a failed query
    for an empty shelf). Browse callers keep the default.
    
    Args:
        shelf_id: ID of the magic shelf
        page: Page number (1-indexed)
        page_size: Number of books per page (None = all books)
        sort_order: SQLAlchemy order_by expression
        sort_param: String identifier for the sort order (used for cache key)
        bypass_cache: If True, forces a database query and cache update
    
    Returns:
        tuple: (books, total_count)
    """
    try:
        all_ids, total_count = get_book_ids_for_magic_shelf(
            shelf_id,
            sort_order=sort_order,
            sort_param=sort_param,
            bypass_cache=bypass_cache,
            raise_on_error=raise_on_error,
            sort_join=sort_join,
            browsing=browsing,
        )
        
        # Apply pagination to the list of IDs we just fetched
        if page_size is not None and page_size > 0:
            start = (page - 1) * page_size
            page_ids = all_ids[start : start + page_size]
        else:
            page_ids = all_ids

        if not page_ids:
            return [], total_count

        # Fetch objects for the current page
        cdb = db.CalibreDB(init=True)
        books = cdb.session.query(db.Books).filter(db.Books.id.in_(page_ids)).all()
        book_map = {b.id: b for b in books}
        ordered_books = [book_map[bid] for bid in page_ids if bid in book_map]
        
        return ordered_books, total_count
        
    except SQLAlchemyError as e:
        log.error(f"Database error retrieving books for magic shelf {shelf_id}: {e}")
        if raise_on_error:
            raise
        return [], 0
    except Exception as e:
        log.error(f"Unexpected error retrieving books for magic shelf {shelf_id}: {e}")
        if raise_on_error:
            raise
        return [], 0


# Sidebar counts for the classic layout, cached per (user, shelf) on the server.
# They used to live in the session cookie, which changed the cookie whenever a
# count expired; covers are cached with ``Vary: Cookie``, so every library visit
# more than a few minutes after the last one downloaded every cover again (#2386).
BOOK_COUNT_CACHE_SECONDS = 300
_book_count_cache = {}
_book_count_cache_lock = threading.Lock()
# Bumped by every full forget, so a count that was being worked out while the
# library changed is not stored over the forget.
_book_count_generation = 0
_library_signature = None


def shows_whole_library(shelf, viewer):
    """Whether ``viewer`` browses ``shelf`` past the edge of their own library.

    Someone shares a shelf to show what is on it, not the part the other reader
    already has (#2719). It grants nothing new: only readers who may browse the
    global library get it, and their content rules still apply.

    For browsing only. What a shelf sends to an e-reader stays within the
    reader's own library. An account without one already sees every book.
    """
    return bool(shelf.is_public and not viewer.is_anonymous
                and viewer.has_own_library and viewer.role_browse_global())


def ignores_language_filter(shelf, viewer):
    """#461: the language filter must not hide a book the reader is reading.

    On someone else's shelf the reading is the owner's, so it is no reason to
    show this reader a language their account leaves out.
    """
    if not rules_reference_read_status(shelf.rules):
        return False
    return is_magic_shelf_owner(shelf, viewer) or not shows_whole_library(shelf, viewer)


def cached_book_count_for_magic_shelf(user_id, shelf_id, now=None):
    """``get_book_count_for_magic_shelf`` for ``user_id``, reused for a few minutes."""
    now = time.time() if now is None else now
    key = (user_id, shelf_id)
    with _book_count_cache_lock:
        cached = _book_count_cache.get(key)
        generation = _book_count_generation
    if cached and now - cached[1] < BOOK_COUNT_CACHE_SECONDS:
        return cached[0]
    count = get_book_count_for_magic_shelf(shelf_id)
    with _book_count_cache_lock:
        if generation == _book_count_generation:
            _book_count_cache[key] = (count, now)
    return count


def forget_book_counts(shelf_id=None):
    """Drop cached counts for one shelf (every user), or all of them."""
    global _book_count_generation
    with _book_count_cache_lock:
        if shelf_id is None:
            _book_count_cache.clear()
            _book_count_generation += 1
        else:
            for key in [k for k in _book_count_cache if k[1] == shelf_id]:
                del _book_count_cache[key]


def _file_signature(path):
    """What changes when SQLite writes ``path``: its identity, size and mtime,
    plus those of its WAL. None when ``path`` cannot be read."""
    if not path:
        return None
    parts = []
    for candidate in (path, path + "-wal"):
        try:
            st = os.stat(candidate)
        except FileNotFoundError:
            if candidate == path:
                return None
            parts.append(None)
            continue
        except OSError:
            return None
        parts.append((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns))
    return tuple(parts)


def forget_book_counts_if_library_changed(metadata_db_path):
    """Drop every cached count when ``metadata_db_path`` changed on disk since
    the last call (DESKTOP_COMPAT_MODE, where Calibre desktop writes the
    library between requests). Returns True when the counts were dropped.

    Dropping them on every request instead re-ran every shelf's COUNT query on
    every page, cover and API call (#2862). When the file cannot be read there
    is no way to tell, so the counts are dropped as before.
    """
    global _library_signature
    signature = _file_signature(metadata_db_path)
    with _book_count_cache_lock:
        if signature is not None and signature == _library_signature:
            return False
        _library_signature = signature
    forget_book_counts()
    return True


def get_book_count_for_magic_shelf(shelf_id):
    """
    Efficiently gets the total count of books for a magic shelf.
    
    Args:
        shelf_id: ID of the magic shelf
    
    Returns:
        int: Total count of matching books
    """
    try:
        query, __ = build_book_query_for_magic_shelf(shelf_id, browsing=True)
        if query is None:
            return 0
        return query.order_by(None).count()
        
    except Exception as e:
        log.error(f"Error counting books for magic shelf {shelf_id}: {e}")
        return 0


def create_system_magic_shelves(user_id, template_keys=None):
    """
    Create system magic shelves for a user from templates.
    
    Args:
        user_id: ID of the user to create shelves for
        template_keys: List of template keys to create (None = create all)
    
    Returns:
        int: Number of shelves created
    """
    if template_keys is None:
        template_keys = SYSTEM_SHELF_TEMPLATES.keys()
    
    created_count = 0
    
    for key in template_keys:
        if key not in SYSTEM_SHELF_TEMPLATES:
            log.warning(f"Unknown system shelf template: {key}")
            continue
        
        template = SYSTEM_SHELF_TEMPLATES[key]
        
        try:
            # Check if user already has this system shelf
            existing = ub.session.query(ub.MagicShelf).filter(
                ub.MagicShelf.user_id == user_id,
                ub.MagicShelf.name == template['name'],
                ub.MagicShelf.is_system.is_(True)
            ).first()
            
            if existing:
                log.debug(f"User {user_id} already has system shelf '{template['name']}'")
                continue
            
            # Create new system shelf
            new_shelf = ub.MagicShelf(
                user_id=user_id,
                name=template['name'],
                icon=template['icon'],
                rules=template['rules'],
                is_system=True,
                is_public=0
            )
            
            ub.session.add(new_shelf)
            created_count += 1
            log.info(f"Created system magic shelf '{template['name']}' for user {user_id}")
            
        except Exception as e:
            log.error(f"Error creating system shelf '{template.get('name')}' for user {user_id}: {e}")
            ub.session.rollback()
            continue
    
    if created_count > 0:
        try:
            ub.session.commit()
            log.info(f"Successfully created {created_count} system magic shelves for user {user_id}")
        except Exception as e:
            log.error(f"Error committing system shelves for user {user_id}: {e}")
            ub.session.rollback()
            return 0
    
    return created_count


def get_system_shelf_template(template_key):
    """
    Get a system shelf template by key.
    
    Args:
        template_key: Key of the template to retrieve
    
    Returns:
        dict: Template data or None if not found
    """
    return SYSTEM_SHELF_TEMPLATES.get(template_key)


def list_system_shelf_templates():
    """
    Get all available system shelf templates.
    
    Returns:
        dict: All system shelf templates
    """
    return SYSTEM_SHELF_TEMPLATES
