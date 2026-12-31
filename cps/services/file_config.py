# SPDX-License-Identifier: GPL-3.0-or-later
"""Mounted YAML or JSON settings."""
from pathlib import Path
import re

import yaml

from ..config_sql import _read_secret_file


def read_file(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def read_secret(path):
    return _read_secret_file(path) if isinstance(path, str) and Path(path).is_file() else ""


def field_name(key):
    # Never interpolate a YAML value, URL, parser message or exception.
    return key if isinstance(key, str) and re.fullmatch('[a-zA-Z_][a-zA-Z_0-9-]{0,63}', key) else 'field'
