import test from 'node:test';
import assert from 'node:assert/strict';
import { bookmarksOnPage, inReadingOrder } from '../src/lib/reader/pageBookmarks.ts';

const at = (id: number, cfi: string) => ({ id, cfi, chapter: '', excerpt: '', percentage: null });
const place = (file: number, paragraph: number, offset = 0) => `epubcfi(/6/${file}!/4/${paragraph}/1:${offset})`;

test('a bookmark belongs to the page its words are on, whatever size the page is', () => {
  const marks = [at(1, place(4, 10)), at(2, place(4, 20, 35)), at(3, place(6, 2))];
  const ids = (start: string, end: string) => bookmarksOnPage(marks, { start, end }).map((m) => m.id);
  assert.deepEqual(ids(place(4, 10), place(4, 14)), [1]);
  assert.deepEqual(ids(place(4, 2), place(4, 30)), [1, 2]);
  assert.deepEqual(ids(place(4, 12), place(4, 20, 35)), [], 'the next page starts there');
  assert.deepEqual(ids(place(6, 2), place(6, 2)), [3], 'a page of one picture');
  assert.deepEqual(bookmarksOnPage([at(4, 'epubcfi(nonsense')], { start: place(4, 2), end: place(4, 30) }), []);
});

test('the list is in reading order', () => {
  const marks = [at(1, place(12, 2)), at(2, place(4, 8)), at(3, place(4, 2, 7))];
  assert.deepEqual(inReadingOrder(marks).map((m) => m.id), [3, 2, 1]);
});
