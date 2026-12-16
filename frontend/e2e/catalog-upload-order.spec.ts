import { test, expect } from '@playwright/test';

// #2353: return to a title-sorted, multi-page snapshot after an insertion
// on page one. The catalog can see the import before the next watcher poll.
for (const [depth, first] of [
  ['all pages', 'watcher'],
  ['all pages', 'catalog'],
  ['two pages', 'catalog'],
  ['one page', 'catalog'],
  ['two pages', 'pending'],
  ['two pages', 'partial batch'],
] as const) {
  test(`Upload → Back preserves title order (${depth}, ${first === 'catalog' || first === 'watcher' ? first + ' first' : first})`, async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem('cwng:library-sort-v2', 'abc');
      localStorage.setItem('cwng:catalog-rows-v1', '2');
      // Drive pagination only through Load more.
      window.IntersectionObserver = class {
        observe() {}
        unobserve() {}
        disconnect() {}
        takeRecords() { return []; }
      } as unknown as typeof IntersectionObserver;
    });
    // Keep every card within the virtual grid window on narrow screens.
    const initialCount = (page.viewportSize()?.width ?? 1280) < 600 ? 19 : 51;
    const ids = Array.from({ length: initialCount }, (_, i) => i + 1);
    let size = 0;
    let returnedPage = 0;
    let queued = false;
    let probes = 0;
    const files = first === 'partial batch' ? ['arrival.epub', 'later.epub'] : ['arrival.epub'];
    await page.route('**/api/v1/books?**', async route => {
      const params = new URL(route.request().url()).searchParams;
      if (params.has('filter')) return route.continue();
      const n = Number(params.get('page'));
      const per = Number(params.get('per_page'));
      if (per === 1) {
        probes++;
        // Hold the watcher's count at the pre-import value unless it wins the race.
        return route.fulfill({ json: { items: [], total: first === 'watcher' ? ids.length : initialCount, page: 1, per_page: 1 } });
      }
      expect(params.get('sort')).toBe('abc');
      if (queued) returnedPage = n;
      size = per;
      const items = ids.slice((n - 1) * per, n * per).map(id => ({
        id, title: id === 52 ? 'Book 04a' : 'Book ' + String(id).padStart(2, '0'),
        authors: ['Author'], formats: ['EPUB'], read: false, archived: false,
      }));
      await route.fulfill({ json: { items, total: ids.length, page: n, per_page: per } });
    });
    await page.route('**/api/v1/upload', route => {
      queued = true;
      if (first !== 'pending') ids.splice(4, 0, 52);
      return route.fulfill({ json: { queued: files, errors: [] } });
    });
    await page.goto('/app');
    const cards = page.getByTestId('catalog-grid').locator('[data-book-id]');
    const order = () => cards.evaluateAll(nodes => nodes.map(node => Number(node.getAttribute('data-book-id'))));
    const more = page.getByRole('button', { name: 'Load more', exact: true });
    const loadAll = async () => {
      await expect(cards.first()).toBeVisible();
      for (let count = size; count < ids.length; count += size) {
        await more.click();
        await expect(cards).toHaveCount(Math.min(count + size, ids.length));
      }
      await expect.poll(order).toEqual(ids);
    };
    await expect(cards.first()).toBeVisible();
    if (depth === 'all pages') await loadAll();
    if (depth === 'two pages') {
      await more.click();
      await expect(cards).toHaveCount(2 * size);
    }
    await page.getByRole('link', { name: /upload books/i }).first().click();
    if (first === 'catalog' || first === 'partial batch') await page.clock.install();
    await page.getByLabel('Choose books to upload').setInputFiles(files.map(name => ({
      name, mimeType: 'application/epub+zip', buffer: Buffer.from('simulated ingest'),
    })));
    if (first === 'watcher') await expect(page.getByText('1 of 1 imported', { exact: true })).toBeVisible();
    await page.getByRole('link', { name: 'Back to library', exact: true }).click();
    if (first === 'pending') {
      // No growth yet. Ordinary Back must keep both pages.
      await expect.poll(() => returnedPage).toBe(2);
      await expect.poll(order).toEqual(ids.slice(0, 2 * size));
      return;
    }
    await expect.poll(order).toEqual(ids.slice(0, size));
    await loadAll();
    if (first === 'catalog' || first === 'partial batch') {
      // Only a complete batch should stop polling and prevent a second reset.
      const before = probes;
      await page.clock.runFor(6_100);
      if (first === 'partial batch') await expect.poll(() => probes).toBeGreaterThan(before);
      else expect(probes).toBe(before);
      await expect.poll(order).toEqual(ids);
    }
  });
}
