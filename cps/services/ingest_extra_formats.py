# SPDX-License-Identifier: GPL-3.0-or-later
"""File extensions an admin adds to the ones the ingest folder accepts (#3246).

Files with these extensions are imported unchanged. The watcher
(scripts/services/cwa-ingest-service.sh) reads the stored value as is, so it is
always saved in the form parse_extra_formats() returns.
"""

import re

EXTRA_FORMATS_SETTING = "auto_ingest_extra_formats"

# Names downloads and uploads carry until they are complete. Accepting one
# would import half a file.
_UNFINISHED = {"crdownload", "download", "part", "uploading", "temp", "tmp"}
# NextGen's own sidecar files (book.epub.cwa.json) live in the ingest folder.
_RESERVED = _UNFINISHED | {"json"}


def parse_extra_formats(value):
    """Split a typed or stored list into (accepted, refused) extensions."""
    if not isinstance(value, str):
        value = ",".join(value or ())
    accepted, refused = [], []
    for entry in re.split(r"[,;\s]+", value):
        extension = entry.lower().lstrip("*.")
        if not entry:
            continue
        if not re.fullmatch(r"[a-z0-9]{1,20}", extension) or extension in _RESERVED:
            refused.append(entry)
        elif extension not in accepted:
            accepted.append(extension)
    return accepted, refused
