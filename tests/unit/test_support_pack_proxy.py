# SPDX-License-Identifier: GPL-3.0-or-later
"""#2728: state/proxy.json says which proxy headers arrived and were trusted."""

import json

import pytest

from cps import support_pack_state as state
from cps.reverseproxy import ReverseProxied, TrustedProxyPeers, parse_trusted_networks


def _through_proxy(peer, headers, **kwargs):
    seen = {}

    def app(environ, start_response):
        seen.update(environ)
        return []

    middleware = TrustedProxyPeers(ReverseProxied(app), parse_trusted_networks(None))
    middleware({"REMOTE_ADDR": peer, "PATH_INFO": "/", "wsgi.url_scheme": "http", **headers}, None)
    return state.snapshot_proxy(seen, middleware, env={}, **kwargs)


@pytest.mark.unit
@pytest.mark.parametrize("peer,kind,trusted", [("172.18.0.2", "private", True), ("8.8.8.8", "public", False)])
def test_arrived_and_trusted(peer, kind, trusted):
    out = _through_proxy(peer, {"HTTP_X_FORWARDED_PROTO": "https",
                                "HTTP_X_FORWARDED_HOST": "books.example.org"})
    assert out["headers"]["X-Forwarded-Host"] == {"arrived": True, "trusted": trusted}
    assert out["direct_peer"] == {"kind": kind, "trusted": trusted}
    assert out["scheme_seen"] == ("https" if trusted else "http")
    text = json.dumps(out)
    assert "books.example.org" not in text and peer not in text


@pytest.mark.unit
def test_login_header_name_is_not_recorded():
    out = _through_proxy("127.0.0.1", {"HTTP_X_MY_SECRET_USER": "alice"},
                         login_header="X-My-Secret-User")
    assert out["login_header"] == {"enabled": True, "arrived": True}
    assert "alice" not in json.dumps(out) and "Secret" not in json.dumps(out)


@pytest.mark.unit
def test_env_shows_only_fixed_values():
    out = state._proxy_env({"PROXY_HOST": "home.example.org", "PROXY_SCHEME": "https",
                            "TRUSTED_PROXY_COUNT": "2", "TRUSTED_PROXY_NETWORKS": "10.1.2.3/32"})
    assert out == {"PROXY_HOST": "set", "PROXY_SCHEME": "https",
                   "TRUSTED_PROXY_COUNT": "2", "TRUSTED_PROXY_NETWORKS": "set"}
