# SPDX-License-Identifier: GPL-3.0-or-later
"""#2728: recent ingest results, counted without filenames or detail."""

import json
import re
import sqlite3
from pathlib import Path

import pytest

from cps import support_pack_state as state

ROOT = Path(__file__).resolve().parents[2]


def _database(tmp_path, rows):
    schema = (ROOT / "scripts" / "cwa_schema.sql").read_text(encoding="utf-8")
    table = re.search(r"CREATE TABLE IF NOT EXISTS cwa_ingest_results\(.*?\);", schema, re.DOTALL).group(0)
    path = tmp_path / "cwa.db"
    conn = sqlite3.connect(path)
    conn.execute(table)
    conn.executemany(
        "INSERT INTO cwa_ingest_results(timestamp, ingest_path, filename, result, detail) "
        "VALUES (?, '/ingest/Private.epub', 'Private.epub', ?, 'Private detail')", rows)
    conn.commit()
    conn.close()
    return str(path)


@pytest.mark.unit
def test_counts_and_newest_failure(tmp_path):
    path = _database(tmp_path, [
        ("2026-12-01T01:00:00Z", "failed"), ("2026-12-02T01:00:00Z", "failed"),
        ("2026-12-03T01:00:00Z", "imported"), ("2026-12-04T01:00:00Z", "Private result"),
    ])
    out = state._ingest_results(path)
    assert out["by_result"] == {
        "failed": {"count": 2, "newest_utc": "2026-12-02T01:00:00Z"},
        "imported": {"count": 1},
        "other": {"count": 1},
    }
    assert "Private" not in json.dumps(out)


@pytest.mark.unit
def test_every_importer_result_keeps_its_name(tmp_path):
    from scripts.ingest_results import RESULTS

    path = _database(tmp_path, [("2026-12-01T01:00:00Z", result) for result in sorted(RESULTS)])
    assert set(state._ingest_results(path)["by_result"]) == set(RESULTS)


@pytest.mark.unit
def test_database_without_the_table(tmp_path):
    path = tmp_path / "cwa.db"
    sqlite3.connect(path).close()
    path.write_bytes(b"")
    assert state._ingest_results(str(path)) == {"exists": False}
