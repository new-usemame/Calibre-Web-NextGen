import { test, expect, type Page } from '@playwright/test';

/*
 * #1308: most sources don't say how big their covers are, so the size has to
 * come from the loaded picture. Route-mocked: no provider traffic.
 */

const svg = (width: number, height: number) =>
  `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="100%" height="100%" fill="#357"/></svg>`;

async function serveCovers(page: Page) {
  await page.route('https://covers.test/**', (route) => {
    const [, width, height] = /(\d+)x(\d+)/.exec(route.request().url())!;
    return route.fulfill({ contentType: 'image/svg+xml', body: svg(Number(width), Number(height)) });
  });
}

async function firstBook(page: Page) {
  await page.goto('/app/');
  return page.evaluate(async () => {
    const r = await fetch('/api/v1/books?per_page=1', { headers: { Accept: 'application/json' } });
    return r.ok ? (await r.json()).items?.[0]?.id ?? null : null;
  });
}

test('the cover editor measures covers whose source sent no size', async ({ page }) => {
  const id = await firstBook(page);
  test.skip(!id, 'seed has no books');
  await serveCovers(page);
  const cover = (name: string, size: string) => ({
    source_id: name, source_name: name, cover_url: `https://covers.test/${size}.svg`,
    candidate_id: name, title: name, authors: [], year: '1999',
  });
  await page.route('**/cover/candidates*', (route) => route.fulfill({ json: {
    candidates: [cover('Big source', '1200x1800'), cover('Small source', '300x450')],
    providers: [], query: 'x',
  } }));

  await page.goto(`/app/book/${id}/cover`);
  const big = page.getByRole('button', { name: /Big source/ });
  const small = page.getByRole('button', { name: /Small source/ });
  await expect(big).toContainText('1200×1800 · 1999');
  await expect(big).not.toContainText('Low-res');
  await expect(small).toContainText('300×450');
  await expect(small).toContainText('Low-res');

  await small.click();
  const dialog = page.getByRole('dialog', { name: 'Replace cover?' });
  await expect(dialog).toContainText('300×450 · Low-res');
});

test('metadata search results show the size of their cover', async ({ page }) => {
  const id = await firstBook(page);
  test.skip(!id, 'seed has no books');
  await serveCovers(page);
  await page.route('**/metadata/search*', (route) => route.fulfill({ json: { results: [
    { title: 'Large one', authors: ['A'], cover: 'https://covers.test/1000x1500.svg', identifiers: {}, source: { id: 'openlibrary' } },
    { title: 'Little one', authors: ['A'], cover: 'https://covers.test/120x180.svg', identifiers: {}, source: { id: 'openlibrary' } },
    { title: 'No picture', authors: ['A'], cover: '', identifiers: {}, source: { id: 'openlibrary' } },
  ], providers: [] } }));

  await page.goto(`/app/book/${id}/edit`);
  await page.getByRole('button', { name: /fetch metadata from web/i }).click();
  await page.getByRole('button', { name: /^Search$/ }).click();
  const row = (title: string) => page.getByRole('listitem').filter({ hasText: title });
  await expect(row('Large one')).toContainText('Cover: 1000×1500');
  await expect(row('Large one')).not.toContainText('Low-res');
  await expect(row('Little one')).toContainText('Cover: 120×180 · Low-res');
  await expect(row('No picture')).not.toContainText('Cover:');
});
