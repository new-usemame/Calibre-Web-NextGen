# SPDX-License-Identifier: GPL-3.0-or-later
"""Mail counts as set up only with a real server or an authorised Gmail (#3345)."""
import pytest

from tests.unit.mail_settings_world import mail_config

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("settings,configured", [
    (dict(mail_server_type=0, mail_server="smtp.gmail.com"), True),
    (dict(mail_server_type=0, mail_server="mail.example.org"), False),
    (dict(mail_server_type=0, mail_server=""), False),
    (dict(mail_server_type=0, mail_server=None), False),
    (dict(mail_server_type=1, mail_gmail_token={"token": "x"}), True),
    (dict(mail_server_type=1, mail_gmail_token={}), False),
    (dict(mail_server_type=1, mail_gmail_token=None), False),
])
def test_what_counts_as_a_mail_server(settings, configured):
    assert mail_config(**settings).get_mail_server_configured() is configured
