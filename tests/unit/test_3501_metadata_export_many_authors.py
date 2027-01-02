# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2026 Calibre-Web contributors
# Copyright (C) 2024-2026 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

import contextlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import cover_enforcer

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("author_count", [1, 3, 14, 51])
def test_metadata_export_does_not_depend_on_author_list_length(monkeypatch, tmp_path, author_count):
    authors = " & ".join(f"Example Author{i:02d}" for i in range(author_count))

    def fake_export(cmd, **kwargs):
        to_dir = Path(cmd[cmd.index("--to-dir") + 1])
        template = None
        for i, arg in enumerate(cmd):
            if arg == "--template":
                template = cmd[i + 1]
            elif arg.startswith("--template="):
                template = arg.split("=", 1)[1]
        try:
            if template is None:
                out = to_dir / authors / f"Example Anthology - {authors}"
            else:
                out = to_dir / template.format(id="502")
            out.parent.mkdir(parents=True, exist_ok=True)
            opf = Path(str(out) + ".opf")
            opf.write_text(f"<package>{authors}</package>")
        except OSError as error:
            return SimpleNamespace(returncode=1, stdout="", stderr=str(error), args=cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="", args=cmd)

    monkeypatch.setattr(cover_enforcer, "metadata_temp_dir", str(tmp_path))
    monkeypatch.setattr(cover_enforcer, "library_target",
                        lambda lib: SimpleNamespace(args=["--with-library", lib], stdin=None))
    monkeypatch.setattr(cover_enforcer, "calibredb_command", lambda cmd, target: cmd)
    monkeypatch.setattr(cover_enforcer, "operation", lambda timeout: contextlib.nullcontext())
    monkeypatch.setattr(cover_enforcer.time, "sleep", lambda s: None)
    monkeypatch.setattr(cover_enforcer.subprocess, "run", fake_export)

    book = SimpleNamespace(book_id="502", calibre_library="/calibre-library", calibre_env={})
    opf = cover_enforcer.Book.get_new_metadata_path(book)

    assert Path(opf).read_text() == f"<package>{authors}</package>"
