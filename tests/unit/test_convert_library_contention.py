# SPDX-License-Identifier: GPL-3.0-or-later
"""Library contention must end a conversion task with an explicit failure."""

from contextlib import contextmanager
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit


def test_busy_conversion_records_a_terminal_failure(monkeypatch, caplog):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import convert_library

    @contextmanager
    def busy(*_args, **_kwargs):
        raise convert_library.ownership.LibraryBusyError("ingest owns maintenance")
        yield

    monkeypatch.setattr(convert_library.ownership, "maintenance", busy)
    try:
        result = convert_library.main()
    except RuntimeError:
        result = "escaped without a task result"
    assert result == 2, "busy conversion did not return a retryable failure"
    assert "NextGen Convert Library Service - Run Failed:" in caplog.text
    assert "NextGen Convert Library Service - Run Ended:" in caplog.text
    assert convert_library._maintenance_fd is None


