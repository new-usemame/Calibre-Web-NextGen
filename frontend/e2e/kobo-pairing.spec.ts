import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { assertNoHorizontalOverflow } from './utils';

const syncUrl = 'https://books.example.test/kobo/0123456789abcdef0123456789abcdef';
const serverUrl = 'https://books.example.test';

async function syncFeatures(page: Page, features: { kobo_sync: boolean; koreader_sync: boolean }) {
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    const me = await response.json();
    await route.fulfill({ response, json: {
      ...me,
      features: { ...(me.features ?? {}), ...features },
    } });
  });
}

async function enableKoboFeature(page: Page) {
  await syncFeatures(page, { kobo_sync: true, koreader_sync: true });
}

test('user generates settings, copies them, and confirms the first device check-in', async ({ page, context }) => {
  await enableKoboFeature(page);
  let generated = false;
  let checked = false;

  await page.route('**/api/v1/account/kobo-sync-token', async (route) => {
    if (route.request().method() === 'POST') generated = true;
    await route.fulfill({
      status: generated ? (route.request().method() === 'POST' ? 201 : 200) : 200,
      json: {
        user_id: 1,
        configured: generated,
        sync_url: generated ? syncUrl : null,
        server_url: serverUrl,
        is_localhost: false,
      },
    });
  });
  await page.route('**/api/annotations/devices?*', async (route) => {
    const devices = checked ? [{
      public_id: 'paired-kobo', label: 'Kitchen Kobo', type: 'kobo', model: 'Kobo Clara',
      firmware: '4.41', first_seen: '2026-08-30T18:00:00Z', last_seen: '2026-08-30T18:01:00Z',
      annotation_count: 0, inventory_count: 0, inventory_observed: null,
      storage_free: null, storage_total: null, storage_observed: null, active: true,
    }] : [];
    await route.fulfill({ json: { devices, limit: 100, offset: 0, total: devices.length } });
  });

  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.goto('/app/account/devices#kobo-pairing');
  const pairing = page.getByRole('region', { name: 'Pair a Kobo or KOReader' });
  await expect(pairing.getByRole('button', { name: 'Generate sync URL' })).toBeVisible();
  await pairing.getByRole('button', { name: 'Generate sync URL' }).click();

  await expect(pairing.getByText(syncUrl, { exact: true })).toBeVisible();
  await expect(pairing.getByText(`api_endpoint=${syncUrl}`, { exact: true })).toBeVisible();
  await expect(pairing.getByText(serverUrl, { exact: true })).toBeVisible();
  // A copy button must not squeeze the settings into a few characters per
  // line inside the desktop pairing columns. This also protects translations.
  for (const address of [syncUrl, serverUrl]) {
    const box = await pairing.getByText(address, { exact: true }).boundingBox();
    expect(box?.width, `readable address width for ${address}`).toBeGreaterThanOrEqual(160);
  }
  await expect(pairing).toContainText('.kobo/Kobo/Kobo eReader.conf');
  // The manual KOReader route stays one click away under the two easy ones.
  await pairing.getByText('Set up by hand', { exact: true }).click();
  await expect(pairing.getByRole('link', { name: 'Download the NextGen Sync plugin.' }))
    .toHaveAttribute('href', '/static/koplugin.zip');

  await pairing.getByRole('button', { name: 'Copy sync URL' }).click();
  await expect(pairing.getByRole('button', { name: 'Copied' })).toBeVisible();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(syncUrl);

  checked = true;
  await pairing.getByRole('button', { name: 'Check again' }).click();
  await expect(pairing.getByRole('status')).toContainText('Device seen: Kitchen Kobo');
  await expect(pairing.getByRole('status')).toContainText('Pairing is working.');

  // From the top: a field scrolled half under the sticky bar counts as too small.
  await page.evaluate(() => window.scrollTo(0, 0));
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag22aa'])
    .analyze();
  expect(results.violations.filter((violation) => (
    ['critical', 'serious'].includes(violation.impact || '')
  ))).toEqual([]);
  await assertNoHorizontalOverflow(page);
});

test('account distinguishes loading sources from an empty account', async ({ page }) => {
  let releaseDevices!: () => void;
  const devicesReady = new Promise<void>((resolve) => { releaseDevices = resolve; });
  await page.route('**/api/annotations/devices?*', async (route) => {
    await devicesReady;
    await route.fulfill({ json: { devices: [], limit: 100, offset: 0, total: 0 } });
  });
  try {
    await page.goto('/app/account');
    const sources = page.getByRole('region', { name: 'Devices and browsers' });
    await expect(sources.getByRole('status')).toBeVisible();
    await expect(sources.getByText('No devices or browser reading data yet.')).toHaveCount(0);
    releaseDevices();
    await expect(sources.getByText('No devices or browser reading data yet.')).toBeVisible();
  } finally {
    releaseDevices();
  }
});

