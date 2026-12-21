import { expect, test } from '@playwright/test';

test('Select all and Done fit together and advanced search has a way back', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 });
  await page.route('**/api/v1/books?**', route => route.fulfill({ json: {
    items: [{ id: 1, title: 'Example', authors: ['Author'], formats: ['EPUB'] }],
    total: 540, page: 1, per_page: 24,
  } }));
  await page.goto('/app');
  await page.getByTitle('Select multiple').click();
  const all = page.getByRole('button', { name: 'Select all 540 books' });
  const done = page.getByRole('button', { name: 'Done', exact: true });
  await expect(all).toBeVisible();
  for (const width of [375, 320]) {
    await page.setViewportSize({ width, height: 780 });
    const a = (await all.boundingBox())!;
    const b = (await done.boundingBox())!;
    expect(a.x + a.width).toBeLessThan(b.x);
    expect(a.y).toBe(b.y);
    expect(b.x + b.width).toBeLessThanOrEqual(width);
    expect(await all.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await done.click();
  await page.getByRole('button', { name: 'Search the library' }).click();
  await page.getByRole('search').getByRole('link', { name: 'Advanced search' }).click();
  await expect(page.getByTestId('advanced-search-form')).toBeVisible();
  await page.getByRole('link', { name: 'Back to library' }).click();
  await expect(page.getByTestId('catalog-toolbar')).toBeVisible();
});

test('a matching query leaves Upload beside the title and the count above the grid', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 });
  await page.route('**/api/v1/books?**', route => route.fulfill({ json: {
    items: [{ id: 1, title: 'Example', authors: ['Christopher'], formats: ['EPUB'] }],
    total: 1, page: 1, per_page: 24,
  } }));
  await page.goto('/app?q=christopher');
  const count = page.getByTestId('catalog-count');
  await expect(count).toContainText('christopher');
  const title = (await page.getByRole('heading', { name: 'Your Library' }).boundingBox())!;
  const upload = (await page.getByRole('link', { name: 'Upload books', exact: true }).boundingBox())!;
  expect(upload.y).toBeLessThan(title.y + title.height);
  const bar = (await page.getByTestId('catalog-toolbar').boundingBox())!;
  const label = (await count.boundingBox())!;
  expect(label.y).toBeGreaterThanOrEqual(bar.y + bar.height);
  expect(label.y + label.height).toBeLessThanOrEqual((await page.getByTestId('catalog-grid').boundingBox())!.y);
});

for (const status of ['success', 'error', 'busy']) {
  test(`refresh shows temporary ${status} feedback`, async ({ page }) => {
    await page.route('**/cwa-library-refresh', route => route.fulfill({ json: {} }));
    await page.route('**/cwa-library-refresh/messages', route => route.fulfill({
      json: { status, messages: ['Classic message 🔄'] },
    }));
    await page.goto('/app');
    const refresh = page.getByTitle('Refresh library');
    await refresh.click();
    await expect(refresh).toBeDisabled();
    const toast = page.getByRole('status').filter({ hasText: /Library refresh/ });
    await expect(toast).toHaveText(status === 'success' ? 'Library refreshed'
      : status === 'busy' ? 'Library refresh already in progress' : 'Library refresh failed');
    await expect(refresh).toBeEnabled();
    await expect(refresh.locator('.lucide-check')).toHaveCount(status === 'success' ? 1 : 0);
    await expect(toast).toHaveCount(0);
    await expect(refresh.locator('.lucide-refresh-cw')).toBeVisible();
  });
}
