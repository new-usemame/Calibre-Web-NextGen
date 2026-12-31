# SPDX-License-Identifier: GPL-3.0-or-later
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image
from requests import Response

from cps import helper, metadata_helper as metadata
from tests.unit.test_404_auto_cover_fetch import _settings
from tests.unit.test_f50a5cb_cover_write_staging import _book, _install_local_library, _storage, OLD_COVER


def jpeg(size, orientation=1):
    data = BytesIO()
    exif = Image.Exif()
    exif[274] = orientation
    Image.new("RGB", size).save(data, "JPEG", exif=exif, icc_profile=b"profile")
    return data.getvalue()


def test_small_upload_stretches_at_display_width(monkeypatch, tmp_path):
    book = _book()
    cover = _install_local_library(monkeypatch, helper, tmp_path, book)
    monkeypatch.setattr(helper.config, "config_cover_stretch", True, raising=False)
    monkeypatch.setattr(helper.config, "config_cover_min_width", 500, raising=False)
    for original, expected in [(jpeg((80, 60), 6), (60, 90)), (jpeg((1250, 900)), (1000, 1500))]:
        stage, _ = helper.save_cover(_storage(original), book.path)
        assert stage.publish() == (True, None)
        with Image.open(cover) as image:
            assert image.size == expected
            assert image.getexif().get(274, 1) == 1
            assert image.info["icc_profile"] == b"profile"


def test_nearly_two_by_three_stays_byte_identical(monkeypatch, tmp_path):
    book = _book()
    cover = _install_local_library(monkeypatch, helper, tmp_path, book)
    monkeypatch.setattr(helper.config, "config_cover_stretch", True, raising=False)
    original = jpeg((1200, 1790))
    stage, _ = helper.save_cover(_storage(original), book.path)
    assert stage.publish() == (True, None)
    assert cover.read_bytes() == original


def test_import_keeps_cover_until_next_provider_meets_minimum(monkeypatch, tmp_path):
    book = _book()
    book.has_cover = 1
    cover = _install_local_library(monkeypatch, helper, tmp_path, book)
    monkeypatch.setattr(helper.config, "config_cover_min_width", 200, raising=False)
    monkeypatch.setattr(helper.cli_param, "allow_localhost", True)
    monkeypatch.setattr(helper, "book_cover_is_locked", lambda _: False)
    monkeypatch.setattr(helper, "replace_cover_thumbnail_cache", Mock())
    monkeypatch.setattr(metadata, "_queue_metadata_enforcement", Mock())
    db = Mock()
    db.return_value.get_book.return_value = book
    monkeypatch.setattr(metadata.db, "CalibreDB", db)
    settings = _settings(auto_metadata_fetch_enabled=True, auto_metadata_update_title=True,
                         metadata_provider_hierarchy='["first", "second"]')
    monkeypatch.setattr(metadata, "CWA_DB", lambda: SimpleNamespace(get_cwa_settings=lambda: settings))
    providers = [SimpleNamespace(__id__=name, __name__=name, active=True,
                                 search=Mock(return_value=[SimpleNamespace(title=title, cover=name)]))
                 for name, title in (("first", "BOOK"), ("second", "Book"))]
    monkeypatch.setattr(metadata, "metadata_providers", providers)
    images = {"first": jpeg((199, 300)), "second": jpeg((200, 300))}
    seen = []

    def download(url, **kwargs):
        seen.append((url, cover.read_bytes()))
        response = Response()
        response.status_code = 200
        response._content = images[url]
        response._content_consumed = True
        return response

    monkeypatch.setattr(helper.requests, "get", download)
    assert metadata.fetch_and_apply_metadata(book.id)
    assert seen == [("first", OLD_COVER), ("second", OLD_COVER)]
    assert book.title == "BOOK"
    assert cover.read_bytes() == images["second"]
