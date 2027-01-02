"""Kobo subtitle from any custom column, with text before and after it (#3498)."""
from datetime import datetime
from types import SimpleNamespace

from cryptography.fernet import Fernet
import pytest

from cps import admin, config_sql, constants, db, kobo, ub
from cps.api import admin_server
from tests.unit.koreader_library_world import LibraryWorld

pytestmark = pytest.mark.unit
PAGES, HOURS, TAGS, READ_AT, LEGACY_SUB, FLAG, NOTES = range(913498, 913505)


@pytest.fixture
def world(monkeypatch, tmp_path):
    specs = (
        (PAGES, "pages", "Pages", "int", False),
        (HOURS, "hours", "Hours", "float", False),
        (TAGS, "moods", "Moods", "text", True),
        (READ_AT, "read_at", "Read date", "datetime", False),
        (LEGACY_SUB, "subtitle", "Subtitle", "text", False),
        (FLAG, "finished", "Finished", "bool", False),
        (NOTES, "notes", "Notes", "comments", False),
    )
    new = [SimpleNamespace(id=cid, datatype=kind) for cid, _, _, kind, _ in specs if cid not in db.cc_classes]
    if new:
        db.CalibreDB.setup_db_cc_classes(new)
    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    world.add_user("admin").role |= constants.ROLE_ADMIN
    ub.session.commit()
    world.add_book(1, "Dune")
    for cid, label, name, kind, multiple in specs:
        world.session.add(db.CustomColumns(
            id=cid, label=label, name=name, datatype=kind, mark_for_delete=False,
            editable=True, display="{}", is_multiple=multiple, normalized=kind == "text"))
    world.session.commit()
    for mod in (kobo, admin):
        monkeypatch.setattr(mod, "calibre_db", world.cdb)
    world.set_subtitle = lambda col, before="", after="": (
        monkeypatch.setattr(kobo.config, "config_kobo_subtitle_cc", col, raising=False),
        monkeypatch.setattr(kobo.config, "config_kobo_subtitle_prefix", before, raising=False),
        monkeypatch.setattr(kobo.config, "config_kobo_subtitle_suffix", after, raising=False),
    )
    world.set_subtitle(0)
    yield world
    world.close()


def _set_cc(world, column_id, value):
    book = world.session.get(db.Books, 1)
    cls = db.cc_classes[column_id]
    if hasattr(cls, "book"):
        world.session.add(cls(book=1, value=value))
    else:
        getattr(book, f"custom_column_{column_id}").append(cls(value=value))
    world.session.commit()
    world.session.expire_all()
    return world.session.get(db.Books, 1)


def test_number_tags_and_date_with_words(world):
    world.set_subtitle(PAGES, "Length: ", " páginas")
    assert kobo.get_subtitle(_set_cc(world, PAGES, 320)) == "Length: 320 páginas"
    world.set_subtitle(PAGES, "Length:", "páginas")
    assert kobo.get_subtitle(_set_cc(world, PAGES, 320)) == "Length: 320 páginas"
    world.set_subtitle(PAGES, "(", ")")
    assert kobo.get_subtitle(_set_cc(world, PAGES, 320)) == "(320)"
    _set_cc(world, TAGS, "Sci-Fi")
    world.set_subtitle(TAGS)
    assert kobo.get_subtitle(_set_cc(world, TAGS, "Classic")) == "Sci-Fi, Classic"
    world.set_subtitle(READ_AT)
    assert kobo.get_subtitle(_set_cc(world, READ_AT, datetime(2025, 4, 9, 18, 30))) == "2025-04-09"


def test_zero_and_empty_produce_no_subtitle(world):
    world.set_subtitle(PAGES, "p. ", " pages")
    assert kobo.get_subtitle(world.session.get(db.Books, 1)) == ""
    assert kobo.get_subtitle(_set_cc(world, PAGES, 0)) == ""
    world.set_subtitle(HOURS, after=" h")
    assert kobo.get_subtitle(_set_cc(world, HOURS, 0.0)) == ""


def test_float_whole_and_short_decimal(world):
    world.set_subtitle(HOURS, after=" pages")
    assert kobo.get_subtitle(_set_cc(world, HOURS, 320.0)) == "320 pages"
    world.session.query(db.cc_classes[HOURS]).delete()
    world.set_subtitle(HOURS, after=" h")
    assert kobo.get_subtitle(_set_cc(world, HOURS, 12.50)) == "12.5 h"


def test_deleted_column_returns_empty_without_error(world):
    book = _set_cc(world, PAGES, 320)
    world.set_subtitle(PAGES, after=" pages")
    world.session.query(db.CustomColumns).filter_by(id=PAGES).delete()
    world.session.commit()
    assert kobo.get_subtitle(book) == ""


def test_none_choice_keeps_legacy_subtitle_column(world):
    world.set_subtitle(0, after=" pages")
    assert kobo.get_subtitle(_set_cc(world, LEGACY_SUB, "A Novel of Arrakis")) == "A Novel of Arrakis"


def test_leading_space_in_text_after_survives_saving(world, monkeypatch):
    config_sql._Base.metadata.create_all(world.engine)
    key = Fernet.generate_key()
    config_sql.load_configuration(world.session, key)
    cfg = config_sql.ConfigSQL()
    cfg.init_config(world.session, key, SimpleNamespace(certfilepath="", keyfilepath="", ip_address=""))
    cfg.config_kobo_sync = True
    cfg.save()
    for mod in (admin, admin_server):
        monkeypatch.setattr(mod, "config", cfg)
    monkeypatch.setattr(admin.content_server, "configuration_identity", lambda: None)
    monkeypatch.setattr(admin.content_server, "setting", lambda _name: False)

    browser = world.browser("admin")
    sections = browser.get("/api/v1/admin/server").get_json()["sections"]
    fields = {f["key"]: f for s in sections if s["key"] == "kobo" for f in s["fields"]}
    offered = {opt["value"] for opt in fields["config_kobo_subtitle_cc"]["options"]}
    assert str(PAGES) in offered and str(FLAG) not in offered and str(NOTES) not in offered
    resp = browser.post("/api/v1/admin/server", json={"values": {
        "config_kobo_subtitle_cc": str(PAGES),
        "config_kobo_subtitle_prefix": " (",
        "config_kobo_subtitle_suffix": " pages",
    }})
    assert resp.status_code == 200
    assert (cfg.config_kobo_subtitle_cc, cfg.config_kobo_subtitle_prefix, cfg.config_kobo_subtitle_suffix) == (
        PAGES, " (", " pages"
    )
