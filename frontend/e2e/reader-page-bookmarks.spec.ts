import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/*
 * #325. The fixture's lines are broken in the source, so many of its pages
 * open right after a line break. epub.js took those places back to the page
 * before, for a bookmark and for the reading place alike: reopening the book
 * lost a page every time. So did, on a phone, the page after a heading with a
 * word too wide for it, which the text size here makes of "Wonderland".
 */
const EPUB = path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/koreader_xpointer/alice-222.epub');

const pageStart = (page: Page) => page.evaluate(() => {
  const frame = document.querySelector('iframe');
  if (!frame?.contentDocument?.body) return ''; // the next chapter is still loading
  const shown = frame.closest('.epub-container')!.getBoundingClientRect();
  const shift = frame.getBoundingClientRect().left;
  const doc = frame.contentDocument;
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  let found = '';
  for (let node = walker.nextNode(); node && found.length < 40; node = walker.nextNode()) {
    for (const word of (node as Text).data.matchAll(/\S+/g)) {
      const range = doc.createRange();
      range.setStart(node, word.index); range.setEnd(node, word.index + word[0].length);
      const box = range.getBoundingClientRect();
      if (box.width && box.left + shift >= shown.left - 1 && box.left + shift < shown.right - 2) found += `${word[0]} `;
    }
  }
  return found.slice(0, 40);
});

test('a marked page and the reading place both open where they were', async ({ page }) => {
  await page.route('**/show/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/epub+zip', body: readFileSync(EPUB) }));
  await page.route('**/api/v1/reader/settings', async (route) => {
    const response = await route.fetch();
    const settings = await response.json();
    await route.fulfill({ response, json: { ...settings, reader: { ...settings.reader,
      font: 'Arial', fontSize: 130, lineHeight: 190, margin: 32, lineWidth: 'comfortable', spread: 'nonespread' } } });
  });
  const list = await (await page.request.get('/api/v1/books?per_page=200&sort=new')).json() as
    { items: { id: number; formats?: string[] }[] };
  const book = list.items.find((b) => (b.formats ?? []).some((f) => f.toLowerCase() === 'epub'))!;
  const settled = async () => {
    await expect(page.locator('iframe').first()).toBeAttached({ timeout: 30_000 });
    await expect(page.getByText(/\d%$/)).toBeVisible({ timeout: 30_000 });
    await page.waitForTimeout(500);
  };
  const turn = async () => {
    await page.getByRole('button', { name: /Next page/ }).click();
    await page.waitForTimeout(400);
  };
  // Whatever an earlier run left in this account would mark other pages, and its
  // reading place would start this one further on, in the end on the last page.
  const marks = `/api/v1/books/${book.id}/page-bookmarks`;
  const { csrf_token: token } = await (await page.request.get('/api/v1/auth/csrf')).json();
  for (const { id } of (await (await page.request.get(marks)).json()).items) {
    await page.request.delete(`${marks}/${id}`, { headers: { 'X-CSRFToken': token } });
  }
  await page.request.post(`/api/v1/books/${book.id}/bookmark`,
    { headers: { 'X-CSRFToken': token }, data: { format: 'epub', bookmark: '' } });
  await page.goto(`/app/read/${book.id}`);
  await settled();

  const mark = page.getByRole('button', { name: 'Bookmark this page' });
  const marked: string[] = [];
  for (let i = 0; i < 4; i += 1) {
    await turn(); await turn();
    if (await mark.getAttribute('aria-pressed') === 'true') continue;
    await mark.click();
    await expect(mark).toHaveAttribute('aria-pressed', 'true');
    marked.push(await pageStart(page));
  }
  await turn();
  await expect(mark).toHaveAttribute('aria-pressed', 'false');

  const left = await pageStart(page);
  await page.waitForTimeout(1200); // the reading place saves a moment after a page turn
  await page.reload();
  await settled();
  expect(await pageStart(page)).toBe(left);

  await page.getByRole('button', { name: 'Table of contents' }).click();
  await page.getByRole('button', { name: 'Bookmarks', exact: true }).click();
  const rows = page.getByRole('navigation', { name: 'Table of contents' }).getByRole('listitem');
  await expect(rows).toHaveCount(marked.length);
  for (const start of marked) {
    // In reading order, and each one is removed below.
    await rows.first().getByRole('button').first().click();
    await expect.poll(() => pageStart(page)).toBe(start);
    await expect(mark).toHaveAttribute('aria-pressed', 'true');
    await mark.click(); // leave the account as it was
    await expect(mark).toHaveAttribute('aria-pressed', 'false');
    await page.getByRole('button', { name: 'Table of contents' }).click();
  }
  await expect(rows).toHaveCount(0);
});
