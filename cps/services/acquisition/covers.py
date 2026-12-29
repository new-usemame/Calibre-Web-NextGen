# SPDX-License-Identifier: GPL-3.0-or-later
"""Small previews of a catalog's covers.

The browser never talks to the other site: the server fetches the picture
under the connection's own network policy and hands out a re-encoded
thumbnail, so nothing of the original file reaches the page.
"""
from collections import OrderedDict
from io import BytesIO
import threading
import warnings

from .http import TransportError, fetch_document

SIZE = (240, 360)               # twice the largest size on the page
MAX_BYTES = 3 * 1024 * 1024
MAX_PIXELS = 25_000_000
KEPT = 400                      # about 15 KB each

_kept = OrderedDict()
_lock = threading.Lock()


def thumbnail(payload):
    from PIL import Image
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload), formats=('JPEG', 'PNG', 'WEBP', 'GIF')) as image:
                if image.width * image.height > MAX_PIXELS:
                    raise ValueError('too large')
                image.draft('RGB', SIZE)
                image = image.convert('RGB')
                image.thumbnail(SIZE)
                output = BytesIO()
                image.save(output, 'JPEG', quality=80)
                return output.getvalue()
    except Exception:           # whatever a stranger's file does to a decoder
        raise TransportError('invalid_image') from None


def cover(key, url, policy, *, fetch=fetch_document):
    """The thumbnail for one cover; ``key`` separates connections."""
    with _lock:
        if (key, url) in _kept:
            _kept.move_to_end((key, url))
            return _kept[key, url]
    result = thumbnail(fetch(url, policy, max_bytes=MAX_BYTES).body)
    with _lock:
        _kept[key, url] = result
        while len(_kept) > KEPT:
            _kept.popitem(last=False)
    return result
