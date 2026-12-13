# SPDX-License-Identifier: GPL-3.0-or-later
"""Root-cause regression pins for the cohesive SP2 display-options pass."""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def source(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_browser_uploads_write_explicit_original_filename_manifests(monkeypatch):
    """Staging prefixes are implementation data, so an upload's manifest carries
    the browser's file name instead of ingest stripping a prefix by regex."""
    from types import SimpleNamespace
    from cps import editbooks

    monkeypatch.setattr(editbooks, "current_user", SimpleNamespace(id=7, name="jane", has_own_library=False))
    monkeypatch.setattr(editbooks, "config", SimpleNamespace())
    assert editbooks._import_manifest("7_A book.epub") == {
        "action": "import", "original_filename": "7_A book.epub",
        "uploader_user_id": 7, "uploader_personal_library": False}


def test_spa_detail_api_and_type_expose_original_filename():
    assert 'original_filename=_original_filename(book_id)' in source("cps/api/books.py")
    assert '"original_filename": original_filename' in source("cps/api/serializers.py")
    assert 'original_filename: string | null' in source("frontend/src/lib/api.ts")
    assert "t('Imported as')" in source("frontend/src/pages/BookDetail.tsx")


def test_reload_restats_every_real_format_before_one_commit(tmp_path):
    from cps.editbooks import _refresh_format_sizes

    (tmp_path / "Title.epub").write_bytes(b"1234567")
    (tmp_path / "Title.pdf").write_bytes(b"12345678901")
    epub = SimpleNamespace(format="EPUB", name="Title", uncompressed_size=1)
    pdf = SimpleNamespace(format="PDF", name="Title", uncompressed_size=11)
    missing = SimpleNamespace(format="MOBI", name="Missing", uncompressed_size=9)
    changed = _refresh_format_sizes(SimpleNamespace(data=[epub, pdf, missing]), str(tmp_path))
    assert changed == ["EPUB"]
    assert epub.uncompressed_size == 7
    assert pdf.uncompressed_size == 11
    assert missing.uncompressed_size == 9

    body = source("cps/editbooks.py").split("def reload_metadata_from_disk", 1)[1]
    assert "_refresh_format_sizes(book, book_dir)" in body
    assert "format_size:" in body
    assert body.index("_refresh_format_sizes(book, book_dir)") < body.index("calibre_db.session.commit()")


def test_display_preferences_have_one_persistence_key_each():
    catalog = source("frontend/src/pages/Catalog.tsx")
    # Density is read by the Library, Global Library, shelves and Smart shelves
    # (#980), so its key lives once in the whole frontend, in useCatalogDensity().
    frontend = [p.read_text(encoding="utf-8") for p in (ROOT / "frontend/src").rglob("*.ts*")]
    assert sum(text.count("cwng:catalog-density-v1") for text in frontend) == 1
    assert "useCatalogDensity()" in catalog
    # Rows per load is read by the Library and shelves (#980), so its key also
    # lives once, in useCatalogRowsPerLoad().
    assert sum(text.count("cwng:catalog-rows-v1") for text in frontend) == 1
    assert "useCatalogRowsPerLoad()" in catalog
    # Covers or list is one hook for every kind of page (#1721). Series keeps the
    # key it had before, so an earlier choice survives the update.
    assert sum(text.count("cwng:series-presentation-v1") for text in frontend) == 1
    assert "useBookListView(" in catalog
    assert "cwng:browse-list-compact" in source("frontend/src/pages/BrowseList.tsx")


def test_discover_honors_instance_random_book_count():
    auth = source("cps/api/auth.py")
    api = source("frontend/src/lib/api.ts")
    discover = source("frontend/src/components/DiscoverSection.tsx")
    assert 'getattr(config, "config_random_books", 4)' in auth
    assert "random_books: number" in api
    assert "me?.display?.random_books" in discover


def test_spa_magic_shelf_builder_reads_fields_from_the_shared_schema():
    """The field and operator lists are the engine's to own (#467): a duplicate
    hard-coded copy here is what let classic and the New UI drift apart. Pin the
    builder to the served schema; the field/operator contents themselves are
    pinned server-side in test_467_magic_shelf_rule_schema.py."""
    builder = source("frontend/src/pages/MagicShelf.tsx")
    assert "useMagicShelfRuleSchema()" in builder
    assert "schemaQuery.data?.fields" in builder
    assert "schemaQuery.data?.operators" in builder
    # Field ids and their human labels are the duplicated state that drifted;
    # keying render logic off an operator.type string is fine and stays.
    for hardcoded in ("'pubdate'", '"pubdate"', "Publication Date", "Date Added"):
        assert hardcoded not in builder
    assert "type={inputType(field, operator)}" in builder


def test_spa_magic_shelf_create_does_not_fetch_an_empty_id_and_mobile_rules_fit():
    queries = source("frontend/src/lib/queries.ts")
    css = source("frontend/src/pages/MagicShelf.module.css")
    assert "enabled: String(id).length > 0" in queries
    assert "@media (max-width: 600px)" in css
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto" in css
    assert ".ruleRow input { grid-column: 1 / 3; width: 100%; }" in css


def test_spa_exposes_permission_gated_reload_metadata_action():
    detail = source("frontend/src/pages/BookDetail.tsx")
    queries = source("frontend/src/lib/queries.ts")
    assert "useReloadMetadata(id)" in detail
    assert "me?.role?.edit" in detail
    assert "t('Reload metadata from disk')" in detail
    assert 'role="status"' in detail
    assert "/admin/book/${id}/reload_metadata" in queries


def test_detail_accessibility_contracts_are_semantic():
    detail = source("frontend/src/pages/BookDetail.tsx")
    assert 'role="progressbar"' in detail
    for attribute in ("aria-valuemin", "aria-valuemax", "aria-valuenow"):
        assert attribute in detail
    assert "aria-expanded={expanded}" in detail
    assert 'aria-controls="book-tags"' in detail


def test_customize_panel_restores_table_through_sidebar_visibility():
    sidebar = source("frontend/src/components/Sidebar.tsx")
    assert "v.list = me?.sidebar?.list !== false" in sidebar
    assert "setVis((current) => ({ ...current, list:" in sidebar
    assert "t('Show Table view')" in sidebar
    account = source("cps/api/account.py")
    assert "current_user.sidebar_view = view" in account


def test_login_methods_share_one_accessible_named_provider_group():
    login = source("frontend/src/pages/Login.tsx")
    assert 'role="group" aria-label={t(\'Login with\')}' in login
    assert "providers.map" in login and "{p.name}" in login
    assert "t('Magic link')" in login


def test_shelf_toolbar_wraps_inside_a_375px_viewport():
    css = source("frontend/src/pages/Shelf.module.css")
    assert ".manage" in css and "flex-wrap: wrap" in css
    assert "@media (max-width: 420px)" in css
    assert ".subRow, .manage { width: 100%; }" in css
