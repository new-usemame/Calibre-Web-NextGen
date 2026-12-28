import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { assertNoHorizontalOverflow } from './utils';

const device = {
  public_id: 'device-1', label: 'Libra Colour', type: 'kobo', model: 'Kobo Libra Colour',
  firmware: '4.45.23684', first_seen: '2026-08-01T12:00:00', last_seen: '2026-08-09T12:00:00',
  annotation_count: 312, active: true,
};

test('device manager keeps its heading while loading and can retry a failed list', async ({ page }) => {
  let release!: () => void;
  const ready = new Promise<void>(resolve => { release = resolve; });
  let recovered = false;
  await page.route('**/api/annotations/devices?*', async route => {
    await ready;
    if (!recovered) await route.fulfill({ status: 503, json: { error: 'unavailable' } });
    else await route.fulfill({ json: { devices: [device], total: 1, limit: 100, offset: 0 } });
  });
  try {
    await page.goto('/app/account/devices');
    await expect(page.getByRole('heading', { name: 'Devices and browsers', exact: true })).toBeVisible();
    await expect(page.getByRole('status', { name: 'Loading' })).toBeVisible();
    await expect(page.getByText('No devices or browser reading data yet.')).toHaveCount(0);
    release();
    await expect(page.getByRole('alert').filter({ hasText: 'Could not load devices and browsers.' })).toBeVisible({ timeout: 15000 });
    recovered = true;
    await page.getByRole('button', { name: 'Try again', exact: true }).click();
    await expect(page.getByRole('link', { name: device.label, exact: true })).toBeVisible();
    await expect(page.getByText('Could not load devices and browsers.', { exact: true })).toHaveCount(0);
  } finally { release(); }
});

test('reader sources separate browsers and distinguish missing from empty inventory', async ({ page }) => {
  const physical = { ...device, origin_annotation_count: 19, annotation_count: 0,
    inventory_count: 0, inventory_observed: null };
  const browser = { ...physical, public_id: 'browser-1', type: 'webreader', kind: 'webreader',
    label: 'Browser', model: 'CWNG web reader', browser_identity: 'account',
    origin_annotation_count: 2 };
  await page.route('**/api/annotations/devices?*', route => route.fulfill({ json: {
    devices: [physical, browser], total: 2, limit: 100, offset: 0,
  } }));
  let observed = false;
  await page.route('**/api/annotations/devices/device-1/inventory?*', route => route.fulfill({ json: {
    books: [], total: 0, limit: 200, offset: 0,
    observed_at: observed ? '2026-09-08T12:00:00Z' : null,
  } }));
  await page.goto('/app/account/devices');
  const browsers = page.getByRole('region', { name: 'Browser reading source' });
  await expect(browsers.getByRole('link', { name: 'Browser', exact: true })).toBeVisible();
  await expect(browsers.getByRole('listitem')).toHaveCount(1);
  await expect(browsers).toContainText('Every browser you sign in with shares one place in each book.');
  await page.getByRole('link', { name: device.label, exact: true }).click();
  const library = page.getByRole('region', { name: 'Device library' });
  await expect(library.getByRole('status')).toHaveText('This device has not reported its inventory yet.');
  observed = true;
  await page.reload();
  await expect(library.getByRole('status')).toHaveText('No books were reported in the latest device inventory.');
  await assertNoHorizontalOverflow(page);
  const scan = await new AxeBuilder({ page }).include('main').analyze();
  expect(scan.violations.filter(v => ['critical', 'serious'].includes(v.impact ?? ''))).toEqual([]);
});

async function stubDevices(page: import('@playwright/test').Page, fixture = device) {
  let current = { ...fixture };
  let restored = 0;
  await page.route('**/api/annotations/devices?*', async (route) => {
    if (route.request().method() === 'GET') {
      const devices = current.active ? [current] : [];
      await route.fulfill({ json: { devices, limit: 100, offset: 0, total: devices.length } });
    } else await route.continue();
  });
  await page.route('**/api/annotations/devices/device-1/delete-preflight', route => route.fulfill({
    json: { origin_count: 4, assigned_count: 2 },
  }));
  await page.route('**/api/annotations/devices/device-1', async (route) => {
    if (route.request().method() === 'PATCH') {
      current = { ...current, label: (await route.request().postDataJSON()).label };
      await route.fulfill({ json: current });
    } else if (route.request().method() === 'DELETE') {
      current = { ...current, active: false };
      await route.fulfill({ json: { device: current, origin_count: 4, assigned_count: 2 } });
    } else await route.continue();
  });
  await page.route('**/api/annotations/devices/device-1/restore', async (route) => {
    restored += 1;
    current = { ...current, active: true };
    await route.fulfill({ json: { device: current, restored_assignment_count: 2, assignment_conflict_count: 0 } });
  });
  return { restored: () => restored };
}

