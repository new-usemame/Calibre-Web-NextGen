import { test, expect } from '@playwright/test';

test('Refresh library keeps a new arrival in server order', async ({ page }) => {
  let scanned = false;
  await page.route('**/cwa-library-refresh', route => route.fulfill({ json: { message: 'Scanning' } }));
  await page.route('**/cwa-library-refresh/messages', route => {
    scanned = true;
    return route.fulfill({ json: { messages: ['Scan complete'] } });
  });
  await page.route('**/api/v1/books?**', route => {
    if (new URL(route.request().url()).searchParams.has('filter')) return route.continue();
    const ids = scanned ? [1, 3, 2] : [1, 2];
    const items = ids.map(id => ({
      id, title: 'Scan book ' + id, authors: ['Author'], formats: ['EPUB'],
      read: false, archived: false, in_progress: id === 1,
    }));
    return route.fulfill({ json: { items, total: items.length, page: 1, per_page: 24 } });
  });

  await page.goto('/app');
  const cards = page.getByTestId('catalog-grid').locator('[data-book-id]');
  const order = () => cards.evaluateAll(nodes => nodes.map(node => node.getAttribute('data-book-id')));
  await expect.poll(order).toEqual(['1', '2']);
  await page.getByRole('button', { name: 'Refresh library', exact: true }).click();
  await expect.poll(order).toEqual(['1', '3', '2']);
});
