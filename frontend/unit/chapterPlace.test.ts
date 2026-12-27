import assert from 'node:assert/strict';
import test from 'node:test';
import { chapterPlace, type OpenPage } from '../src/lib/reader/chapterPlace.ts';

const entry = (label: string, href: string) => ({ label, href, subitems: [] });
const files = ['a', 'b', 'c'];
const at = (over: Partial<OpenPage>): OpenPage => ({
  file: 0, start: 1, end: 1, total: 10, lastFile: 2,
  fileOf: (href) => files.indexOf(href.split('#')[0]),
  pageOf: () => null, opensFile: async () => true, ...over,
});

test('a chapter that is one file counts to the end of the file', async () => {
  const toc = [entry('One', 'a'), entry('Two', 'b')];
  assert.deepEqual(await chapterPlace(toc, at({ start: 3, end: 4 })), { title: 'One', href: 'a', left: 6 });
  assert.deepEqual(await chapterPlace(toc, at({ end: 10, start: 10 })), { title: 'One', href: 'a', left: 0 });
});

test('chapters sharing a file count to where the next one starts', async () => {
  const toc = [entry('One', 'a#one'), entry('Two', 'a#two'), entry('Three', 'b')];
  const pageOf = (fragment: string) => ({ one: 1, two: 6 })[fragment] ?? null;
  assert.deepEqual(await chapterPlace(toc, at({ start: 2, end: 2, pageOf })), { title: 'One', href: 'a#one', left: 3 });
  assert.deepEqual(await chapterPlace(toc, at({ start: 6, end: 6, pageOf })), { title: 'Two', href: 'a#two', left: 4 });
});

test('no count when the chapter runs on into a file that is not laid out', async () => {
  assert.deepEqual(await chapterPlace([entry('One', 'a'), entry('Two', 'c')], at({})), { title: 'One', href: 'a', left: null });
  const midFile = [entry('One', 'a'), entry('Two', 'b#two')];
  assert.deepEqual(await chapterPlace(midFile, at({ opensFile: async () => false })), { title: 'One', href: 'a', left: null });
  assert.deepEqual(await chapterPlace([entry('One', 'a'), entry('Lost', 'x')], at({})), { title: 'One', href: 'a', left: null });
});
