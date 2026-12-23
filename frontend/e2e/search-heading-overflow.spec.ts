import { test, expect } from '@playwright/test';

// The next page of books may still be loading when a test ends.
test.afterEach(({ page }) => page.unrouteAll({ behavior: 'ignoreErrors' }));

const query = 'a search text much wider than a phone '.repeat(3) + 'x'.repeat(80);

for (const found of [true, false]) {
  test(`a long search text wraps instead of widening the page (${found ? 'results' : 'no results'})`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 });
    if (found) {
      // Answer this search with the library's own books.
      await page.route(url => url.pathname.endsWith('/api/v1/books') && url.searchParams.has('search'), async route => {
        const url = new URL(route.request().url());
        url.searchParams.delete('search');
        await route.fulfill({ response: await route.fetch({ url: url.toString() }) });
      });
    }
    await page.goto(`/app?q=${encodeURIComponent(query)}`);
    const message = found ? page.getByTestId('catalog-count') : page.getByText('No results for', { exact: false });
    await expect(message).toContainText('much wider than a phone');
    const box = (await message.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(390);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
  });
}
