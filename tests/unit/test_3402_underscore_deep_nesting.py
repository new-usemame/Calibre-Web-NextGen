"""Exercise the bundled underscore.js with the input of CVE-2026-27601 and the classic shelf templates."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
UNDERSCORE = ROOT / "cps/static/js/libs/underscore-umd-min.js"
DETAIL = ROOT / "cps/templates/detail.html"
NODE = shutil.which("node")
pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(NODE is None, reason="Node is needed to run the shipped underscore.js"),
]


def run(script, *args):
    done = subprocess.run(
        [NODE, "-e", "const _ = require(process.argv[1]);\n" + script, str(UNDERSCORE), *args],
        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_deeply_nested_data_does_not_exhaust_the_stack():
    result = run("""
const nest = () => {let value = []; for (let i = 0; i < 100000; i++) value = [value]; return value;};
console.log(JSON.stringify([_.flatten(nest()).length, _.isEqual(nest(), nest())]));
""")
    assert result == [0, True]


@pytest.mark.parametrize("name, link", [
    ("template-shelf-add", 'data-href="/add/1" data-remove-href="/remove/1" data-shelf-action="add"'),
    ("template-shelf-remove", 'data-href="/remove/1" data-add-href="/add/1" data-shelf-action="remove"'),
])
def test_the_shelf_templates_of_a_book_page_still_render(name, link):
    source = re.search(
        rf'<script type="text/template" id="{name}">(.*?)</script>', DETAIL.read_text(encoding="utf-8"), re.S)[1]
    html = run("""
console.log(JSON.stringify(_.template(process.argv[2])({add: '/add/1', remove: '/remove/1', content: 'Rabbits &amp; hats'})));
""", source)
    assert link in html
    assert "Rabbits &amp; hats" in html
