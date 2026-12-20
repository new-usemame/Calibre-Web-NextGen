import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const css = (name: string) => readFileSync(new URL('../src/components/' + name, import.meta.url), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');

type Rule = { selectors: string[]; body: string; media: string[] };

/** Every style rule, with the at-rule preludes it sits in. */
function rules(source: string): Rule[] {
  const out: Rule[] = [];
  const stack: { prelude: string; body: string[] }[] = [{ prelude: '', body: [] }];
  let buf = '';
  for (const ch of source) {
    if (ch === '{') {
      const prelude = buf.trim();
      buf = '';
      if (prelude.startsWith('@')) stack.push({ prelude, body: [] });
      else stack.push({ prelude: 'rule ' + prelude, body: [] });
    } else if (ch === '}') {
      const done = stack.pop()!;
      if (done.prelude.startsWith('rule ')) {
        out.push({
          selectors: done.prelude.slice(5).split(',').map(s => s.trim()),
          body: buf,
          media: stack.filter(s => s.prelude.startsWith('@')).map(s => s.prelude.replace(/\s+/g, ' ')),
        });
      }
      buf = '';
    } else buf += ch;
  }
  return out;
}

function decl(rule: Rule | undefined, prop: string): string {
  if (!rule) return '';
  const m = rule.body.match(new RegExp('(?:^|;)\\s*' + prop + '\\s*:\\s*([^;]+)'));
  return m ? m[1].trim() : '';
}

const find = (list: Rule[], selector: string) => list.filter(r => r.selectors.includes(selector));

test('cover buttons (menu, Read now, Download) share one style with hover and pressed feedback', () => {
  const card = rules(css('BookCard.module.css'));
  for (const name of ['coverRead', 'coverDownload']) {
    assert.match(find(card, '.' + name)[0]?.body ?? '', /composes:\s*trigger from '\.\/BookCardActions\.module\.css'/, name);
  }
  const actions = rules(css('BookCardActions.module.css'));
  const base = decl(find(actions, '.trigger')[0], 'background');
  assert.ok(base, 'trigger has a default background');

  const hover = find(actions, '.trigger:hover');
  assert.equal(hover.length, 1, 'one .trigger:hover rule');
  assert.deepEqual(hover[0].media, ['@media (hover: hover)'], 'hover only applies on devices that hover');
  const hoverBg = decl(hover[0], 'background');
  assert.ok(hoverBg && hoverBg !== base, 'hover background differs from the default');

  const active = find(actions, '.trigger:active');
  assert.equal(active.length, 1, 'one .trigger:active rule');
  const activeBg = decl(active[0], 'background');
  assert.ok(activeBg && activeBg !== base && activeBg !== hoverBg, 'pressed background differs from default and hover');
  assert.match(decl(find(actions, '.trigger:focus-visible')[0], 'outline'), /\S/);
});

test('dark themes switch the cover icon to the dark on-accent label on hover and press', () => {
  const actions = rules(css('BookCardActions.module.css'));
  const dark = ':where(:root:not([data-theme="light"]):not([data-theme="sepia"]))';
  const hover = find(actions, dark + ' .trigger:hover');
  const active = find(actions, dark + ' .trigger:active');
  assert.equal(decl(hover[0], 'color'), 'var(--on-accent)');
  assert.deepEqual(hover[0].media, ['@media (hover: hover)']);
  assert.equal(decl(active[0], 'color'), 'var(--on-accent)');
  for (const r of actions) {
    if (r.selectors.some(s => /^\.trigger:(hover|active)$/.test(s))) {
      assert.equal(decl(r, 'color'), '', 'light and sepia keep the white icon');
    }
  }
});

test('the shelf drag handle (reading list selector on the card) gets the cover buttons hover and press', () => {
  const shelf = rules(css('ShelfDrag.module.css'));
  assert.match(find(shelf, '.handle')[0]?.body ?? '', /composes:\s*trigger from '\.\/BookCardActions\.module\.css'/);
  for (const r of shelf) {
    if (!r.selectors.some(s => s.includes('.handle') && /:(hover|active)\b/.test(s))) continue;
    for (const prop of ['background', 'border-color', 'color']) {
      assert.equal(decl(r, prop), '', 'the handle does not override the shared ' + prop + ' on ' + r.selectors.join(', '));
    }
  }
  assert.equal(decl(find(shelf, '.handle:active')[0], 'cursor'), 'grabbing');
  // .trigger sets cursor: pointer and comes later in the bundle, so the grab
  // cursor needs the doubled class to win.
  assert.equal(decl(find(shelf, '.handle.handle')[0], 'cursor'), 'grab', 'grab cursor beats the shared pointer cursor');
  const grabbing = shelf.filter(r => r.selectors.some(x => /^\.handle(\.handle)?:active$/.test(x)) && decl(r, 'cursor') === 'grabbing');
  assert.ok(grabbing.length, 'grabbing cursor while pressed or dragging');
});

test('shelf picker dialog rows show an accent tint on hover and a stronger one when pressed', () => {
  const shelf = rules(css('ShelfDrag.module.css'));
  const hoverRules = shelf.filter(r => r.selectors.includes('.dialog li button:hover'));
  const hover = hoverRules.filter(r => decl(r, 'background'));
  assert.equal(hover.length, 1, 'one hover background for the shelf rows');
  for (const r of hoverRules) assert.deepEqual(r.media, ['@media (hover: hover)'], 'hover only applies on devices that hover');
  assert.equal(decl(hover[0], 'background'), 'var(--shelf-row-hover)');
  const bar = hoverRules.filter(r => decl(r, 'box-shadow'));
  assert.equal(bar.length, 1, 'one left accent bar rule');
  assert.match(decl(bar[0], 'box-shadow'), /^inset 3px 0 0 var\(--accent\)$/, 'left accent bar drawn inside the row');
  const pressed = shelf.filter(r => r.selectors.includes('.dialog li button:active') && decl(r, 'background'));
  assert.equal(decl(pressed[0], 'background'), 'var(--shelf-row-press)');
  const tokens = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8');
  for (const name of ['shelf-row-hover', 'shelf-row-press']) {
    assert.match(tokens, new RegExp('--' + name + ':\\s*color-mix\\(in srgb, var\\(--accent\\)'), name + ' is an accent tint');
  }
});

test('format chooser options show hover, pressed and focus-visible states', () => {
  const actions = rules(css('BookCardActions.module.css'));
  assert.match(decl(find(actions, '.action:hover')[0], 'background'), /\S/);
  const pressed = decl(find(actions, '.action:active')[0], 'background');
  assert.ok(pressed, 'pressed option has a background');
  assert.notEqual(pressed, 'var(--border-strong)', 'border-strong is white in high-contrast, like the text');
  assert.notEqual(pressed, decl(find(actions, '.action:hover')[0], 'background'));
  assert.match(decl(find(actions, '.action:focus-visible')[0], 'outline'), /\S/);
});
