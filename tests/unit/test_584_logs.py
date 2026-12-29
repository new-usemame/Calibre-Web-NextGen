"""The Logs page of the new UI: what goes into a bug report is public."""
import pytest

from cps import debug_info
from cps.api import admin_logs


@pytest.mark.unit
def test_a_bug_report_has_no_names_or_addresses_in_it(monkeypatch):
    line = "[2026-12-25 10:00:00,000] ERROR {cps.web:1} Login failed for margaret (m@example.org) from 203.0.113.7"
    monkeypatch.setattr(debug_info, "_known_usernames", lambda: ["margaret"])
    cleaned = debug_info.clean_log_text(line)
    assert "Login failed" in cleaned
    assert not any(private in cleaned for private in ("margaret", "example.org", "203.0.113.7"))

    # Without the list of accounts their names would stay in: then there is no text at all.
    monkeypatch.setattr(debug_info, "_known_usernames", lambda: None)
    assert debug_info.clean_log_text(line) is None


@pytest.mark.unit
def test_entries_go_back_into_the_rotated_file_and_keep_tracebacks_whole(tmp_path):
    log = tmp_path / "calibre-web.log"
    (tmp_path / "calibre-web.log.1").write_text("[t1]  INFO {a:1} one\n[t2] ERROR {b:2} failed: Traceback\n", "utf-8")
    log.write_text('  File "x.py", line 3\nKeyError: 1\n[t3]  WARN {c:3} three\n', "utf-8")
    entries = admin_logs._entries(admin_logs._tail(str(log)))
    assert [(entry["time"], entry["level"]) for entry in entries] == [("t1", "INFO"), ("t2", "ERROR"), ("t3", "WARN")]
    assert entries[1]["text"].endswith("KeyError: 1")
