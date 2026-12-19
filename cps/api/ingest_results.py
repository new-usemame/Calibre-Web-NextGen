# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What became of recently uploaded and dropped files (#2802)."""

from flask import jsonify

from . import api_v1
from ..services import ingest_results
from ..usermanagement import login_required_if_no_ano


@api_v1.route("/ingest-results")
@login_required_if_no_ano
def ingest_results_list():
    response = jsonify({"items": ingest_results.recent()})
    response.headers["Cache-Control"] = "private, no-store"
    return response
