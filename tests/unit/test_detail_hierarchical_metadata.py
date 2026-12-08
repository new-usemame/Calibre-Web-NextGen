# SPDX-License-Identifier: GPL-3.0-or-later
"""Classic book-details rendering of hierarchical custom-column values.

The page must keep one assigned value per row, render each node of the trail as
its own cumulative-path link, and leave flat dot-containing columns atomic.
"""
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

from tests.fixtures.detail_template import render_detail


def _column(column_id=1, datatype="text", name="Genre"):
    return SimpleNamespace(id=column_id, name=name, datatype=datatype)


def _page(values, *, hierarchical=True, datatype="text"):
    return render_detail(
        cc=[_column(datatype=datatype)],
        hierarchical_cc_ids={1} if hierarchical else set(),
        cc_browse_ids={1},
        entry_overrides={"custom_column_1": [SimpleNamespace(value=value) for value in values]},
    )


@pytest.mark.unit
def test_each_assigned_value_is_its_own_row_with_cumulative_links():
    page = BeautifulSoup(_page([
        "Computers.DB.Oracle",
        "Software Development.DBMS",
        "Computers",
    ]), "html.parser")
    rows = page.select(".hierarchy-values > li")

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
def test_empty_segments_keep_the_helper_semantics():
    page = BeautifulSoup(_page(["Computers.."]), "html.parser")
    row = page.select_one(".hierarchy-values > li")

    links = row.select("a")
    assert [link.get_text() for link in links] == ["Computers"]
    assert "category_path=Computers/" in links[0]["href"]
    assert "Computers." not in row.get_text()


@pytest.mark.unit
def test_flat_dot_value_remains_one_atomic_link():
    page = BeautifulSoup(_page(["778.3"], hierarchical=False), "html.parser")

    assert page.select(".hierarchy-values") == []
    links = page.select("a.hierarchy-crumb")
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
    row = page.select_one(".hierarchy-values > li")

    assert row.select("a") == []
    assert "Computers" in row.get_text()
    assert "DB" in row.get_text()
