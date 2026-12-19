"""Links an administrator adds to everyone's sidebar, e.g. to Shelfmark (#1785).

Stored as text, one ``Name | address`` per line, which is also what the classic
settings page shows.
"""

from urllib.parse import urlsplit

from .support_policy import has_control_characters, is_http_url

MAX_LINKS = 20
MAX_NAME_LENGTH = 60
MAX_URL_LENGTH = 2048


def _is_link_address(url):
    if len(url) > MAX_URL_LENGTH or "|" in url:
        return False
    if url.startswith("/"):
        # A page on this same host, e.g. /shelfmark behind one reverse proxy.
        # Browsers read "//host" and "/\host" as another host.
        return not (url[1:2] in ("/", "\\") or any(c.isspace() for c in url))
    return is_http_url(url)


def _link(name, url):
    name, url = name.strip(), url.strip()
    if has_control_characters(name + url) or not _is_link_address(url):
        raise ValueError("Each sidebar link needs an address starting with http://, https:// or /")
    name = name or urlsplit(url).hostname or url
    if len(name) > MAX_NAME_LENGTH:
        raise ValueError("A sidebar link's name can have at most %d characters" % MAX_NAME_LENGTH)
    return {"name": name, "url": url}


def _parse_line(line):
    name, _separator, url = line.rpartition("|")
    return _link(name, url)


def parse_links(text):
    """The valid links in the stored setting. A bad line is left out."""
    links = []
    for line in text.splitlines() if isinstance(text, str) else ():
        if line.strip():
            try:
                links.append(_parse_line(line))
            except ValueError:
                continue
    return links[:MAX_LINKS]


def _to_text(links):
    if len(links) > MAX_LINKS:
        raise ValueError("The sidebar can have at most %d links" % MAX_LINKS)
    return "\n".join("%s | %s" % (link["name"], link["url"]) for link in links)


def validate_links_text(text):
    """Normalize the classic form's text, or raise ValueError."""
    return _to_text([_parse_line(line) for line in text.splitlines() if line.strip()])


def validate_links(links):
    """Turn the API's ``[{"name", "url"}]`` into the stored text, or raise ValueError."""
    if not isinstance(links, list) or not all(
            isinstance(link, dict)
            and isinstance(link.get("name", ""), str)
            and isinstance(link.get("url"), str) for link in links):
        raise ValueError("Sidebar links must be a list of names and addresses")
    return _to_text([_link(link.get("name", ""), link["url"]) for link in links])


def links_for(user, settings):
    """Signed-in accounts only: the addresses are often internal services."""
    if not getattr(user, "is_authenticated", False) or getattr(user, "is_anonymous", True):
        return []
    return parse_links(getattr(settings, "config_sidebar_links", ""))
