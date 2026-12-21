import test from 'node:test';
import assert from 'node:assert/strict';
import { selectionNeedsAdding } from '../src/lib/bulkOwnership.ts';

const mine = { id: 1, in_my_library: true };
const missing = { id: 2, in_my_library: false };

test('on a shared shelf only a selection with a missing book is one to add (#2719)', () => {
  assert.equal(selectionNeedsAdding([1], [mine, missing], true), false);
  assert.equal(selectionNeedsAdding([1, 2], [mine, missing], true), true);
});

test('selecting unloaded books on a shelf the reader fully owns keeps the usual actions', () => {
  assert.equal(selectionNeedsAdding([1, 99], [mine], true), false);
  assert.equal(selectionNeedsAdding([1, 99], [mine, missing], true), true);
});

test('the whole archive takes unloaded books as missing, and an unmarked list is left alone', () => {
  assert.equal(selectionNeedsAdding([1, 99], [mine]), true);
  assert.equal(selectionNeedsAdding([1, 99], [{ id: 1 }]), false);
});
