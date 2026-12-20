# -*- coding: utf-8 -*-
# SPDX-License-Identifier: GPL-3.0-or-later
"""The new interface can be installed as an app, also behind a proxy path (#2950)."""
import os
import re

import pytest
from PIL import Image

from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit

INDEX = '<!doctype html><html><head><title>x</title></head><body></body></html>'


@pytest.mark.parametrize("prefix", ["", "/cwa"])
def test_the_page_leads_to_a_complete_manifest(monkeypatch, tmp_path, prefix):
    import cps
    from cps import config, spa
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.html").write_text(INDEX)
    monkeypatch.setattr(spa, "_SPA_DIR", str(bundle))
    monkeypatch.setenv("CWNG_SPA", "1")
    monkeypatch.setattr(config, "config_calibre_web_title", 'Ann\'s "Books"', raising=False)
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    try:
        client = world.browser()  # nobody signed in: the sign-in page is installable too
        under = {"SCRIPT_NAME": prefix}
        page = client.get("/app/", environ_overrides=under).get_data(as_text=True)
        assert 'content="Ann&#x27;s &quot;Books&quot;"' in page
        href = re.search(r'<link rel="manifest" href="([^"]+)"', page).group(1)
        assert href.startswith(prefix + "/app/")

        answer = client.get(href[len(prefix):], environ_overrides=under)
        assert answer.mimetype == "application/manifest+json"
        manifest = answer.get_json(force=True)
        assert manifest["name"] == 'Ann\'s "Books"'
        assert manifest["display"] == "standalone"
        assert manifest["start_url"] == prefix + "/app/"
        assert manifest["start_url"].startswith(manifest["scope"])

        root = os.path.dirname(cps.__file__)
        sizes = set()
        for icon in manifest["icons"]:
            assert icon["src"].startswith(prefix + "/static/")
            with Image.open(root + icon["src"][len(prefix):]) as image:
                assert "%dx%d" % image.size == icon["sizes"]
            sizes.add((icon["sizes"], icon["purpose"]))
        assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    finally:
        world.close()
