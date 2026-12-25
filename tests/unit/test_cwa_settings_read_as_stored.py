# SPDX-License-Identifier: GPL-3.0-or-later
"""A setting that lists formats is read as a list, any other text as it was typed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))


def test_formats_are_a_list_and_a_schedule_with_a_comma_stays_text(tmp_path, monkeypatch):
    monkeypatch.setenv("CWA_DB_PATH", str(tmp_path))
    from cwa_db import CWA_DB

    db = CWA_DB(verbose=False)
    db.update_cwa_settings({"auto_ingest_ignored_formats": ["kepub"], "auto_convert_ignored_formats": [],
                            "duplicate_scan_cron": "0 3 * * 1,3"})
    settings = db.get_cwa_settings()
    assert "epub" not in settings["auto_ingest_ignored_formats"]
    assert settings["auto_ingest_ignored_formats"] == ["kepub"]
    assert settings["auto_convert_ignored_formats"] == []
    assert settings["duplicate_scan_cron"] == "0 3 * * 1,3"
