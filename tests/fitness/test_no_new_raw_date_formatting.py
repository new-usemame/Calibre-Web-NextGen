# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""#3462: dates and times in the new UI go through ``frontend/src/lib/dateFormat.ts``.

English is stored as plain ``en``, which ``Intl`` treats as US English, so a page that
formats a date by itself shows "Dec 5, 2026" to nearly everyone who reads English outside
the United States, and disagrees with the pages that follow the browser instead. The helper
picks the locale in one place (the browser's region when it matches the interface language).

This is a ratchet, built the same way as ``test_no_new_datetime_min.py``.
``raw_date_formatting_baseline.txt`` records how many raw formatting calls each file under
``frontend/src`` had when the check landed. The check fails when a file goes over its recorded
count (including any file not in the baseline at all), and when it drops below it, so the
baseline is lowered in the same change and the freed slot can't be spent again later.

What counts, outside ``lib/dateFormat.ts``: ``.toLocaleDateString(``, ``.toLocaleTimeString(``,
``.toLocaleString(`` and ``Intl.DateTimeFormat``. ``toLocaleString`` is also how numbers are
formatted, so the number calls that existed when the check landed are in the baseline too; a
new number should use ``Intl.NumberFormat`` rather than spend a slot. A date that fills a
native ``<input type="date">`` needs the ISO form and is baselined for that reason. Mentions
in comments are not calls, and neither are the ``Intl.DateTimeFormatOptions`` type or
``Intl.NumberFormat`` and ``Intl.RelativeTimeFormat``.

To regenerate the baseline after removing uses::

    python -m tests.fitness.test_no_new_raw_date_formatting --write-baseline
"""

import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCANNED = "frontend/src"
HELPER = "frontend/src/lib/dateFormat.ts"
BASELINE = Path(__file__).with_name("raw_date_formatting_baseline.txt")
SUFFIXES = {".ts", ".tsx"}
RAW = re.compile(r"\.toLocaleDateString\(|\.toLocaleTimeString\(|\.toLocaleString\(|\bIntl\.DateTimeFormat\b")
BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
LINE_COMMENT = re.compile(r"(?<!:)//.*$", re.MULTILINE)


def count_raw_date_formatting(source):
    """Return how many raw date/time formatting calls ``source`` contains."""
    code = LINE_COMMENT.sub("", BLOCK_COMMENT.sub("", source))
    return len(RAW.findall(code))


def scan(root):
    """Map each source file under ``frontend/src`` (posix path relative to ``root``) to its count."""
    counts = {}
    for path in sorted((root / SCANNED).rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.suffix not in SUFFIXES or relative == HELPER or "node_modules" in path.parts:
            continue
        found = count_raw_date_formatting(path.read_text(encoding="utf-8"))
        if found:
            counts[relative] = found
    return counts


def read_baseline(path):
    baseline = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, count = line.rsplit(" ", 1)
            baseline[name] = int(count)
    return baseline


def write_baseline(path, counts):
    lines = [
        "# Raw date/time formatting calls per file in frontend/src (#3462). Counts may only go down.",
        "# Everything left is a number (toLocaleString) or a date input's ISO value (ReadingYear.tsx).",
        "# Regenerate: python -m tests.fitness.test_no_new_raw_date_formatting --write-baseline",
    ]
    lines += [f"{name} {count}" for name, count in sorted(counts.items())]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def compare(counts, baseline):
    """Return (grown, shrunk): files above their baseline, and files below it."""
    grown = {
        name: (baseline.get(name, 0), found)
        for name, found in counts.items()
        if found > baseline.get(name, 0)
    }
    shrunk = {
        name: (allowed, counts.get(name, 0))
        for name, allowed in baseline.items()
        if counts.get(name, 0) < allowed
    }
    return grown, shrunk


def test_no_file_formats_a_date_by_itself():
    grown, _ = compare(scan(REPO_ROOT), read_baseline(BASELINE))
    assert not grown, (
        "These files format dates or numbers by themselves more often than the baseline allows "
        "(file: allowed -> found). Dates and times go through formatDate, formatDateTime and "
        "formatTime in frontend/src/lib/dateFormat.ts, so they follow the reader's region; "
        "numbers use Intl.NumberFormat:\n"
        + "\n".join(f"  {n}: {a} -> {f}" for n, (a, f) in sorted(grown.items()))
    )


def test_baseline_has_no_unspent_slots():
    _, shrunk = compare(scan(REPO_ROOT), read_baseline(BASELINE))
    assert not shrunk, (
        "These files now format fewer dates or numbers by themselves than the baseline records "
        "(file: recorded -> found). Lower the baseline so the slots can't be reused: "
        "python -m tests.fitness.test_no_new_raw_date_formatting --write-baseline\n"
        + "\n".join(f"  {n}: {a} -> {f}" for n, (a, f) in sorted(shrunk.items()))
    )


def _plant(root, name, source):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


@pytest.mark.parametrize("source", [
    "const a = new Date().toLocaleDateString();\n",
    "const a = when.toLocaleDateString('en', { dateStyle: 'medium' });\n",
    "const a = when.toLocaleTimeString(undefined, { timeStyle: 'short' });\n",
    "const a = when.toLocaleString();\n",
    "const a = count.toLocaleString(locale);\n",
    "const a = new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }).format(when);\n",
    "const a = Intl.DateTimeFormat().resolvedOptions().timeZone;\n",
])
@pytest.mark.parametrize("name", ["frontend/src/pages/New.tsx", "frontend/src/lib/newThing.ts"])
def test_a_planted_new_use_is_caught(tmp_path, source, name):
    _plant(tmp_path, name, source)
    grown, _ = compare(scan(tmp_path), {})
    assert grown == {name: (0, 1)}


def test_one_more_use_in_a_baselined_file_is_caught(tmp_path):
    _plant(tmp_path, "frontend/src/pages/Old.tsx", "a.toLocaleString();\nb.toLocaleString();\n")
    grown, shrunk = compare(scan(tmp_path), {"frontend/src/pages/Old.tsx": 1})
    assert grown == {"frontend/src/pages/Old.tsx": (1, 2)}
    assert shrunk == {}


def test_a_removed_use_must_lower_the_baseline(tmp_path):
    _plant(tmp_path, "frontend/src/pages/Old.tsx", "const a = formatDate(when);\n")
    grown, shrunk = compare(scan(tmp_path), {"frontend/src/pages/Old.tsx": 2})
    assert grown == {}
    assert shrunk == {"frontend/src/pages/Old.tsx": (2, 0)}


@pytest.mark.parametrize("source", [
    # Mentions in comments are not calls.
    "// formatted with toLocaleDateString( before\n/* and Intl.DateTimeFormat here */\nconst a = 1;\n",
    # The options type, and the other Intl formatters, are not date formatting.
    "const how: Intl.DateTimeFormatOptions = {};\n",
    "const a = new Intl.NumberFormat(locale).format(count);\n",
    "const a = new Intl.RelativeTimeFormat(locale);\n",
    # Going through the helper is the point.
    "import { formatDate } from '../lib/dateFormat';\nconst a = formatDate(when);\n",
])
def test_things_that_are_not_raw_date_formatting_are_not_counted(tmp_path, source):
    _plant(tmp_path, "frontend/src/pages/Fine.tsx", source)
    assert scan(tmp_path) == {}


def test_the_helper_itself_may_use_intl(tmp_path):
    _plant(tmp_path, HELPER, "new Intl.DateTimeFormat(locale, options).format(value);\n")
    assert scan(tmp_path) == {}


def test_files_outside_frontend_src_are_not_scanned(tmp_path):
    _plant(tmp_path, "frontend/unit/dateFormat.test.ts", "a.toLocaleString();\n")
    _plant(tmp_path, "frontend/e2e/x.spec.ts", "a.toLocaleDateString();\n")
    assert scan(tmp_path) == {}


if __name__ == "__main__":
    if sys.argv[1:] != ["--write-baseline"]:
        sys.exit("usage: python -m tests.fitness.test_no_new_raw_date_formatting --write-baseline")
    write_baseline(BASELINE, scan(REPO_ROOT))
    print(f"wrote {BASELINE}")
