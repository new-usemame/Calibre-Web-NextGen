#!/usr/bin/env python3
"""Release notes for the KOReader plugin's own repository.

Prints the changelog entries that mention KOReader, for every version after
--since up to and including --tag, so someone updating the plugin on an
e-reader sees what changed without opening the server's release.
"""
import argparse
import re
from pathlib import Path

APP = "https://github.com/new-usemame/Calibre-Web-NextGen"


def number(version):
    return tuple(int(part) for part in version.lstrip("v").split("."))


def notes(changelog, tag, since=None):
    entries = []
    for section in re.split(r"^## ", changelog, flags=re.M)[1:]:
        found = re.match(r"\[(v\d+\.\d+\.\d+)\]", section)
        if not found or number(found[1]) > number(tag):
            continue
        if number(found[1]) <= number(since) if since else found[1] != tag:
            continue
        for entry in re.findall(r"^- .*(?:\n(?!- |#).*)*", section, flags=re.M):
            if "koreader" in entry.lower():
                # "#123" would point at this repository's own issues; a "#2" is a volume.
                entry = re.sub(r"(?<![\w/\[])#(\d{3,})", rf"[#\1]({APP}/issues/\1)", entry.strip())
                # They were thanked, and notified, in the server's own release.
                entries.append(re.sub(r"(?<!\w)@(?=\w)", "", entry))
    body = "\n\n".join(entries) or "Small changes inside the plugin."
    return f"{body}\n\nFrom [Calibre-Web NextGen {tag}]({APP}/releases/tag/{tag}).\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--since", help="the plugin version released before this one")
    parser.add_argument("--changelog", default=Path(__file__).parent.parent / "CHANGELOG.md", type=Path)
    args = parser.parse_args()
    print(notes(args.changelog.read_text(encoding="utf-8"), args.tag, args.since), end="")
