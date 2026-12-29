"""The SPA needs a scan outcome independent of the classic translated message."""
from types import SimpleNamespace

import pytest


@pytest.mark.unit
@pytest.mark.parametrize("code, outcome", [(0, "success"), (2, "busy"), (1, "error")])
def test_refresh_outcome_and_classic_message(monkeypatch, code, outcome):
    from cps import app, cwa_functions as cwa

    monkeypatch.setattr(cwa.subprocess, "run", lambda cmd: SimpleNamespace(returncode=code))
    monkeypatch.setattr(cwa, "get_ingest_dir", lambda: "ingest")
    monkeypatch.setattr(cwa, "_l", lambda text: "Translated message")
    monkeypatch.setitem(app.config, "library_refresh_messages", [])
    with app.test_request_context():
        cwa.refresh_library(app)
        assert cwa.get_library_refresh_messages.__wrapped__().get_json() == {
            "messages": ["Translated message"], "status": outcome,
        }
        assert cwa.get_library_refresh_messages.__wrapped__().get_json() == {"messages": [], "status": None}
