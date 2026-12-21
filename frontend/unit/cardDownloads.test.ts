import assert from 'node:assert/strict';
import test from 'node:test';

import type { Me } from '../src/lib/api.ts';
import { cardDownloads } from '../src/lib/permissions.ts';

function account(role: Record<string, boolean>): Me {
  return { id: 1, name: 'role-probe', locale: 'en', theme: 'light', role };
}

const reader = account({ download: true, viewer: true });

test('a card offers one download per format, each on the gated download route', () => {
  assert.deepEqual(cardDownloads(reader, { id: 7, formats: ['EPUB', 'PDF'] }), [
    { format: 'EPUB', href: '/download/7/epub' },
    { format: 'PDF', href: '/download/7/pdf' },
  ]);
});

test('download does not depend on the viewer role or a readable format', () => {
  const downloadOnly = account({ download: true, viewer: false });
  assert.deepEqual(cardDownloads(downloadOnly, { id: 3, formats: ['AZW3'] }), [
    { format: 'AZW3', href: '/download/3/azw3' },
  ]);
  assert.deepEqual(cardDownloads(reader, { id: 4, formats: ['MOBI'] }).map(d => d.format), ['MOBI']);
  assert.deepEqual(cardDownloads(reader, { id: 5, formats: ['M4B'] }).map(d => d.format), ['M4B']);
});

test('a card offers no download without the role, a session, membership or a file', () => {
  const book = { id: 9, formats: ['EPUB'] };
  assert.deepEqual(cardDownloads(undefined, book), []);
  assert.deepEqual(cardDownloads(null, book), []);
  assert.deepEqual(cardDownloads(account({ download: false, viewer: true }), book), []);
  assert.deepEqual(cardDownloads(account({ download: true, anonymous: true }), book), []);
  assert.deepEqual(cardDownloads(reader, { ...book, in_my_library: false }), []);
  assert.equal(cardDownloads(reader, { ...book, in_my_library: false, accessible_via_public_shelf: true }).length, 1);
  assert.deepEqual(cardDownloads(reader, { id: 9, formats: [] }), []);
  assert.equal(cardDownloads(reader, { ...book, in_my_library: true }).length, 1);
});
