# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for fork issue #312 — Tier 2: log-line sanitizer.

Even with secrets stripped from `settings.txt`, the log files inside
the debug zip carry their own PII: failed-login attempts include the
remote IP, kosync logs include usernames, and the app logs the full
library / config paths. A non-technical user pasting the zip into a
public issue would expose all of that.

Pin the new contract: `_sanitize_log_line()` is a pure function that
runs over every log line on the way INTO the zip (not over the live
log on disk). It must:

* replace IPv4 + IPv6 addresses with `<ip>`
* replace `/config/...` with `<config>/...`
* replace `/calibre-library/...` with `<library>/...`
* replace `Authorization: Bearer <token>` and Basic auth headers with `<redacted>`
* preserve book titles, error messages, line numbers, timestamps
* be cheap enough to run over a 10 MiB log without measurable user delay
"""

from __future__ import annotations

import pytest


def _sanitizer():
    from cps.debug_info import _sanitize_log_line
    return _sanitize_log_line


@pytest.mark.unit
class TestSanitizerStripsIps:
    def test_ipv4_redacted(self):
        s = _sanitizer()(
            "[2026-05-26 12:00:00] WARN {cps.web:2521} Login failed for user \"alice\" IP-address: 192.168.1.42"
        )
        assert "192.168.1.42" not in s
        assert "<ip>" in s, s

    def test_ipv4_with_port_redacted(self):
        s = _sanitizer()("connection from 192.0.2.36:54321 succeeded")
        assert "192.0.2.36" not in s

    def test_ipv6_redacted(self):
        s = _sanitizer()("Login from 2001:db8::1 failed")
        assert "2001:db8::1" not in s
        assert "<ip>" in s

    def test_ipv4_mapped_ipv6_loopback_preserved(self):
        """`::ffff:127.0.0.1` is the form Flask emits for IPv6-mapped
        IPv4 loopback (see the kosync gate WARNING). Preserve it as
        loopback so admin diagnostics remain useful."""
        s = _sanitizer()("rejecting /kosync/users/auth from ::ffff:127.0.0.1.")
        assert "::ffff:127.0.0.1" in s, (
            f"v4-mapped loopback must survive sanitization: {s!r}"
        )
        assert "<ip>" not in s

    def test_ipv4_mapped_ipv6_public_redacted(self):
        s = _sanitizer()("connection from ::ffff:8.8.8.8 closed")
        assert "8.8.8.8" not in s
        assert "::ffff" not in s, (
            f"public IPv4-mapped IPv6 must be fully redacted, not "
            f"leak the mapping prefix: {s!r}"
        )
        assert "<ip>" in s

    def test_bare_double_colon_preserved(self):
        """`::` alone is not an IPv6 address (it's the wildcard/unspec
        binding, e.g. `Starting server on [::]:8083`). Pattern must
        not redact bare `::` — keeps that startup line readable."""
        s = _sanitizer()("Starting Gevent server on [::]:8083")
        assert "::" in s, (
            f"bare `::` must survive sanitization: {s!r}"
        )

    # Python slice notation `arr[1::2]` is technically indistinguishable
    # from compressed IPv6 `1::2` by regex alone. We accept this false
    # positive — CWNG logs don't contain Python REPL output in
    # production, so the risk is theoretical. The bare `::` case above
    # IS realistic (Flask's "Starting server on [::]:8083") and is
    # preserved.

    def test_localhost_ipv4_preserved(self):
        """127.0.0.1 is not PII — keep it for ops diagnostics."""
        s = _sanitizer()("connecting to 127.0.0.1:8083 (internal)")
        assert "127.0.0.1" in s, "localhost should be preserved as a useful diagnostic value"


@pytest.mark.unit
class TestSanitizerStripsPaths:
    def test_calibre_library_path_redacted(self):
        s = _sanitizer()("Importing /calibre-library/Author/Book/file.epub")
        assert "/calibre-library/" not in s
        assert "<library>/Author/Book/file.epub" in s

    def test_config_dir_path_redacted(self):
        s = _sanitizer()("Opening /config/app.db read-only")
        assert "/config/" not in s
        assert "<config>/app.db" in s

    def test_other_paths_preserved(self):
        """Generic /tmp or /var paths are NOT user-identifying; keep them."""
        s = _sanitizer()("Writing /tmp/scratch.txt for conversion")
        assert "/tmp/scratch.txt" in s


@pytest.mark.unit
class TestSanitizerStripsAuthHeaders:
    def test_bearer_token_redacted(self):
        s = _sanitizer()("upstream call: Authorization: Bearer eyJhbGciOi.thing.sig")
        assert "eyJhbGciOi.thing.sig" not in s
        assert "Bearer <redacted>" in s

    def test_basic_auth_header_redacted(self):
        # base64("user:pass") = dXNlcjpwYXNz — common leak shape
        s = _sanitizer()("auth_header=Basic dXNlcjpwYXNz from device")
        assert "dXNlcjpwYXNz" not in s
        assert "Basic <redacted>" in s


@pytest.mark.unit
class TestSanitizerPreservesUsefulSignal:
    def test_timestamp_preserved(self):
        s = _sanitizer()("[2026-05-26 12:00:00] INFO {cps.kobo:850} hello")
        assert "[2026-05-26 12:00:00]" in s
        assert "INFO" in s
        assert "{cps.kobo:850}" in s

    def test_book_title_preserved(self):
        s = _sanitizer()("Cover boost succeeded for 'The Great Book' by Author")
        assert "The Great Book" in s

    def test_log_level_preserved(self):
        for level in ("DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRIT", "CRITICAL"):
            s = _sanitizer()(f"[2026-05-26] {level} {{x:1}} msg")
            assert level in s


@pytest.mark.unit
class TestSanitizerIdempotent:
    def test_double_sanitize_is_safe(self):
        line = "Login from 192.168.1.42 to /config/x.db Bearer abc"
        once = _sanitizer()(line)
        twice = _sanitizer()(once)
        assert once == twice, "double-sanitize must be a no-op"


@pytest.mark.unit
class TestSanitizerRedactsInstallPaths:
    """A bare-metal install's own config and library dirs are hidden too."""

    def _patterns(self, monkeypatch, config_dir, library_dir):
        from cps import constants, debug_info

        monkeypatch.setattr(constants, "CONFIG_DIR", config_dir)
        monkeypatch.setattr(
            debug_info, "config", type("Cfg", (), {"config_calibre_dir": library_dir})()
        )
        return debug_info._install_path_patterns()

    def test_configured_dirs_redacted(self, monkeypatch):
        patterns = self._patterns(
            monkeypatch, "/srv/jane/cwng", "/home/jane/Books/Calibre Library"
        )
        s = _sanitizer()(
            "Opening /srv/jane/cwng/app.db for /home/jane/Books/Calibre Library/A/b.epub",
            patterns,
        )
        assert "jane" not in s
        assert "<config>/app.db" in s
        assert "<library>/A/b.epub" in s

    def test_bare_dir_and_sibling_prefix(self, monkeypatch):
        patterns = self._patterns(monkeypatch, "/srv/cwng", None)
        s = _sanitizer()("config dir is /srv/cwng, not /srv/cwng-old/x", patterns)
        assert "config dir is <config>," in s
        assert "/srv/cwng-old/x" in s

    def test_nested_library_wins_over_config(self, monkeypatch):
        patterns = self._patterns(monkeypatch, "/srv/cwng", "/srv/cwng/library")
        s = _sanitizer()("/srv/cwng/library/metadata.db", patterns)
        assert s == "<library>/metadata.db"

    def test_root_and_relative_dirs_ignored(self, monkeypatch):
        assert self._patterns(monkeypatch, "/", "relative/lib") == ()

    def test_sanitized_pack_scrubber_redacts_install_paths(self, monkeypatch):
        # The sanitized debug pack runs every log through _LogScrubber, not the
        # bare line sanitiser, so the install's own dirs must be hidden there.
        from cps import debug_info

        self._patterns(monkeypatch, "/srv/jane/cwng", "/home/jane/Books")
        raw = b"Opening /srv/jane/cwng/app.db\nScanning /home/jane/Books/A/b.epub\n"
        out = debug_info._sanitize_log_bytes(raw, debug_info._LogScrubber())
        assert b"jane" not in out
        assert out == b"Opening <config>/app.db\nScanning <library>/A/b.epub\n"


