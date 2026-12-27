import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';

/*
 * The book as one long page. What must hold: opening it saves nothing, scrolling
 * saves the place, and the chapters follow each other.
 */
const EPUB = path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/koreader_xpointer/alice-222.epub');

test('a book that scrolls saves the place only once the reader moves', async ({ page }) => {
  const saved: string[] = [];
  await page.route('**/show/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/epub+zip', body: readFileSync(EPUB) }));
  await page.route('**/api/v1/books/*/bookmark**', (route) => {
    if (route.request().method() === 'GET') return route.continue();
    saved.push(route.request().postData() ?? '');
    return route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });
  });
  // Other tests read with this account's settings, so the choice isn't stored.
  await page.route('**/api/v1/reader/settings', async (route) => {
    if (route.request().method() !== 'GET') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' });
      return;
    }
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, reader: { ...body.reader, flow: 'scroll' } } });
  });
  const list = await (await page.request.get('/api/v1/books?per_page=200&sort=new')).json() as
    { items: { id: number; formats?: string[] }[] };
  const book = list.items.find((b) => (b.formats ?? []).some((f) => f.toLowerCase() === 'epub'))!;
  await page.goto(`/app/read/${book.id}`);
  await expect(page.getByText(/\d%$/)).toBeVisible({ timeout: 30_000 });

  const box = page.locator('.epub-container');
  const chapter = page.getByRole('button', { name: 'Next chapter' });
  for (let i = 0; i < 4 && await box.evaluate((el) => el.scrollHeight < el.clientHeight * 2); i += 1) {
    await chapter.click();
    await page.waitForTimeout(800);
  }
  await page.waitForTimeout(1500);
  saved.length = 0;
  await page.reload();
  await expect(page.getByText(/\d%$/)).toBeVisible({ timeout: 30_000 });
  await page.waitForTimeout(1500);
  expect(saved).toEqual([]);

  for (let i = 0; i < 4 && await box.evaluate((el) => el.scrollHeight < el.clientHeight * 2); i += 1) {
    await chapter.click();
    await page.waitForTimeout(800);
  }
  const before = saved.length;
  await page.keyboard.press('PageDown');
  await expect.poll(() => box.evaluate((el) => el.scrollTop)).toBeGreaterThan(200);
  await expect.poll(() => saved.length).toBeGreaterThan(before);
});
