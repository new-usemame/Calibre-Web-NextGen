# SPDX-License-Identifier: GPL-3.0-or-later
"""Classic book-details rendering of hierarchical custom-column values.

The page must keep one assigned value per row, render each node of the trail as
its own cumulative-path link, and leave flat dot-containing columns atomic.
Hierarchical columns also live in their own full-width section after the
ordinary flex-wrapped metadata chips, with valid block-level list nesting.
"""
from datetime import datetime
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from tests.fixtures.detail_template import render_detail


def _column(column_id=1, datatype="text", name="Genre"):
    return SimpleNamespace(id=column_id, name=name, datatype=datatype)


def _page(values, *, hierarchical=True, datatype="text", extra_overrides=None):
    overrides = {
        "custom_column_1": [SimpleNamespace(value=value) for value in values],
    }
    overrides.update(extra_overrides or {})
    return render_detail(
        cc=[_column(datatype=datatype)],
        hierarchical_cc_ids={1} if hierarchical else set(),
        cc_browse_ids={1},
        entry_overrides=overrides,
    )


@pytest.mark.unit
def test_hierarchical_column_is_outside_the_ordinary_metadata_flex_row():
    page = BeautifulSoup(_page([
        "Computers.DB.Oracle",
        "Software Development.DBMS",
        "Computers",
    ], extra_overrides={
        "publishers": [SimpleNamespace(id=5, name="Acme Press")],
        "pubdate": datetime(2020, 1, 2),
    }), "html.parser")

    assert page.select(".book-metadata .hierarchy-values") == []
    assert page.select(".book-metadata .real_custom_columns") == []
    section = page.select_one(".book-hierarchical-metadata")
    assert section is not None
    # The section follows the ordinary metadata container in document order.
    html = str(page)
    assert html.index('class="book-metadata"') < html.index('class="book-hierarchical-metadata"')
    # Ordinary chips keep their compact flex-row placement.
    assert "Acme Press" in page.select_one(".book-metadata").get_text()
    assert "2020" in page.select_one(".book-metadata").get_text()
    assert "Acme Press" not in section.get_text()


@pytest.mark.unit
def test_each_assigned_value_is_its_own_row_with_cumulative_links():
    page = BeautifulSoup(_page([
        "Computers.DB.Oracle",
        "Software Development.DBMS",
        "Computers",
    ]), "html.parser")
    rows = page.select(".book-hierarchical-metadata .hierarchy-values > li")

    assert len(rows) == 3
    assert [link.get_text() for link in rows[0].select("a")] == [
        "Computers", "DB", "Oracle"]
    hrefs = [link["href"] for link in rows[0].select("a")]
    assert "category_path=Computers/" in hrefs[0]
    assert "category_path=Computers.DB/" in hrefs[1]
    assert "category_path=Computers.DB.Oracle/" in hrefs[2]
    assert all("column_id=1" in href for href in hrefs)

    assert [link.get_text() for link in rows[1].select("a")] == [
        "Software Development", "DBMS"]
    assert "category_path=Software Development.DBMS/" in rows[1].select("a")[1]["href"]

    # The independently assigned ancestor is not folded into its child.
    assert [link.get_text() for link in rows[2].select("a")] == ["Computers"]


@pytest.mark.unit
def test_hierarchy_list_is_not_nested_inside_a_span():
    page = BeautifulSoup(_page(["Computers.DB"]), "html.parser")
    value_list = page.select_one(".hierarchy-values")

    assert value_list is not None
    assert value_list.find_parent("span") is None
    assert value_list.find_parent("div") is not None


@pytest.mark.unit
def test_each_hierarchical_column_gets_its_own_full_width_row():
    page = BeautifulSoup(
        render_detail(
            cc=[_column(1), _column(2, name="Subject")],
            hierarchical_cc_ids={1, 2},
            cc_browse_ids={1, 2},
            entry_overrides={
                "custom_column_1": [SimpleNamespace(value="Computers.DB")],
                "custom_column_2": [SimpleNamespace(value="History.Ancient")],
            },
        ), "html.parser")
    chips = page.select(".book-hierarchical-metadata .hierarchical-meta-chip")

    assert len(chips) == 2
    assert "Genre" in chips[0].get_text()
    assert "Subject" in chips[1].get_text()
    assert [link.get_text() for link in chips[1].select("a")] == [
        "History", "Ancient"]


@pytest.mark.unit
def test_empty_segments_keep_the_helper_semantics():
    page = BeautifulSoup(_page(["Computers.."]), "html.parser")
    row = page.select_one(".hierarchy-values > li")

    links = row.select("a")
    assert [link.get_text() for link in links] == ["Computers"]
    assert "category_path=Computers/" in links[0]["href"]
    assert "Computers." not in row.get_text()


@pytest.mark.unit
def test_flat_dot_value_remains_one_atomic_link_in_ordinary_metadata():
    page = BeautifulSoup(_page(["778.3"], hierarchical=False), "html.parser")

    assert page.select(".book-hierarchical-metadata") == []
    links = page.select(".book-metadata a.hierarchy-crumb")
    assert [link.get_text() for link in links] == ["778.3"]
    assert "category_path=778.3/" in links[0]["href"]


@pytest.mark.unit
def test_hierarchical_value_without_browse_permission_stays_readable():
    page = BeautifulSoup(
        render_detail(
            cc=[_column()],
            hierarchical_cc_ids={1},
            cc_browse_ids=set(),
            entry_overrides={"custom_column_1": [SimpleNamespace(value="Computers.DB")]},
        ), "html.parser")
    row = page.select_one(".book-hierarchical-metadata .hierarchy-values > li")

    assert row.select("a") == []
    assert "Computers" in row.get_text()
    assert "DB" in row.get_text()


@pytest.mark.unit
def test_line_break_in_classic_path_remains_text_and_leaves_ancestor_linked():
    page = BeautifulSoup(_page(["History.Local\nArchives"]), "html.parser")
    row = page.select_one(".hierarchy-values > li")

    assert [link.get_text() for link in row.select("a")] == ["History"]
    assert "Local\nArchives" in row.get_text()
