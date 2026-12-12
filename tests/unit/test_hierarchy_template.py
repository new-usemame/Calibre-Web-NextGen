# -*- coding: utf-8 -*-

#  This file is part of the Calibre-Web (https://github.com/janeczku/calibre-web)
#    Copyright (C) 2024 Calibre-Web contributors
#
#  This program is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program. If not, see <http://www.gnu.org/licenses/>.

"""Render tests for the hierarchy Jinja macros.

Guards the `breadcrumbs` data shape contract: the macro expects a *list of
trails*, where each trail is a list of (name, path) tuples. Regression test
for the "too many values to unpack" 500 errors.
"""

import os
import unittest

from jinja2 import Environment, FileSystemLoader

from cps import hierarchy

TEMPLATE_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             os.pardir, os.pardir)
# NextGen fork collapses themes into cps/templates/, so the macros live at:
MACROS = 'cps/templates/macros/hierarchy.html'


def fake_url_for(endpoint, **kwargs):
    parts = [endpoint] + ['%s=%s' % (k, v) for k, v in sorted(kwargs.items())]
    return '/' + '/'.join(parts)


def _environment():
    env = Environment(loader=FileSystemLoader(TEMPLATE_ROOT), autoescape=True)
    env.globals['url_for'] = fake_url_for
    env.filters['breadcrumb_trail'] = hierarchy.breadcrumb_trail
    env.filters['classic_hierarchy_route_path'] = hierarchy.classic_route_path
    return env


def render_breadcrumbs(trails, col_id=1):
    env = _environment()
    tpl = env.from_string(
        "{%% from '%s' import hierarchy_breadcrumbs %%}"
        "{{ hierarchy_breadcrumbs(breadcrumbs, col_id) }}" % MACROS)
    return tpl.render(breadcrumbs=trails, col_id=col_id)


def render_value_list(values, col_id=1, browsable=True):
    env = _environment()
    tpl = env.from_string(
        "{%% from '%s' import hierarchy_value_list %%}"
        "{{ hierarchy_value_list(values, col_id, browsable) }}" % MACROS)
    return tpl.render(values=values, col_id=col_id, browsable=browsable)


class TestBreadcrumbMacro(unittest.TestCase):

    def test_single_trail_wrapped_in_list(self):
        """Shape used by web.render_cc_category(): [[...one trail...]]"""
        html = render_breadcrumbs([[('Genre', ''), ('Computers', 'Computers')]])
        self.assertEqual(html.count('<nav'), 1)
        self.assertIn('>Genre</a>', html)
        self.assertIn('>Computers</a>', html)
        # root crumb links to the column root (category_path='')
        self.assertIn('category_path=', html)

    def test_multiple_trails(self):
        """Shape used for books with several hierarchical values."""
        trails = [
            [('Genre', ''), ('Computers', 'Computers')],
            [('Genre', ''), ('Fiction', 'Fiction')],
        ]
        html = render_breadcrumbs(trails)
        self.assertEqual(html.count('<nav'), 2)

    def test_bare_pairs_degrade_gracefully(self):
        """A bare list of (name, path) pairs (wrong shape) must not raise;
        the macro degrades to rendering each pair as a single-crumb trail."""
        html = render_breadcrumbs([('Genre', ''), ('Computers', 'Computers')])
        self.assertIn('>Genre</a>', html)
        self.assertIn('>Computers</a>', html)


class TestValueListMacro(unittest.TestCase):

    def test_one_list_row_per_assigned_value_and_cumulative_links(self):
        html = render_value_list(
            ['Computers.DB.Oracle', 'Software Development.DBMS'], col_id=4)
        self.assertEqual(html.count('<li>'), 2)
        self.assertEqual(html.count('<ul'), 1)
        # Cumulative paths, not bare labels.
        self.assertIn('category_path=Computers', html)
        self.assertIn('category_path=Computers.DB', html)
        self.assertIn('category_path=Computers.DB.Oracle', html)
        self.assertIn('category_path=Software Development', html)
        self.assertIn('category_path=Software Development.DBMS', html)
        self.assertIn('column_id=4', html)
        self.assertIn('&gt;', html)

    def test_empty_segments_keep_the_helper_meaning(self):
        html = render_value_list(['Computers..'])
        self.assertEqual(html.count('<li>'), 1)
        self.assertIn('>Computers</a>', html)
        # No invented nodes for the empty segments.
        self.assertNotIn('Computers.</a>', html)
        self.assertNotIn('Computers..</a>', html)

    def test_independent_parent_and_child_values_are_not_deduplicated(self):
        html = render_value_list(['Computers', 'Computers.DB'])
        self.assertEqual(html.count('<li>'), 2)

    def test_non_browsable_values_stay_readable_without_links(self):
        html = render_value_list(['Computers.DB'], browsable=False)
        self.assertNotIn('<a ', html)
        self.assertIn('Computers', html)
        self.assertIn('DB', html)


if __name__ == '__main__':
    unittest.main()
