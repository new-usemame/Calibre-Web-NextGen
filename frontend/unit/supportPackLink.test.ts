import assert from 'node:assert/strict';
import test from 'node:test';

import type { Me } from '../src/lib/api.ts';
import { canDownloadSupportPack, SUPPORT_PACK_URL } from '../src/lib/permissions.ts';

function account(role: Record<string, boolean>): Me {
  return { id: 1, name: 'support-probe', locale: 'en', theme: 'light', role };
}

test('only an administrator is offered the support pack', () => {
  assert.equal(canDownloadSupportPack(account({ admin: true })), true);
  assert.equal(canDownloadSupportPack(account({ admin: false, download: true, viewer: true })), false);
  assert.equal(canDownloadSupportPack(account({})), false);
  assert.equal(canDownloadSupportPack(undefined), false);
  assert.equal(canDownloadSupportPack(null), false);
});

test('the link targets the sanitised support pack endpoint, not the unredacted debug pack', () => {
  assert.equal(SUPPORT_PACK_URL, '/admin/debug/support-pack');
  assert.doesNotMatch(SUPPORT_PACK_URL, /^\/admin\/debug$/);
});
