# SPDX-License-Identifier: GPL-3.0-or-later
"""#2728: OPDS requests are counted per app family, without the User-Agent."""

import json
from types import SimpleNamespace

import pytest

from cps.support_pack_counters import OpdsCounter, opds_app_family


@pytest.mark.unit
@pytest.mark.parametrize("agent,family", [
    ("KOReader/2026.03 (Kobo) LuaSocket/3.0", "KOReader"),
    ("Mozilla/5.0 (X11; Linux) Thorium/3.0", "Thorium"),
    ("Mozilla/5.0 (Windows NT 10.0)", "web browser"),
    ("MySecretApp/1.0 alice-phone", "other"),
    (None, "other"),
])
def test_family(agent, family):
    assert opds_app_family(agent) == family


@pytest.mark.unit
def test_counts_and_never_keeps_the_agent():
    counter = OpdsCounter()
    assert counter.snapshot()["apps"] == {} and counter.snapshot()["counting_since_utc"]
    for _ in range(3):
        counter.record("MySecretApp/1.0 alice-phone")
    out = counter.snapshot()
    assert out["apps"]["other"]["requests"] == 3 and out["apps"]["other"]["last_request_utc"]
    assert "alice" not in json.dumps(out)


@pytest.mark.unit
def test_opds_blueprint_counts_a_request(monkeypatch):
    from cps import opds
    from cps.support_pack_counters import opds_clients

    def seen():
        return opds_clients.snapshot()["apps"].get("KOReader", {}).get("requests", 0)

    before = seen()
    assert opds.count_opds_client in opds.opds.before_request_funcs[None]
    monkeypatch.setattr(opds, "request", SimpleNamespace(headers={"User-Agent": "KOReader/1"}))
    opds.count_opds_client()
    assert seen() == before + 1