test('a device is renamed and, after a counted confirmation, removed on its own page; the list offers Undo', async ({ page }) => {
  const calls = await stubDevices(page);
  await page.goto('/app/account/devices');
  await page.getByRole('link', { name: 'Libra Colour', exact: true }).click();
  const rename = page.getByRole('button', { name: 'Rename Libra Colour' });
  await rename.click();
  const input = page.getByRole('textbox', { name: 'Device name' });
  await input.press('Escape');
  await expect(rename).toBeFocused();
  await rename.click();
  await input.fill('Travel Kobo');
  await input.press('Enter');
  await expect(page.getByRole('heading', { name: 'Travel Kobo', level: 1 })).toBeVisible();

  const remove = page.locator('#main').getByRole('button', { name: 'Remove device', exact: true }).first();
  await remove.click();
  const dialog = page.getByRole('alertdialog', { name: 'Remove Travel Kobo?' });
  await expect(dialog).toContainText('4 annotations were made on this source');
  await expect(dialog).toContainText('2 annotations assigned to this source');
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(remove).toBeFocused();
  await remove.click();
  await dialog.getByRole('button', { name: 'Remove device' }).click();
  await expect(page).toHaveURL(/\/account\/devices$/);
  await expect(page.locator('#main').getByText('Travel Kobo removed.')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Travel Kobo', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Undo' }).click();
  await expect(page.getByRole('link', { name: 'Travel Kobo', exact: true })).toBeVisible();
  expect(calls.restored()).toBe(1);
  await page.reload();
  await expect(page.getByRole('link', { name: 'Travel Kobo', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Undo' })).toHaveCount(0);
});

test('failed device changes explain the failure and retain a working retry', async ({ page }) => {
  await stubDevices(page);
  // Fail each wire operation once; the original handlers provide the retry.
  for (const [path, method] of [
    ['device-1', 'PATCH'], ['device-1/delete-preflight', 'GET'],
    ['device-1', 'DELETE'], ['device-1/restore', 'POST'],
  ]) {
    let failed = false;
    await page.route(`**/api/annotations/devices/${path}`, async route => {
      if (!failed && route.request().method() === method) {
        failed = true;
        await route.fulfill({ status: 503, json: { error: 'Temporarily unavailable' } });
      } else await route.fallback();
    });
  }
  await page.goto('/app/account/devices/device-1');
  await page.getByRole('button', { name: 'Rename Libra Colour' }).click();
  const input = page.getByRole('textbox', { name: 'Device name' });
  await input.fill('Travel Kobo');
  await input.press('Enter');
  await expect(page.getByRole('alert').filter({ hasText: 'Could not rename' })).toBeVisible();
  await expect(input).toHaveValue('Travel Kobo');
  await input.press('Enter');
  await expect(page.getByRole('heading', { name: 'Travel Kobo', level: 1 })).toBeVisible();

  const remove = page.locator('#main').getByRole('button', { name: 'Remove device', exact: true }).first();
  await remove.click();
  await expect(page.getByRole('alert').filter({ hasText: 'Could not load removal details' })).toBeVisible();
  await expect(page.getByRole('alertdialog')).toHaveCount(0);
  await remove.click();
  const dialog = page.getByRole('alertdialog');
  await dialog.getByRole('button', { name: 'Remove device', exact: true }).click();
  await expect(dialog.getByRole('alert')).toContainText('Could not remove');
  await dialog.getByRole('button', { name: 'Remove device', exact: true }).click();
  const undo = page.getByRole('button', { name: 'Undo', exact: true });
  await undo.click();
  await expect(page.getByRole('alert').filter({ hasText: 'Could not restore' })).toBeVisible();
  await undo.click();
  await expect(page.getByRole('link', { name: 'Travel Kobo', exact: true })).toBeVisible();
});

test('device manager keeps long source names readable without narrow-screen overflow', async ({ page }, testInfo) => {
  await stubDevices(page, { ...device, label: 'ReadingCompanion'.repeat(4) });
  if (testInfo.project.name === 'desktop') await page.setViewportSize({ width: 320, height: 844 });
  await page.goto('/app/account/devices');
  await expect(page.getByRole('heading', { name: 'Devices and browsers' })).toBeVisible();
  await expect(page.getByRole('main')).toHaveCount(1);
  const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag22aa']).analyze();
  expect(results.violations.filter((v) => ['critical', 'serious'].includes(v.impact || ''))).toEqual([]);
  await assertNoHorizontalOverflow(page);
});

test('device inventory renders one bounded window and reports the true total', async ({ page }) => {
  const inventoryRequestUrls: URL[] = [];
  await page.route('**/api/annotations/devices?*', (route) => route.fulfill({ json: {
    devices: [{ ...device, inventory_count: 5000, inventory_observed: '2026-08-09T12:00:00' }],
    limit: 100, offset: 0, total: 1,
  } }));
  await page.route('**/api/annotations/devices/device-1/inventory?*', (route) => {
    inventoryRequestUrls.push(new URL(route.request().url()));
    return route.fulfill({ json: {
      observed_at: '2026-08-09T12:00:00',
      limit: 200,
      offset: 0,
      total: 5000,
      books: Array.from({ length: 5000 }, (_, index) => ({
        book_id: index + 1,
        lpath: `Books/${String(index).padStart(4, '0')}.epub`,
        checksum: index.toString(16).padStart(32, '0'),
        size: index,
        mtime: index,
      })),
    } });
  });

  await page.goto('/app/account/devices/device-1');
  const inventory = page.getByRole('region', { name: 'Device library' });
  await expect(inventory.getByRole('status')).toHaveText(
    'Showing 200 of 5000 books from the latest device inventory.',
  );
  await expect(inventory.getByRole('listitem')).toHaveCount(200);
  await expect(inventory.getByRole('link')).toHaveCount(200);
  const deleteGeometry = await inventory.getByRole('button', { name: 'Delete from device' })
    .evaluateAll((buttons) => {
      const first = buttons[0].getBoundingClientRect();
      const second = buttons[1].getBoundingClientRect();
      return { height: first.height, neighborGap: second.top - first.bottom };
    });
  expect(deleteGeometry.height).toBeGreaterThanOrEqual(44);
  expect(deleteGeometry.neighborGap).toBeGreaterThanOrEqual(24);
  expect(inventoryRequestUrls).toHaveLength(1);
  expect(inventoryRequestUrls[0].searchParams.get('limit')).toBe('200');
  expect(inventoryRequestUrls[0].searchParams.get('offset')).toBe('0');
  await inventory.getByRole('button', { name: 'Next' }).click();
  await expect.poll(() => inventoryRequestUrls[inventoryRequestUrls.length - 1]
    ?.searchParams.get('offset')).toBe('200');
  // The pager unmounts while the next window loads. Focus must not fall back to
  // <body>: it lands on the new window's status, in view below the sticky bar.
  const status = inventory.getByRole('status');
  await expect(status).toBeFocused();
  const statusTop = await status.evaluate((element) => element.getBoundingClientRect().top);
  const barBottom = await page.locator('header').first()
    .evaluate((element) => element.getBoundingClientRect().bottom);
  expect(statusTop).toBeGreaterThanOrEqual(barBottom);
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag22aa'])
    .analyze();
  expect(results.violations.filter((violation) => (
    ['critical', 'serious'].includes(violation.impact || '')
  ))).toEqual([]);
});

test('account summary makes the e-reader manager discoverable', async ({ page }) => {
  await page.route('**/api/annotations/devices?*', route => route.fulfill({ json: {
    devices: [{ ...device, annotation_count: 1 }, { ...device, public_id: 'browser-1', label: 'Browser', type: 'webreader',
      origin_annotation_count: 1, annotation_count: 0 }], total: 2, limit: 100, offset: 0,
  } }));
  await page.goto('/app/account');
  const card = page.getByRole('region', { name: 'Devices and browsers' });
  const physical = card.getByRole('listitem').filter({ hasText: 'Libra Colour' });
  await expect(physical).toContainText('1 annotation assigned to this source');
  const browser = card.getByRole('listitem').filter({ hasText: 'Browser' });
  await expect(browser).toContainText('1 annotation from this source');
  await expect(card.getByRole('link')).toHaveCount(2);
  await card.getByRole('link', { name: 'Manage devices and browsers' }).click();
  await expect(page).toHaveURL(/\/app\/account\/devices$/);
  await expect(page.getByRole('heading', { name: 'Devices and browsers', exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Browser', exact: true })).toBeVisible();
});

test('account summary can retry a failed device list', async ({ page }) => {
  let available = false;
  await page.route('**/api/annotations/devices?*', route => available
    ? route.fulfill({ json: { devices: [device], total: 1, limit: 100, offset: 0 } })
    : route.fulfill({ status: 503, json: { error: 'unavailable' } }));
  await page.goto('/app/account');
  const card = page.getByRole('region', { name: 'Devices and browsers' });
  await expect(card.getByRole('alert')).toHaveText('Could not load devices and browsers.', { timeout: 15000 });
  available = true;
  await card.getByRole('button', { name: 'Try again', exact: true }).click();
  await expect(card.getByRole('listitem').filter({ hasText: 'Libra Colour' })).toBeVisible();
  await expect(card.getByRole('alert')).toHaveCount(0);
  await expect(card.getByRole('button', { name: 'Try again', exact: true })).toHaveCount(0);
});

test('device manager owns pairing instead of sending users to the classic account page', async ({ page }) => {
  await stubDevices(page);
  await page.goto('/app/account/devices');
  await page.getByRole('button', { name: 'Pair another e-reader' }).click();
  await expect(page.getByRole('heading', { name: 'Pair a Kobo or KOReader' })).toBeVisible();
  await expect(page.getByText('Manage your Kobo sync URL in the classic account page.')).toHaveCount(0);
  await expect(page.locator('a[href="/me"]')).toHaveCount(0);
});
