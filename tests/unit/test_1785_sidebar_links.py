"""Links an admin puts in everyone's sidebar, e.g. to Shelfmark (#1785)."""
from types import SimpleNamespace

import pytest

from cps.services import sidebar_links

pytestmark = pytest.mark.unit


def test_links_survive_both_settings_pages():
    wanted = [
        {"name": "Shelfmark", "url": "https://shelfmark.example.com/?q=a&b=1"},
        {"name": "Books | audio", "url": "http://192.168.1.5:8084"},
        {"name": "Same host", "url": "/shelfmark/"},
    ]
    stored = sidebar_links.validate_links(wanted)
    assert sidebar_links.parse_links(stored) == wanted
    # The classic page sends the same text back with CRLF line ends.
    assert sidebar_links.validate_links_text(stored.replace("\n", "\r\n") + "\r\n\r\n") == stored
    # A bare address is named after its host.
    assert sidebar_links.validate_links_text("https://shelfmark.example.com/x") == (
        "shelfmark.example.com | https://shelfmark.example.com/x")


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", " JavaScript:alert(1)", "java\nscript:alert(1)", "data:text/html,x",
    "//elsewhere.example", "/\\elsewhere.example", "/a b", "shelfmark.local", "",
    "https://user:secret@example.com", "https://", "http://host:port", "https://x.example/a|b",
    "https://x.example/" + "a" * 2048,
])
def test_an_unusable_address_is_refused_and_never_shown(url):
    with pytest.raises(ValueError):
        sidebar_links.validate_links([{"name": "Bad", "url": url}])
    # A hand-edited database value is dropped; its neighbour stays.
    shown = sidebar_links.parse_links("Bad | %s\nGood | https://good.example" % url)
    assert {"name": "Good", "url": "https://good.example"} in shown
    assert all(link["name"] != "Bad" for link in shown)


@pytest.mark.parametrize("value", [None, "text", {"name": "x"}, [1], [{"name": "x"}],
                                   [{"name": 1, "url": "/x"}], [{"name": "x" * 61, "url": "/x"}],
                                   [{"name": "x", "url": "/x"}] * 21])
def test_a_malformed_list_is_refused(value):
    with pytest.raises(ValueError):
        sidebar_links.validate_links(value)


def test_only_signed_in_accounts_get_the_links():
    settings = SimpleNamespace(config_sidebar_links="Shelfmark | http://10.0.0.5:8084")
    reader = SimpleNamespace(is_authenticated=True, is_anonymous=False)
    guest = SimpleNamespace(is_authenticated=False, is_anonymous=True)
    assert sidebar_links.links_for(reader, settings) == [{"name": "Shelfmark", "url": "http://10.0.0.5:8084"}]
    assert sidebar_links.links_for(guest, settings) == []
    assert sidebar_links.links_for(reader, SimpleNamespace(config_sidebar_links=None)) == []
