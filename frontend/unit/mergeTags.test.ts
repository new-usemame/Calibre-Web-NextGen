import assert from 'node:assert/strict';
import test from 'node:test';

import { groupTags, mergeTags } from '../src/lib/mergeTags.ts';

/* #3132: applying a search result's tags used to wipe the book's own. */
test('fetched tags join the existing ones, once each and in the existing spelling', () => {
  assert.equal(mergeTags('To read, music', ['Music', 'Harmonicas']), 'To read, music, Harmonicas');
});

test('an empty field takes the fetched tags as they are', () => {
  assert.equal(mergeTags('', ['Comics, Manga', 'manga', ' ']), 'Comics, Manga');
});

/* #1403 */
test('fetched tags are split into the library\'s own, in its spelling, and new ones', () => {
  assert.deepEqual(groupTags(['music', 'Comics, Manga', 'Harmonicas'], ['Music', 'manga']),
    { inLibrary: ['Music', 'manga'], fresh: ['Comics', 'Harmonicas'] });
  assert.deepEqual(groupTags([]), { inLibrary: [], fresh: [] });
});
