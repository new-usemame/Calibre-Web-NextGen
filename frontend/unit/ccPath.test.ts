import assert from 'node:assert/strict';
import test from 'node:test';

import { ccNodeHref, ccNodeHrefIfBrowsable } from '../src/lib/ccPath.ts';

test('cc node links keep the dotted path and the dynamic column id', () => {
  assert.equal(ccNodeHref(1, 'Computers.DB'), '/cc/1?path=Computers.DB');
});

test('cc node links encode spaces and reserved characters exactly once', () => {
  assert.equal(
    ccNodeHref(7, 'Software Development'),
    '/cc/7?path=Software%20Development');
  assert.equal(ccNodeHref(3, 'A&B #1'), '/cc/3?path=A%26B%20%231');
});

test('a browse link requires an explicit true permission', () => {
  assert.equal(
    ccNodeHrefIfBrowsable(1, 'Computers.DB', true),
    '/cc/1?path=Computers.DB');
});

test('missing or false permission fails closed', () => {
  assert.equal(ccNodeHrefIfBrowsable(1, 'Computers.DB', false), null);
  assert.equal(ccNodeHrefIfBrowsable(1, 'Computers.DB', undefined), null);
});
