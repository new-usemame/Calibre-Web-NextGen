# -*- coding: utf-8 -*-
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

from tempfile import gettempdir
import importlib.util
import os
import shutil
import sys
import zipfile
import mimetypes
from io import BytesIO

from . import logger

log = logger.create()


def _prefer_bundled_libmagic():
    """Make python-magic load the libmagic that python-magic-bin ships (Windows).

    python-magic only searches PATH. Without this it finds nothing, and every
    upload is refused; or it finds Git for Windows' msys-magic-1.dll, which
    hangs when loaded outside an MSYS process.
    """
    if sys.platform != "win32":
        return
    spec = importlib.util.find_spec("magic")
    if spec is None or not spec.origin:
        return
    bundled = os.path.join(os.path.dirname(spec.origin), "libmagic")
    if not os.path.isfile(os.path.join(bundled, "libmagic.dll")):
        return
    os.environ["PATH"] = bundled + os.pathsep + os.environ.get("PATH", "")
    os.environ.setdefault("MAGIC", os.path.join(bundled, "magic.mgc"))


try:
    _prefer_bundled_libmagic()
    import magic
    error = None
except ImportError as e:
    error = "Cannot import python-magic, checking uploaded file metadata will not work: {}".format(e)


def get_mimetype(ext):
    # overwrite some mimetypes for proper file detection
    # Licence files register semantic vendor types, but libmagic sniffs their
    # contents as generic JSON/XML; upload validation needs the sniffed types.
    mimes = {".acsm": "text/xml",
             ".lcpl": "application/json",
             ".cbz": "application/zip",
             ".cbr": "application/x-rar",
             ".cbt": "application/x-tar",
             ".fbz": "application/zip",
             ".kfx": "application/octet-stream",
             ".kfx-zip": "application/zip",
             # Default upload formats the Docker image's mimetypes table does
             # not know, given as the type its libmagic sniffs for each.
             ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".odt": "application/vnd.oasis.opendocument.text",
             ".flac": "audio/flac",
             }
    if ext in mimes:
        return mimes[ext]
    return mimetypes.types_map[ext]


def get_temp_dir():
    tmp_dir = os.path.join(gettempdir(), 'calibre_web')
    if not os.path.isdir(tmp_dir):
        os.mkdir(tmp_dir)
    return tmp_dir


def del_temp_dir():
    tmp_dir = os.path.join(gettempdir(), 'calibre_web')
    shutil.rmtree(tmp_dir)


def validate_mime_type(file_buffer, allowed_extensions):
    if error:
        log.error(error)
        return False
    mime = magic.Magic(mime=True)
    allowed_mimetypes = list()
    for x in allowed_extensions:
        try:
            allowed_mimetypes.append(get_mimetype("." + x))
        except KeyError:
            # Not an error: the sniffed type below still decides, and an
            # admin may allow an extension no MIME table knows (#1026).
            log.debug("No known mimetype for allowed extension: {}".format(x))
    tmp_mime_type = mime.from_buffer(file_buffer.read())
    file_buffer.seek(0)
    if any(mime_type in tmp_mime_type for mime_type in allowed_mimetypes):
        return True
    # Some epubs show up as zip mimetypes
    elif "zip" in tmp_mime_type:
        try:
            with zipfile.ZipFile(BytesIO(file_buffer.read()), 'r') as epub:
                file_buffer.seek(0)
                if "mimetype" in epub.namelist():
                    return True
        except:
            file_buffer.seek(0)
    log.error("Mimetype '{}' not found in allowed types".format(tmp_mime_type))
    return False
