# Calibre-Web-NextGen
# Copyright (C) 2026 Calibre-Web-NextGen contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""What people do in the app, as the Statistics page counts it.

Both interfaces record through here, so an action counts the same in each.
Counting never gets in the way of what is counted: a failure is logged only.
"""

import json

from .. import logger

log = logger.create()

SAME_SEARCH_MINUTES = 10


def _record(**event):
    try:
        from ..cwa_db_loader import load_cwa_db

        load_cwa_db().CWA_DB().log_activity(**event)
    except Exception as error:
        log.debug("Could not record %s: %s", event.get("event_type"), error)


def record_failed_login(username, address, method):
    _record(user_id=None, user_name="Anonymous", event_type="LOGIN_FAILED",
            extra_data=json.dumps({"username_attempted": username, "ip": address, "method": method}))


def record_read(user, book_id, title, book_format, source="direct"):
    _record(user_id=int(user.id), user_name=user.name, event_type="READ", item_id=book_id, item_title=title,
            extra_data=json.dumps({"format": str(book_format or "unknown")[:12].upper(), "source": source}))


def record_search(user, term):
    """Turning pages, a filter or coming back to the tab asks for the same search again: counted once."""
    term = (term or "").strip()[:100]
    if not term:
        return
    try:
        from ..cwa_db_loader import load_cwa_db

        database = load_cwa_db().CWA_DB()
        if not database.searched_recently(int(user.id), term, SAME_SEARCH_MINUTES):
            database.log_activity(user_id=int(user.id), user_name=user.name, event_type="SEARCH", extra_data=term)
    except Exception as error:
        log.debug("Could not record SEARCH: %s", error)