@pytest.mark.unit
class TestSanitizerStripsSqlParameters:
    """#2728: bound values in a SQLAlchemy error are private."""

    @staticmethod
    def _real_error_text():
        from sqlalchemy import create_engine, exc, text

        engine = create_engine("sqlite://")
        with engine.connect() as conn:
            conn.execute(text("CREATE TABLE shelf (name TEXT UNIQUE)"))
            insert = text("INSERT INTO shelf (name) VALUES (:name)")
            conn.execute(insert, {"name": "Divorce\nreading"})
            with pytest.raises(exc.IntegrityError) as raised:
                conn.execute(insert, {"name": "Divorce\nreading"})
        return str(raised.value)

    def test_real_error_loses_values_and_keeps_the_rest(self):
        from cps.debug_info import _sanitize_log_bytes

        raw = ("[2026-12-28 12:00:00,000] ERROR {cps.shelf:1} Save failed: "
               + self._real_error_text() + "\n").encode()
        out = _sanitize_log_bytes(raw).decode()

        assert "Divorce" not in out and "reading" not in out, out
        assert "[parameters: <redacted>]\n" in out
        assert "UNIQUE constraint failed: shelf.name" in out
        assert "[SQL: INSERT INTO shelf (name) VALUES (?)]" in out

    @pytest.mark.parametrize("line", [
        "[parameters: ('a]b', 2)]\n",
        "[parameters: [('one',), ('two',)]]\r\n",
        "boom [parameters: ('secret ... (90 characters truncated) ... tail',)]",
    ])
    def test_variants(self, line):
        out = _sanitizer()(line)
        ending = line[len(line.rstrip("\r\n")):]
        assert out.endswith("[parameters: <redacted>]" + ending), out
        assert _sanitizer()(out) == out


