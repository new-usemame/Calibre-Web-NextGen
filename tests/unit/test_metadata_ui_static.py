from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_metadata_description_apply_syncs_tinymce_to_textarea():
    js = (REPO_ROOT / "cps/static/js/get_meta.js").read_text(encoding="utf-8")

    assert 'var description = book.description || "";' in js
    assert 'tinymce.get("comments").setContent(description);' in js
    assert 'tinymce.get("comments").save();' in js


def test_metadata_apply_never_clears_authors_with_an_empty_provider_list():
    js = (REPO_ROOT / "cps/static/js/get_meta.js").read_text(encoding="utf-8")

    assert "if (incomingAuthors.length > 0)" in js
    assert '$("#authors").val(incomingAuthors.join(" & "));' in js


def test_metadata_result_button_is_apply_not_save():
    template = (REPO_ROOT / "cps/templates/book_edit.html").read_text(encoding="utf-8")

    assert '<button class="btn btn-default">{{_("Apply")}}</button>' in template


def test_custom_text_column_is_multiline_only_for_multiple_or_hierarchical():
    """Classic now matches the SPA's control choice.

    A flat single value (Dewey, LCC) is a one-line input; only a column holding
    several values or configured as a hierarchy gets the textarea.
    """
    template = (REPO_ROOT / "cps/templates/book_edit.html").read_text(encoding="utf-8")

    assert "{% if c.is_multiple or c.cc_picker_mode == 'hierarchical' %}" in template
    assert '<textarea class="form-control" rows="3" name="{{ field_id }}"' in template
    assert '<input type="text" class="form-control" name="{{ field_id }}"' in template
    # Both controls opt into the untouched-field omission in get_cc_tree.js.
    assert template.count("data-custom-column-text") == 2
