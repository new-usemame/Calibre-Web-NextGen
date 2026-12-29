# SPDX-License-Identifier: GPL-3.0-or-later
"""The mail server's password never reaches the log, nor a shared support pack."""

import base64
import logging

import pytest

from cps import debug_info
from cps.tasks import mail

pytestmark = pytest.mark.unit

SECRET = "my mail password"
CODED = base64.b64encode(SECRET.encode()).decode()


@pytest.mark.parametrize("offers", ["LOGIN", "PLAIN", "CRAM-MD5"])
def test_signing_in_does_not_log_the_password(monkeypatch, caplog, offers):
    sent = []

    class Server:
        def sendall(self, data):
            sent.append(data)

        def close(self):
            pass

    server = mail.Email()
    server.sock = Server()
    server.esmtp_features = {"auth": offers}
    server.does_esmtp = True
    server.ehlo_resp = b"ok"
    monkeypatch.setattr(server, "getreply", lambda: (
        (235, b"ok") if len(sent) == (2 if offers != "PLAIN" else 1)
        else (334, base64.b64encode(b"<1@example.invalid>"))))
    with caplog.at_level(logging.DEBUG):
        server.login("reader@example.invalid", SECRET)

    assert sent
    for line in b"".join(sent).decode().split():
        assert line in ("AUTH", offers) or line not in caplog.text


def test_the_support_pack_leaves_out_what_older_versions_logged():
    head = "[2026-12-01 10:00:00,000] DEBUG {cps.tasks.mail:49} send: "
    line = debug_info._MAIL_SIGN_IN_LOG.match(head + CODED)
    assert line and line.group(1) == head
    for harmless in ("DATA", "ehlo [172.17.0.2]", "QUIT", "mail FROM:<a@example.invalid>"):
        assert not debug_info._MAIL_SIGN_IN_LOG.match(head + harmless)