@pytest.mark.unit
class TestSanitizerStripsDebugCredentials:
    """#3429: DEBUG lines that reproduce mode puts into shared packs."""

    def test_kobo_store_token_at_the_end_of_the_sync_token_line(self):
        from cps.services.SyncToken import SyncToken

        token = SyncToken(raw_kobo_store_token="store.SECRET,with+more=")
        line = "[2026-12-29 10:00:00,000] DEBUG {cps.kobo:2264} SyncToken: " + str(token) + "\n"
        out = _sanitizer()(line)
        assert "SECRET" not in out and "with+more" not in out, out
        assert out.endswith(",<redacted>\n")
        # The cursors, which are what the line is for, are kept.
        assert str(token.books_last_modified) in out
        assert _sanitizer()(out) == out

    @pytest.mark.parametrize("message", ["Login and store session : ", "Found stored session: "])
    def test_session_identifier(self, message):
        out = _sanitizer()("DEBUG {cps.ub:113} " + message + "0123abcd" * 16 + "\n")
        assert out == "DEBUG {cps.ub:113} " + message + "<redacted>\n"

    @pytest.mark.parametrize("token", [
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlc2lnbmF0dXJl",
        "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0.",
        "eyJhbGciOiJkaXIifQ..aXZpdml2.Y2lwaGVy.dGFndGFn",
    ])
    def test_jwt(self, token):
        out = _sanitizer()("Content: b'{\"AccessToken\": \"%s\"}'" % token)
        assert "eyJ" not in out and "<jwt>" in out, out

    def test_dotted_module_names_are_not_tokens(self):
        line = "File cps.progress_syncing.protocols.koreader_user_files\n"
        assert _sanitizer()(line) == line
