# SPDX-License-Identifier: GPL-3.0-or-later
"""Text that duplicates.js writes on the page must go through gettext.

The pop-ups, button labels and scan notices of the classic duplicates page were
English strings inside the script, so they stayed English in every language.
The script also recognised a running scan by the English name of its task, so
in other languages the page never showed a scan that was already running.

The page is rendered here with the letters of every translation replaced, and
the shipped script then runs in Node through every button and every outcome:
whatever is still readable never reached gettext.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "cps" / "static" / "js" / "duplicates.js"
NODE = shutil.which("node")

pytestmark = [
    pytest.mark.unit,
    pytest.mark.skipif(NODE is None, reason="node not available"),
]

HARNESS = r"""
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));

const shown = [], unread = new Set(), handlers = {}, nodes = {};
let reply = {}, tasks = [], statusListener;

function node(key) {
  return nodes[key] = nodes[key] || {key, html: '', text: '', attrs: {}, data: {}, checked: false, visible: false};
}
function $(target) {
  if (typeof target === 'string' && target.startsWith('<')) shown.push(target);
  const el = typeof target === 'string' ? node(target) : target;
  const api = {
    ready(fn) { fn(); },
    on(event, selector, fn) { handlers[(fn ? selector : el.key) + ' ' + event] = fn || selector; return api; },
    click(fn) { return api.on('click', fn); },
    text(value) { if (value === undefined) return el.text; el.text = String(value); shown.push(el.text); return api; },
    html(value) { if (value === undefined) return el.html; el.html = String(value); shown.push(el.html); return api; },
    after(value) { shown.push(value); return api; },
    attr(name, value) { if (name === 'title') shown.push(value); return api; },
    data(name, value) { if (value === undefined) return el.data[name]; el.data[name] = value; return api; },
    is(what) { return what === ':checked' ? el.checked : el.visible; },
    show() { el.visible = true; return api; },
    hide() { el.visible = false; return api; },
    val() { return el.value; },
    each() { return api; },
    hasClass() { return false; },
    length: 1,
  };
  for (const name of ['addClass', 'removeClass', 'prop', 'css', 'modal', 'fadeOut', 'find', 'closest',
                      'parent', 'remove', 'empty', 'appendTo']) api[name] = () => api;
  return api;
}
$.ajax = (options) => {
  if (reply.status) options.error({status: reply.status, responseJSON: reply.body}, 'error', '');
  else options.success(reply.body);
  if (options.complete) options.complete();
};
$.getJSON = (url, done) => done(tasks);
$.each = (list, fn) => { for (let i = 0; i < list.length; i++) if (fn(i, list[i]) === false) break; };

const page = {location: {pathname: '/duplicates', reload() {}}, cwaDuplicatesI18n: {}};
const document = {key: 'document', addEventListener(name, fn) { statusListener = fn; }};
new Function('window', input.texts)(page);
Object.keys(page.cwaDuplicatesI18n).forEach((key) => unread.add(key));
page.cwaDuplicatesI18n = new Proxy(page.cwaDuplicatesI18n, {
  get(texts, key) {
    if (!(key in texts)) throw new Error('duplicates.html does not define ' + String(key));
    unread.delete(key);
    return texts[key];
  },
});

const quiet = {log() {}, warn() {}, error() {}};
const load = () => new Function('$', 'window', 'document', 'location', 'alert', 'console', 'setTimeout',
  'setInterval', 'clearInterval', input.script)(
  $, page, document, page.location, (message) => shown.push(message), quiet, () => 0, () => 1, () => 0);
const fire = (name, element) => handlers[name].call(element || node(name.split(' ')[0]), {
  stopPropagation() {}, preventDefault() {},
});
const click = (selector, ...replies) => {
  for (const next of replies) { reply = next; fire(selector + ' click'); }
};
const ok = (body) => ({body: {success: true, ...body}});
const refused = {body: {success: false}};
const broken = {status: 500};

new Function('load', 'fire', 'click', 'ok', 'refused', 'broken', 'node', 'setTasks', 'status', input.steps)(
  load, fire, click, ok, refused, broken, node, (list) => { tasks = list; },
  (detail) => statusListener({detail}));
