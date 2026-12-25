import assert from 'node:assert/strict';
import test from 'node:test';

import { savedShelfOrder, saveShelfOrder } from '../src/lib/magicShelfSort.ts';

test('only an order somebody picked keeps a shelf from opening in its own', () => {
  const store = new Map<string, string>();
  (globalThis as { localStorage?: unknown }).localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => store.set(key, value),
    removeItem: (key: string) => store.delete(key),
  };
  // Older versions wrote "new" by themselves for every shelf that was opened.
  store.set('cwng:magic-shelf-sort:1', 'new');
  store.set('cwng:magic-shelf-sort:2', 'abc');
  assert.equal(savedShelfOrder('1'), null);
  assert.equal(savedShelfOrder('2'), 'abc');
  saveShelfOrder('1', 'new');
  assert.equal(savedShelfOrder('1'), 'new');
  saveShelfOrder('2', null);
  assert.equal(savedShelfOrder('2'), null);
});
