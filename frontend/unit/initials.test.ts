import assert from 'node:assert/strict';
import test from 'node:test';
import { initials } from '../src/lib/initials.ts';

test('a shelf name shortens to letters a reader can match to it', () => {
  assert.equal(initials('To read this winter'), 'TR');
  assert.equal(initials('  book   club '), 'BC');
  assert.equal(initials('Horror'), 'Ho');
  assert.equal(initials('📚 Classics'), '📚C');
  assert.equal(initials('小説'), '小説');
  assert.equal(initials(''), '');
});
