import type { Page } from '@playwright/test';
import { test, expect } from './fixtures';

/** The metadata provider list on the classic settings page (#1695). Nothing is
 * saved: the form's two values are read from the page. */

const PROVIDERS = [
  { id: 'google', name: 'Google Books', default_ingest_enabled: true, requires_ingest_opt_in: false },
  { id: 'openlibrary', name: 'Open Library', default_ingest_enabled: true, requires_ingest_opt_in: false },
  { id: 'goodreads', name: 'Goodreads', default_ingest_enabled: false, requires_ingest_opt_in: false },
  { id: 'e2e-new', name: 'New Provider', default_ingest_enabled: false, requires_ingest_opt_in: true },
];

async function open(page: Page) {
  await page.route('**/metadata/provider', (route) => route.fulfill({ json: PROVIDERS }));
  await page.goto('/cwa-settings');
  await expect(page.locator('.metadata-provider-item')).toHaveCount(PROVIDERS.length);
}

const stored = (page: Page) => page.evaluate(() => ({
  order: JSON.parse(document.querySelector<HTMLInputElement>('[name=metadata_provider_hierarchy]')!.value) as string[],
  enabled: JSON.parse(document.querySelector<HTMLInputElement>('[name=metadata_providers_enabled]')!.value) as Record<string, boolean>,
}));
const ids = (page: Page) => page.locator('.metadata-provider-item')
  .evaluateAll((items) => items.map((item) => (item as HTMLElement).dataset.providerId!));
const names = (page: Page) => page.locator('.metadata-provider-item label').allInnerTexts()
  .then((texts) => texts.map((text) => text.trim()));

test('unticking a provider keeps its place', async ({ page }) => {
  await open(page);
  const before = await names(page);
  const box = page.getByRole('checkbox', { name: 'Google Books' });
  await box.setChecked(true);
  await box.uncheck();
  expect(await names(page)).toEqual(before);
  await expect(page.locator('[data-provider-id=google]')).toHaveClass(/metadata-provider-off/);
  expect((await stored(page)).enabled.google).toBe(false);
  expect((await stored(page)).order).toEqual(await ids(page));
  await box.check();
  expect((await stored(page)).enabled.google).toBe(true);
});

test('a provider nobody chose stays undecided until it is ticked', async ({ page }) => {
  await open(page);
  const fresh = await stored(page);
  expect(fresh.order).not.toContain('e2e-new');
  expect(fresh.enabled).not.toHaveProperty('e2e-new');
  const box = page.getByRole('checkbox', { name: 'New Provider' });
  await expect(box).not.toBeChecked();
  await box.check();
  const chosen = await stored(page);
  expect(chosen.enabled['e2e-new']).toBe(true);
  expect(chosen.order).toContain('e2e-new');
});

test('changing the list settles the providers it shows as off', async ({ page }) => {
  await open(page);
  const start = await names(page);
  await page.getByRole('button', { name: `Move ${start[0]}` }).press('ArrowDown');
  const { enabled, order } = await stored(page);
  // Left undecided, they stayed on offer in manual searches (#1695).
  expect(enabled['e2e-new']).toBe(false);
  expect(order).toEqual(await ids(page));
});

test('a provider moves by its handle and by the arrow keys', async ({ page }) => {
  await open(page);
  const start = await names(page);
  const first = page.getByRole('button', { name: `Move ${start[0]}` });
  await first.press('ArrowDown');
  expect((await names(page)).slice(0, 2)).toEqual([start[1], start[0]]);
  await expect(first).toBeFocused();
  await first.press('ArrowUp');
  expect(await names(page)).toEqual(start);

  await first.scrollIntoViewIfNeeded();
  const from = (await first.boundingBox())!;
  const to = (await page.locator('.metadata-provider-item').nth(2).boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(from.x + 10, to.y + to.height - 4, { steps: 8 });
  await page.mouse.up();
  expect(await names(page)).toEqual([start[1], start[2], start[0], start[3]]);
  const { order } = await stored(page);
  expect(order.indexOf('google')).not.toBe(-1);
});

test('a list that fails to load leaves the saved settings alone', async ({ page }) => {
  await page.route('**/metadata/provider', (route) => route.fulfill({ status: 500, body: '' }));
  await page.goto('/cwa-settings');
  await expect(page.getByText('The metadata providers could not be loaded.')).toBeVisible();
  // A disabled field isn't sent, and the server keeps what it has.
  await expect(page.locator('[name=metadata_provider_hierarchy]')).toBeDisabled();
  await expect(page.locator('[name=metadata_providers_enabled]')).toBeDisabled();
});
