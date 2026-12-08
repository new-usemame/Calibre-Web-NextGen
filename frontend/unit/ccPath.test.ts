import assert from 'node:assert/strict';
import test from 'node:test';

import { ccNodeHref } from '../src/lib/ccPath.ts';

test('cc node links keep the dotted path and the dynamic column id', () => {
  assert.equal(ccNodeHref(1, 'Computers.DB'), '/cc/1?path=Computers.DB');
});

test('cc node links encode spaces and reserved characters exactly once', () => {
  assert.equal(
    ccNodeHref(7, 'Software Development'),
    '/cc/7?path=Software%20Development');
  assert.equal(ccNodeHref(3, 'A&B #1'), '/cc/3?path=A%26B%20%231');
});
