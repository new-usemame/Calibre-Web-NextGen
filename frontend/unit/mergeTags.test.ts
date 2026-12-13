import assert from 'node:assert/strict';
import test from 'node:test';

import { mergeTags } from '../src/lib/mergeTags.ts';

/* #3132: applying a search result's tags used to wipe the book's own. */
test('fetched tags join the existing ones, once each and in the existing spelling', () => {
  assert.equal(mergeTags('To read, music', ['Music', 'Harmonicas']), 'To read, music, Harmonicas');
});

test('an empty field takes the fetched tags as they are', () => {
  assert.equal(mergeTags('', ['Comics, Manga', 'manga', ' ']), 'Comics, Manga');
});
