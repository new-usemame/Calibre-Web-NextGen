import test from 'node:test';
import assert from 'node:assert/strict';
import { endReview, neighbours, readReview, recordOutcome, startReview, tally } from '../src/lib/reviewQueue.ts';

function memory() {
  const held = new Map<string, string>();
  return {
    getItem: (key: string) => held.get(key) ?? null,
    setItem: (key: string, value: string) => void held.set(key, value),
    removeItem: (key: string) => void held.delete(key),
  };
}

test('a review walks its books in the order they were picked', () => {
  const store = memory();
  assert.equal(startReview([7, 3, 9], '/shelf/2?sort=new', store), '/book/7/edit?review');
  const queue = readReview(3, store)!;
  assert.deepEqual(neighbours(queue, 3), { position: 2, previous: 7, next: 9 });
  assert.equal(neighbours(queue, 9).next, undefined);
  assert.equal(queue.returnTo, '/shelf/2?sort=new');
});

test('a book outside the selection, a finished review and damaged storage are no review', () => {
  const store = memory();
  startReview([7], '/', store);
  assert.equal(readReview(8, store), null);
  endReview(store);
  assert.equal(readReview(7, store), null);
  store.setItem('cwng-metadata-review', '{');
  assert.equal(readReview(7, store), null);
});

test('going back and skipping a saved book still counts it as saved', () => {
  const store = memory();
  startReview([7, 3], '/', store);
  recordOutcome(7, 'saved', store);
  recordOutcome(7, 'skipped', store);
  assert.deepEqual(tally(recordOutcome(3, 'skipped', store)!), { saved: 1, skipped: 1 });
});
