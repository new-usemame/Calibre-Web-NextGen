"""The per-book Hardcover switches, saved from both metadata editors (#1307)."""
import pytest

from cps import constants, ub
from tests.unit.koreader_library_world import LibraryWorld


@pytest.fixture
def world(monkeypatch, tmp_path):
    from cps import editbooks
    from cps.api import edit
    from cps.services import hardcover_exclusions as service

    world = LibraryWorld(monkeypatch, tmp_path)
    world.enable_web()
    if "edit-book" not in world.app.blueprints:
        world.app.register_blueprint(editbooks.editbook)
    world.add_user("admin").role |= constants.ROLE_ADMIN | constants.ROLE_EDIT
    world.add_user("editor").role |= constants.ROLE_EDIT
    world.add_user("reader")
    ub.session.commit()
    world.add_book(1, "Dune")
    monkeypatch.setattr(service.config, "config_columns_to_ignore", None, raising=False)
    for module in (edit, editbooks):
        monkeypatch.setattr(module, "calibre_db", world.cdb)

    def switch(*, annotations, progress):
        monkeypatch.setattr(service.config, "config_hardcover_annotations_sync", annotations, raising=False)
        monkeypatch.setattr(service.config, "hardcover_sync_enabled", lambda: progress, raising=False)

    world.switch = switch
    switch(annotations=True, progress=True)
    yield world
    world.close()


URL = "/api/v1/books/1/metadata"


def stored():
    ub.session.rollback()  # only what was committed counts
    row = ub.session.query(ub.HardcoverBookBlacklist).filter_by(book_id=1).first()
    return row and (bool(row.blacklist_annotations), bool(row.blacklist_reading_progress))


def test_an_editor_turns_a_switch_on_and_off_again(world):
    editor = world.browser("editor")
    assert editor.get(URL).get_json()["hardcover_exclusions"] == {
        "annotations": False, "reading_progress": False}

    body = editor.post(URL, json={"hardcover_exclusions": {
        "annotations": False, "reading_progress": True}}).get_json()
    assert "errors" not in body
    assert body["hardcover_exclusions"] == {"annotations": False, "reading_progress": True}
    assert stored() == (False, True)

    editor.post(URL, json={"hardcover_exclusions": {"annotations": False, "reading_progress": False}})
    assert stored() is None


def test_a_switch_that_is_not_offered_keeps_its_value(world):
    editor = world.browser("editor")
    editor.post(URL, json={"hardcover_exclusions": {"annotations": True, "reading_progress": True}})
    world.switch(annotations=False, progress=True)
    assert editor.get(URL).get_json()["hardcover_exclusions"] == {"reading_progress": True}

    editor.post(URL, json={"hardcover_exclusions": {"annotations": False, "reading_progress": False}})
    assert stored() == (True, False)


def test_nothing_is_offered_without_hardcover(world):
    world.switch(annotations=False, progress=False)
    editor = world.browser("editor")
    assert editor.get(URL).get_json()["hardcover_exclusions"] == {}
    editor.post(URL, json={"hardcover_exclusions": {"annotations": True}})
    assert stored() is None


def test_a_save_without_the_switches_leaves_them_alone(world):
    editor = world.browser("editor")
    editor.post(URL, json={"hardcover_exclusions": {"annotations": True}})
    editor.post(URL, json={})
    assert stored() == (True, False)


def test_bad_values_are_refused(world):
    editor = world.browser("editor")
    for bad in ("yes", {"annotations": "false"}, ["annotations"]):
        body = editor.post(URL, json={"hardcover_exclusions": bad}).get_json()
        assert "hardcover_exclusions" in body["errors"]
    assert stored() is None


def test_someone_without_the_edit_role_is_refused(world):
    answer = world.browser("reader").post(URL, json={"hardcover_exclusions": {"annotations": True}})
    assert answer.status_code == 403
    assert stored() is None


@pytest.mark.parametrize("offered,expected", [
    ({"annotations": True, "progress": False}, (True, False)),
    ({"annotations": False, "progress": True}, (False, True)),
])
def test_the_classic_form_saves_the_box_it_shows(world, monkeypatch, offered, expected):
    """With only highlight sync on, ticking the classic box used to do nothing."""
    from cps import editbooks

    monkeypatch.setattr(editbooks.helper, "update_dir_structure", lambda *a, **k: False)
    world.app.add_url_rule("/book/<int:book_id>", "web.show_book", lambda book_id: "")
    world.switch(**offered)
    box = "blacklist_annotations" if offered["annotations"] else "blacklist_reading_progress"
    answer = world.browser("editor").post("/admin/book/1", data={
        "title": "Dune", "authors": "Ann Author", box: "on"})
    assert answer.status_code == 302
    assert stored() == expected