process.stdout.write(JSON.stringify({shown, unread: [...unread], scanning: page.CWADuplicateScanActive}));
"""

EVERY_OUTCOME = r"""
const group = {title: '1', author: '2', kept_book_id: 3, kept_book_timestamp: '4', kept_book_formats: ['5'],
               deleted_books_info: [{id: 6, timestamp: '7', formats: ['8']}]};
const counts = {resolved_count: 1, kept_count: 1, deleted_count: 1};
load();

// Two notices about results found elsewhere: the second updates the first.
status({count: 1});
status({count: 2});

click('.merge-selected-btn', broken);
click('#delete_selected', broken);
for (const value of ['1', '2']) fire('.book-checkbox change', {value, checked: true});
click('.merge-selected-btn', ok({books: ['1', '2']}), broken);
click('#delete_selected', ok({books: ['1', '2']}), broken);
click('#merge_selected_confirm', ok(), refused, broken);
click('#delete_selected_confirm', ok(), refused, broken);

// Dismiss, show again, then both ways to fail.
click('.dismiss-duplicate-btn', ok({count: 1}), ok({count: 1}), {body: {success: false, error: '9'}}, broken);

click('#preview_resolution', ok({preview: [group], ...counts}), refused, broken);
click('#execute_resolution', ok());
click('#execute_resolution_confirm', ok(counts), refused, broken);

click('#trigger_scan', ok({count: 2}), ok(), {body: {success: false, error: '9'}}, broken,
      {status: 409, body: {blocked: true}});
setTasks([{task_id: 7, stat: 1, taskMessage: '', progress: '0 %'}]);
click('#trigger_scan', ok({queued: true, task_id: 7}));
load();
setTasks([{task_id: 7, stat: 0, taskMessage: '', progress: '50 %'}]);
click('#trigger_scan', ok({queued: true, task_id: 7}));
"""


def _texts(gettext):
    env = Environment(
        autoescape=True,
        extensions=["jinja2.ext.i18n", "jinja2.ext.do"],
        loader=ChoiceLoader([
            DictLoader({"layout.html": "{% block js %}{% endblock %}"}),
            FileSystemLoader(ROOT / "cps" / "templates"),
        ]),
    )
    env.install_gettext_callables(gettext, lambda s, p, n: "", newstyle=True)
    env.globals["url_for"] = lambda *args, **kwargs: "/x"
    page = env.get_template("duplicates.html").render()
    return "\n".join(re.findall(r"<script>(.*?)</script>", page, re.S))


def _run(steps, gettext):
    result = subprocess.run(
        [NODE, "-e", HARNESS],
        input=json.dumps({
            "script": SCRIPT.read_text(encoding="utf-8"),
            "texts": _texts(gettext),
            "steps": steps,
        }),
        capture_output=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _without_letters(message):
    """Replace the letters of a translation, but keep its %(name)s placeholders."""
    return re.sub(r"(%\(\w+\)s)|[A-Za-z]", lambda m: m.group(1) or "#", message)


def test_no_text_bypasses_gettext():
    result = _run(EVERY_OUTCOME, _without_letters)

    # A text nobody read means a pop-up that the steps above did not open.
    assert result["unread"] == []
    visible = [re.sub(r"<[^>]*>|&\w+;", " ", text) for text in result["shown"]]
    assert [text for text in visible if re.search(r"[A-Za-z]{2}", text)] == []


def test_translations_cannot_add_markup():
    result = _run(EVERY_OUTCOME, lambda message: "<b>" + message)

    popups = "".join(text for text in result["shown"] if "glyphicon" in text or "<div" in text)
    assert "&lt;b&gt;" in popups
    assert "<b>" not in popups


@pytest.mark.parametrize("name", ["Duplicate scan", "Recherche de doublons"])
def test_running_scan_is_recognised_by_its_translated_name(name):
    steps = "setTasks([{task_id: 7, stat: 2, taskMessage: %s, progress: '50 %%'}]); load();"

    def gettext(message):
        return name if message == "Duplicate scan" else message

    assert _run(steps % json.dumps(name + ": 50"), gettext)["scanning"] is True
    assert _run(steps % json.dumps("Convert: 50"), gettext)["scanning"] is False
