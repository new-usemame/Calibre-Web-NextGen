import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const css = (name: string) => readFileSync(new URL('../src/components/' + name, import.meta.url), 'utf8')
  .replace(/\/\*[\s\S]*?\*\//g, '');

/** Declarations of the first rule that starts with this selector. */
function rule(source: string, selector: string): string {
  const at = source.search(new RegExp('(^|[}\\n])\\s*' + selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*[,{]'));
  if (at < 0) return '';
  const open = source.indexOf('{', at);
  return source.slice(open + 1, source.indexOf('}', open));
}

test('cover buttons (menu, Read now, Download) share one style with hover and pressed feedback', () => {
  const card = css('BookCard.module.css');
  for (const name of ['coverRead', 'coverDownload']) {
    assert.match(rule(card, '.' + name), /composes:\s*trigger from '\.\/BookCardActions\.module\.css'/, name);
  }
  const actions = css('BookCardActions.module.css');
  assert.match(rule(actions, '.trigger:hover'), /background:/);
  assert.match(rule(actions, '.trigger:active'), /background:/);
  assert.notEqual(rule(actions, '.trigger:hover').trim(), rule(actions, '.trigger:active').trim());
  assert.match(rule(actions, '.trigger:focus-visible'), /outline:/);
});

test('format chooser options show hover, pressed and focus-visible states', () => {
  const actions = css('BookCardActions.module.css');
  assert.match(rule(actions, '.action:hover'), /background:/);
  assert.match(rule(actions, '.action:active'), /background:/);
  assert.match(rule(actions, '.action:focus-visible'), /outline:/);
});
