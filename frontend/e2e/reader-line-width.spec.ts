import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import JSZip from 'jszip';

/*
 * #325: a page of text stays narrower than a wide window, and a fixed-layout
 * book (comics, picture books) keeps all of it. The reader only learns the
 * layout while the book is opening, and applying it before the first page was
 * drawn crashed the reader for every fixed-layout book.
 */
const EPUB = path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/koreader_xpointer/alice-222.epub');

async function open(page: Page, epub: Buffer) {
  const list = await (await page.request.get('/api/v1/books?per_page=200&sort=new')).json() as
    { items: { id: number; formats?: string[] }[] };
  const book = list.items.find((b) => (b.formats ?? []).some((f) => f.toLowerCase() === 'epub'));
  if (!book) throw new Error('no epub book in the library to host the fixture');
  await page.route('**/show/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/epub+zip', body: epub }));
  await page.goto(`/app/read/${book.id}`);
  const frame = page.locator('iframe').first();
  await expect(frame).toBeAttached({ timeout: 30_000 });
  return () => frame.evaluate((el) => el.closest('.epub-container')!.clientWidth);
}

test('text keeps a comfortable width and a fixed-layout book uses the whole window', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 });
  const alice = readFileSync(EPUB);
  const textWidth = await open(page, alice);
  await expect.poll(textWidth).toBeLessThan(1400);
  await expect(page.getByText(/% ?$/)).toBeVisible({ timeout: 30_000 });

  const zip = await JSZip.loadAsync(alice);
  const opf = Object.keys(zip.files).find((name) => name.endsWith('.opf'))!;
  zip.file(opf, (await zip.file(opf)!.async('string')).replace('</metadata>',
    '<meta property="rendition:layout">pre-paginated</meta></metadata>'));
  const fixedWidth = await open(page, await zip.generateAsync({ type: 'nodebuffer' }));
  await expect.poll(fixedWidth).toBeGreaterThan(1400);
});
