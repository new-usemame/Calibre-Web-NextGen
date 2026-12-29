# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""What became of each file that went through the ingest folder.

The importer deletes a file once it has dealt with it, so without a record the
only trace of one that did not become a new book was a line in the container
log. The Tasks page lists these records.
"""

import json
import os
import re
import sys
from pathlib import Path

IMPORTED = "imported"
# Added in the format it came in, because converting it failed.
IMPORTED_UNCONVERTED = "imported_unconverted"
# A scan with pictures too large to convert, added as the PDF it is (#3293).
IMPORTED_LARGE_SCAN = "imported_large_scan"
FORMAT_ADDED = "format_added"
# The duplicate setting kept the library's copy; the new file was not added.
KEPT_EXISTING = "kept_existing"
# These exact bytes were imported before.
ALREADY_IMPORTED = "already_imported"
# An archive whose books were put beside it, to be imported one by one (#3218).
UNPACKED = "unpacked"
FAILED = "failed"
# Stopped for good, and the file is still in the ingest folder.
RETAINED = "retained"
# Will be tried again, and the file is still in the ingest folder.
RETRYING = "retrying"
TIMED_OUT = "timed_out"

RESULTS = frozenset({
    IMPORTED, IMPORTED_UNCONVERTED, IMPORTED_LARGE_SCAN, FORMAT_ADDED, KEPT_EXISTING,
    ALREADY_IMPORTED, UNPACKED, FAILED, RETAINED, RETRYING, TIMED_OUT,
})

# "<new|format>_<id>_<date>_<time>_<microseconds>_", see cps.editbooks._get_ingest_path
_UPLOAD_PREFIX = re.compile(r"^(?:new|format)_\d+_\d{8}_\d{6}_\d{6}_")


def upload_details(filepath) -> tuple[str, int | None]:
    """The name people know this file by, and who uploaded it, if anyone."""
    name = _UPLOAD_PREFIX.sub("", os.path.basename(filepath)) or os.path.basename(filepath)
    uploader = None
    try:
        with open(f"{filepath}.cwa.json", "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        original = manifest.get("original_filename")
        if isinstance(original, str) and original:
            name = Path(original.replace("\\", "/")).name or name
        uploader = int(manifest.get("uploader_user_id") or 0) or None
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return name, uploader


def record(db, filepath, result, *, filename=None, uploader_user_id=None,
           book_id=None, saved_to=None, detail=None) -> bool:
    """Store one result. Never raises: a missing record must not fail an import."""
    try:
        if result not in RESULTS:
            raise ValueError(f"unknown ingest result {result!r}")
        db.ingest_result_add(
            ingest_path=str(filepath),
            filename=filename or os.path.basename(str(filepath)),
            result=result,
            book_id=book_id,
            saved_to=saved_to,
            detail=str(detail)[:1000] if detail else None,
            uploader_user_id=uploader_user_id,
        )
        return True
    except Exception as error:
        print(f"[ingest-processor] WARN: could not record the result for "
              f"{os.path.basename(str(filepath))}: {error}", flush=True)
        return False


def main(argv) -> int:
    """ingest_results.py <file> <result> [saved copy]: for the ingest service."""
    if len(argv) not in (2, 3):
        print(main.__doc__, file=sys.stderr)
        return 2
    from cwa_db import CWA_DB
    filepath, result = argv[:2]
    if os.path.basename(filepath).startswith("cwng-acquisition-"):
        return 0  # Book sources has its own page for the books it fetched.
    filename, uploader = upload_details(filepath)
    stored = record(CWA_DB(), filepath, result, filename=filename, uploader_user_id=uploader,
                    saved_to=argv[2] if len(argv) == 3 and argv[2] else None)
    return 0 if stored else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
