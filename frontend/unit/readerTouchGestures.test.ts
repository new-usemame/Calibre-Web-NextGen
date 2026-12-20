import assert from 'node:assert/strict';
import { test } from 'node:test';
import { classifyGesture, tapZone } from '../src/lib/reader/touchGestures.ts';

test('a tap allows up to 10 px of movement and 300 ms', () => {
  assert.equal(classifyGesture(10, -10, 300), 'tap');
  assert.equal(classifyGesture(11, 0, 100), 'none');
  assert.equal(classifyGesture(0, 11, 100), 'none');
  assert.equal(classifyGesture(0, 0, 301), 'none');
  assert.equal(classifyGesture(0, 0, 120, false), 'none', 'returning to the start after a drag is not a tap');
});

test('a swipe must travel over 40 px with horizontal movement dominant', () => {
  assert.equal(classifyGesture(-41, 40, 100), 'right');
  assert.equal(classifyGesture(41, -40, 500), 'left');
  assert.equal(classifyGesture(40, 0, 100), 'none');
  assert.equal(classifyGesture(-41, 41, 100), 'none');
  assert.equal(classifyGesture(20, 80, 100), 'none');
});

test('the middle fifth toggles chrome between the two page-turn zones', () => {
  assert.equal(tapZone(155, 390), 'left');
  assert.equal(tapZone(156, 390), 'middle');
  assert.equal(tapZone(195, 390), 'middle');
  assert.equal(tapZone(234, 390), 'middle');
  assert.equal(tapZone(235, 390), 'right');
});
