import test from 'node:test';
import assert from 'node:assert/strict';
import { inSavedOrder, slotForPoint } from '../src/lib/dragSort.ts';

// Two columns, 100 apart, rows 60 apart; the last row holds one card.
const centers = [0, 1, 2, 3, 4].map((i) => ({ x: (i % 2) * 100, y: Math.floor(i / 2) * 60 }));

test('a dragged card takes the slot it is nearest to, across and down', () => {
  assert.equal(slotForPoint(centers, 10, 5), 0);
  assert.equal(slotForPoint(centers, 70, 5), 1);
  assert.equal(slotForPoint(centers, 95, 50), 3);
  // Past the end, in the empty cell and far above: still a real slot.
  assert.equal(slotForPoint(centers, 20, 900), 4);
  assert.equal(slotForPoint(centers, 100, -500), 1);
});

test('a list the order was not made for keeps every item, unplaced ones last', () => {
  const items = [{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }];
  assert.deepEqual(inSavedOrder(items, [9, 3, 1]).map((i) => i.id), [3, 1, 2, 4]);
});