test('account links directly to the SPA pairing section', async ({ page }) => {
  await enableKoboFeature(page);
  await page.route('**/api/annotations/devices?*', (route) => route.fulfill({ json: {
    devices: [], limit: 100, offset: 0, total: 0,
  } }));
  await page.goto('/app/account');
  const pair = page.getByRole('link', { name: 'Pair a Kobo or KOReader' });
  await expect(pair).toHaveAttribute('href', '/app/account/devices#kobo-pairing');
  await pair.click();
  const pairing = page.getByRole('region', { name: 'Pair a Kobo or KOReader' });
  await expect(pairing.getByRole('heading', { name: 'Pair a Kobo or KOReader' })).toBeInViewport();
  await expect(pairing.getByRole('heading', { name: 'Stock Kobo', exact: true })).toBeVisible();
  await expect(pairing.getByRole('heading', { name: 'KOReader', exact: true })).toBeVisible();
});

test('KOReader setup remains discoverable without stock Kobo sync or a token', async ({ page }) => {
  await syncFeatures(page, { kobo_sync: false, koreader_sync: true });
  await page.route('**/api/v1/account/kobo-sync-token', (route) => route.fulfill({ json: {
    user_id: 1,
    configured: false,
    sync_url: null,
    server_url: serverUrl,
    is_localhost: false,
  } }));
  await page.route('**/api/annotations/devices?*', (route) => route.fulfill({ json: {
    devices: [], limit: 100, offset: 0, total: 0,
  } }));

  await page.goto('/app/account/devices#kobo-pairing');
  const pairing = page.getByRole('region', { name: 'Pair a Kobo or KOReader' });
  await expect(pairing.getByRole('heading', {
    level: 3, name: 'KOReader', exact: true,
  })).toBeVisible();
  await expect(pairing.getByRole('button', { name: 'Download ready-made plugin' })).toBeVisible();
  await expect(pairing.getByLabel('Code on the e-reader')).toBeVisible();
  await expect(pairing.getByText(serverUrl, { exact: true })).toBeVisible();
  await expect(pairing.getByRole('button', { name: 'Copy server address' })).toBeVisible();
  await pairing.getByText('Set up by hand', { exact: true }).click();
  await expect(pairing.getByRole('link', { name: 'Download the NextGen Sync plugin.' }))
    .toHaveAttribute('href', '/static/koplugin.zip');
  await expect(pairing.getByRole('button', { name: 'Generate sync URL' })).toHaveCount(0);
  const disabled = pairing.getByRole('status').filter({ hasText: /^Kobo sync is not enabled on this server\./ });
  await expect(disabled).toBeVisible();
  // An administrator is sent straight to the setting that turns it on (#1040).
  await expect(disabled.getByRole('link', { name: 'Enable Kobo sync in Basic settings' }))
    .toHaveAttribute('href', /\/app\/admin\/server#config_kobo_sync$/);
});

test('a paired user can force a full Kobo sync, and cancelling sends nothing (#2334)', async ({ page }) => {
  await enableKoboFeature(page);
  await page.route('**/api/v1/account/kobo-sync-token', (route) => route.fulfill({ json: {
    user_id: 1, configured: true, sync_url: syncUrl, server_url: serverUrl, is_localhost: false,
  } }));
  await page.route('**/api/annotations/devices?*', (route) => route.fulfill({ json: {
    devices: [], limit: 100, offset: 0, total: 0,
  } }));
  const resets: string[] = [];
  await page.route('**/api/v1/account/kobo-full-sync', async (route) => {
    resets.push(route.request().method());
    await route.fulfill({ json: { user_id: 1, sync_entries_deleted: 12 } });
  });

  await page.goto('/app/account/devices#kobo-pairing');
  const pairing = page.getByRole('region', { name: 'Pair a Kobo or KOReader' });
  const force = pairing.getByRole('button', { name: 'Force full kobo sync' });
  await expect(force).toBeVisible();

  page.once('dialog', (dialog) => void dialog.dismiss());
  await force.click();
  await expect(pairing.getByText('Full sync requested.', { exact: false })).toHaveCount(0);
  expect(resets).toEqual([]);

  page.once('dialog', (dialog) => void dialog.accept());
  await force.click();
  await expect(pairing.getByRole('status').filter({ hasText: 'Full sync requested.' }))
    .toHaveText('Full sync requested. Sync your Kobo to receive your library again.');
  expect(resets).toEqual(['POST']);
});

test('an account without download permission is told its Kobo sync will be refused (#2807)', async ({ page }) => {
  await enableKoboFeature(page);
  let downloadAllowed = false;
  await page.route('**/api/v1/account/kobo-sync-token', (route) => route.fulfill({ json: {
    user_id: 1, configured: true, sync_url: syncUrl, server_url: serverUrl, is_localhost: false,
    download_allowed: downloadAllowed,
  } }));
  await page.route('**/api/annotations/devices?*', (route) => route.fulfill({ json: {
    devices: [], limit: 100, offset: 0, total: 0,
  } }));
  const notice = /can't download books, so its Kobo will be refused when it syncs/;

  await page.goto('/app/account/devices#kobo-pairing');
  const pairing = page.getByRole('region', { name: 'Pair a Kobo or KOReader' });
  await expect(pairing.getByRole('alert').filter({ hasText: notice })).toBeVisible();
  await expect(pairing.getByText(syncUrl, { exact: true })).toBeVisible();

  downloadAllowed = true;
  await page.reload();
  await expect(pairing.getByText(syncUrl, { exact: true })).toBeVisible();
  await expect(pairing.getByText(notice)).toHaveCount(0);
});
