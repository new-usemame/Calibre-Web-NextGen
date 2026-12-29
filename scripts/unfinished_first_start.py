# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""Move aside an app.db whose first start was interrupted, so setup runs again.

Setup creates the accounts first and the settings last. Stopped in between (a
restart, a kill, a full disk) it leaves an app.db without settings; every later
start then saw a file, skipped setup and gave up on "no such table: settings".

Only a database nobody can have used counts: no settings row, without which the
app never runs, and no account besides the two setup makes. Anything else, or a
file that can't be read, is left exactly as it is. The file is renamed, not
deleted.
"""

import os
import sqlite3
import sys
import time
from pathlib import Path


def is_unfinished(path):
    # rw, so that SQLite can roll back what the interruption left half-written.
    con = sqlite3.connect(Path(path).absolute().as_uri() + "?mode=rw", uri=True, timeout=30)
    try:
        tables = {name for (name,) in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}

        def rows(table):
            return con.execute('SELECT count(*) FROM "%s"' % table).fetchone()[0] \
                if table in tables else 0
        return rows("settings") == 0 and rows("user") <= 2 and rows("shelf") == 0
    finally:
        con.close()


def set_aside(path):
    """The new name of an unfinished app.db, or ``None`` when it stays."""
    if not os.path.isfile(path):
        return None
    try:
        if not is_unfinished(path):
            return None
    except sqlite3.Error as error:
        print(f"[cwa-init] Could not check {path}: {error}", flush=True)
        return None
    kept = "%s.unfinished-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
    # The main file last: until it is gone the next start tries this again.
    for suffix in ("-wal", "-shm", "-journal", ""):
        if os.path.exists(path + suffix):
            os.replace(path + suffix, kept + suffix)
    print(f"[cwa-init] The first start was interrupted before setup finished. "
          f"Moved the incomplete app.db to {kept} and setting up again.", flush=True)
    return kept


if __name__ == "__main__":
    set_aside(sys.argv[1])
