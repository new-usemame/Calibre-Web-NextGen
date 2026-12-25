# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Look up a word while reading (#325)."""
from flask import jsonify, request

from . import api_v1
from .reader import _err
from .. import logger
from ..services import dictionary
from ..usermanagement import login_required_if_no_ano

log = logger.create()


@api_v1.route("/dictionary")
@login_required_if_no_ano
def look_up_word():
    word = request.args.get("word", "")
    if not dictionary.clean(word):
        return _err("invalid_request", "A word is required", 400)
    try:
        return jsonify(dictionary.look_up(word, request.args.get("language", "")))
    except dictionary.DictionaryUnavailable as error:
        log.warning("Wiktionary did not answer: %s", error)
        return _err("dictionary_unavailable", "The dictionary did not answer", 502)
