# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings described on the server and drawn by one page of the new UI (#584).

A page is a list of sections, each with fields made by :class:`Fields`. What the
page sends back is checked against the same description by ``changed_values``.
"""
from flask import request
from flask_babel import gettext as _

from .admin import _err


class Fields:
    """Makes the fields; ``read(key)`` gives the stored value of a setting.

    Besides what each kind needs, a field can have ``when`` (shown only while
    other settings have these values), ``locked`` (why it can't be changed here)
    and ``restart`` (saving it restarts the server).
    """

    def __init__(self, read):
        self._read = read

    def _field(self, kind, key, label, help_text, more):
        value = more.pop("value") if "value" in more else self._read(key)
        label = label.rstrip(" :\u00a0\u202f\uff1a")  # the classic page writes "Batch Size:"
        return {"key": key, "type": kind, "label": label, "help": help_text, "value": value, **more}

    def switch(self, key, label, help_text="", **more):
        field = self._field("bool", key, label, help_text, more)
        field["value"] = bool(field["value"])
        return field

    def text(self, key, label, help_text="", **more):
        """A line of text, or with ``rows`` several. ``suggest="tags"`` offers the
        library's tags, ``maxlength`` allows more or less than 4096 characters, and
        ``details`` is a text to open: a title and lines of [text, example]."""
        field = self._field("text", key, label, help_text, more)
        field["value"] = field["value"] or ""
        return field

    def number(self, key, label, low, high, help_text="", **more):
        """A whole number, or with ``step`` one with decimals."""
        return self._field("number", key, label, help_text, {"min": low, "max": high, "step": 1, **more})

    def choice(self, key, label, options, help_text="", **more):
        field = self._field("choice", key, label, help_text, {"options": _options(options), **more})
        field["value"] = str(field["value"])
        return field

    def several(self, key, label, options, help_text="", **more):
        """Any of the options; with ``required`` at least one."""
        return self._field("several", key, label, help_text, {"options": _options(options), **more})

    def ranking(self, key, label, options, help_text="", **more):
        """All options in an order: a list of [option, on]. ``switchable`` ones can be off."""
        return self._field("ranking", key, label, help_text, {"options": _options(options), **more})

    def links(self, key, label, help_text="", **more):
        """A list of names with an address."""
        return self._field("links", key, label, help_text, more)

    def secret(self, key, label, help_text="", **more):
        """Never sent back, only whether there is one."""
        field = self._field("secret", key, label, help_text, {"removable": True, **more})
        field["is_set"] = bool(field.pop("value"))
        return field


def _options(options):
    return [{"value": str(value), "label": text} for value, text in options]


def _checked(field, value):
    """The value if the field can have it, otherwise ValueError or TypeError."""
    kind = field["type"]
    if kind == "secret" and value is None and field["removable"]:
        return None
    if kind == "bool":
        if isinstance(value, bool):
            return value
        raise ValueError
    if kind == "number":
        if isinstance(value, bool) or not field["min"] <= value <= field["max"]:
            raise ValueError
        if field["step"] == 1 and int(value) != value:
            raise ValueError
        return int(value) if field["step"] == 1 else float(value)
    allowed = {option["value"] for option in field.get("options", ())}
    if kind == "several":
        chosen = set(value)
        if not isinstance(value, list) or chosen - allowed or (field.get("required") and not chosen):
            raise ValueError
        return [option["value"] for option in field["options"] if option["value"] in chosen]
    if kind == "ranking":
        order = [(option, on) for option, on in value]
        if len(order) != len(allowed) or {option for option, _on in order} != allowed:
            raise ValueError
        if not all(isinstance(on, bool) and (on or field.get("switchable")) for _option, on in order):
            raise ValueError
        return order
    if kind == "links":
        return [{"name": str(link["name"]), "url": str(link["url"])} for link in value]
    if not isinstance(value, str) or len(value) > field.get("maxlength", 4096) or (kind == "choice" and value not in allowed):
        raise ValueError
    if field.get("required") and not value.strip():
        raise ValueError
    return value


def changed_values(sections):
    """``(changes, None)`` for the values this request sends, or ``(None, error)``."""
    values = (request.get_json(silent=True) or {}).get("values")
    if not isinstance(values, dict) or not values:
        return None, _err("invalid_request", _("Nothing to save"), 400)
    fields = {field["key"]: field for section in sections for field in section["fields"]}
    changes = {}
    for key, value in values.items():
        field = fields.get(key)
        if field is None or field.get("locked"):
            return None, _err("invalid_request", _("This setting can't be changed here: %(name)s", name=key), 400)
        try:
            changes[key] = _checked(field, value)
        except (KeyError, TypeError, ValueError):
            return None, _err("invalid_value", _("Check the value of “%(name)s”", name=field["label"]), 400)
    return changes, None
