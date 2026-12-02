#!/usr/bin/env python3
"""Regenerate the cwngsync KOReader plugin's gettext template."""

import subprocess
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "koreader/plugins/cwngsync.koplugin"
TEMPLATE = PLUGIN / "l10n/templates/cwngsync.pot"
HEADER = r'''# Translation template for the cwngsync.koplugin KOReader plugin.
msgid ""
msgstr ""
"Project-Id-Version: cwngsync.koplugin\n"
"MIME-Version: 1.0\n"
"Content-Type: text/plain; charset=UTF-8\n"
"Content-Transfer-Encoding: 8bit\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\n"
'''


def main():
    sources = sorted(
        path.relative_to(PLUGIN).as_posix()
        for path in PLUGIN.rglob("*.lua")
        if path.relative_to(PLUGIN).parts[0] not in {"l10n", "tests"}
    )
    extracted = subprocess.run(
        ["xgettext", "--language=Lua", "--from-code=UTF-8",
         "--keyword", "--keyword=_", "--keyword=N_:1,2", "--no-wrap",
         "--output=-", *sources],
        cwd=PLUGIN, check=True, stdout=subprocess.PIPE, encoding="utf-8",
    ).stdout
    # Keep xgettext's UTF-8 header during extraction, then replace the dated header.
    _, messages = extracted.split("\n\n", 1)
    TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
    TEMPLATE.write_text(HEADER + "\n" + messages, encoding="utf-8")


if __name__ == "__main__":
    main()
