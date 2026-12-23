import type { Browser, Page } from '@playwright/test';
import { expect, test, type SecondaryUserSession } from './fixtures';

/*
 * #3315: comics, text files, audiobooks and PDFs open where the reader left off,
 * also in another browser. The account, the book and the saved place are real;
 * only the comic, text and audio content is made up here, because the library
 * the suite runs against need not have those formats.
 */

const PIXEL = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==', 'base64');

/** A silent recording: 8 kHz, 8 bit, mono. */
function silence(seconds: number): Buffer {
  const size = seconds * 8000;
  const wav = Buffer.alloc(44 + size, 128);
  wav.write('RIFF', 0); wav.writeUInt32LE(36 + size, 4); wav.write('WAVEfmt ', 8);
  wav.writeUInt32LE(16, 16); wav.writeUInt16LE(1, 20); wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(8000, 24); wav.writeUInt32LE(8000, 28); wav.writeUInt16LE(1, 32);
  wav.writeUInt16LE(8, 34); wav.write('data', 36); wav.writeUInt32LE(size, 40);
  return wav;
}

async function pdfBookId(page: Page): Promise<number> {
  const { items } = await (await page.request.get('/api/v1/books?per_page=200')).json();
  const book = (items ?? []).find((b: { formats?: string[] }) =>
    (b.formats ?? []).some((f) => String(f).toLowerCase() === 'pdf'));
  expect(book, 'the library must contain a PDF').toBeTruthy();
  return book.id;
}

async function madeUpContent(page: Page, id: number) {
  await page.route(`**/api/v1/books/${id}/comic?*`, (route) => route.fulfill({ json: { pages: 9 } }));
  await page.route(`**/api/v1/books/${id}/comic/*`, (route) => route.fulfill({ contentType: 'image/png', body: PIXEL }));
  await page.route(`**/show/${id}/txt`, (route) => route.fulfill({
    contentType: 'text/plain; charset=utf-8',
    body: Array.from({ length: 800 }, (_, i) => `Line ${i + 1}`).join('\n'),
  }));
  const audio = silence(100);
  await page.route(`**/show/${id}/wav`, (route) => {
    const from = Number(/bytes=(\d+)/.exec(route.request().headers().range ?? '')?.[1] ?? 0);
    return route.fulfill({
      status: 206,
      headers: {
        'Content-Type': 'audio/wav', 'Accept-Ranges': 'bytes',
        'Content-Range': `bytes ${from}-${audio.length - 1}/${audio.length}`,
      },
      body: audio.subarray(from),
    });
  });
}

/** The same account in a browser that remembers nothing by itself. */
async function otherBrowser(browser: Browser, user: SecondaryUserSession, baseURL: string) {
  const { cookies } = await user.context.storageState();
  const context = await browser.newContext({ baseURL, storageState: { cookies, origins: [] } });
  return { context, page: await context.newPage() };
}

const savedPlace = async (page: Page, id: number, format: string) =>
  (await (await page.request.get(`/api/v1/books/${id}/bookmark?format=${format}`)).json()).bookmark;

const close = (page: Page) => page.getByRole('link', { name: 'Close reader' }).click();

test('a comic opens on the page it was left on, here and in another browser', async ({ browser, baseURL, secondaryUser }) => {
  const { page } = secondaryUser;
  const id = await pdfBookId(page);
  await madeUpContent(page, id);
  await page.goto(`/app/view/${id}/cbz`);
  await expect(page.getByText('1 / 9')).toBeVisible();
  for (let i = 0; i < 4; i += 1) await page.keyboard.press('ArrowRight');
  await expect(page.getByText('5 / 9')).toBeVisible();
  // Closed at once: the last page turn must still be kept.
  await close(page);
  await expect.poll(() => savedPlace(page, id, 'cbz')).toBe('4');

  const other = await otherBrowser(browser, secondaryUser, baseURL!);
  await madeUpContent(other.page, id);
  await other.page.goto(`/app/view/${id}/cbz`);
  await expect(other.page.getByText('5 / 9')).toBeVisible();

  // A look without saving leaves the place alone.
  await other.page.goto(`/app/view/${id}/cbz?lookup=1`);
  await expect(other.page.getByText('5 / 9')).toBeVisible();
  await other.page.keyboard.press('ArrowRight');
  await expect(other.page.getByText('6 / 9')).toBeVisible();
  await close(other.page);
  await other.page.waitForTimeout(1200);
  expect(await savedPlace(page, id, 'cbz')).toBe('4');
  await other.context.close();
});

test('a text file opens at the same line in a window of another size', async ({ browser, baseURL, secondaryUser }) => {
  const { page } = secondaryUser;
  const id = await pdfBookId(page);
  await madeUpContent(page, id);
  const text = (p: Page) => p.getByRole('region', { name: 'Book content' });
  await page.goto(`/app/view/${id}/txt`);
  await expect(text(page).locator('pre')).toBeVisible();
  await text(page).evaluate((el) => { el.scrollTop = el.scrollHeight * 0.4; });
  await expect.poll(async () => Number(await savedPlace(page, id, 'txt'))).toBeCloseTo(0.4, 2);

  const other = await otherBrowser(browser, secondaryUser, baseURL!);
  await other.page.setViewportSize({ width: 600, height: 500 });
  await madeUpContent(other.page, id);
  await other.page.goto(`/app/view/${id}/txt`);
  await expect(text(other.page).locator('pre')).toBeVisible();
  await expect.poll(() => text(other.page).evaluate((el) => el.scrollTop / el.scrollHeight)).toBeCloseTo(0.4, 2);
  await other.context.close();
});

test('an audiobook goes on from where it was stopped', async ({ browser, baseURL, secondaryUser }) => {
  const { page } = secondaryUser;
  const id = await pdfBookId(page);
  await madeUpContent(page, id);
  const at = (p: Page) => p.locator('audio').evaluate((el: HTMLAudioElement) => el.currentTime);
  const ready = (p: Page) => expect.poll(() => p.locator('audio').evaluate((el: HTMLAudioElement) => el.duration)).toBeCloseTo(100, 0);
  await page.goto(`/app/view/${id}/wav`);
  await ready(page);
  await page.locator('audio').evaluate((el: HTMLAudioElement) => { el.currentTime = 42; });
  await expect.poll(() => savedPlace(page, id, 'wav')).toBe('42.0');

  const other = await otherBrowser(browser, secondaryUser, baseURL!);
  await madeUpContent(other.page, id);
  await other.page.goto(`/app/view/${id}/wav`);
  await ready(other.page);
  await expect.poll(() => at(other.page)).toBeCloseTo(42, 0);
  await other.context.close();
});

test('a PDF opens on the page it was left on, and a link to a page does not move it', async ({ browser, baseURL, secondaryUser }) => {
  const { page } = secondaryUser;
  const id = await pdfBookId(page);
  const number = (p: Page) => p.frameLocator('iframe').locator('#pageNumber');
  await page.goto(`/app/view/${id}/pdf`);
  await expect(number(page)).toHaveValue('1', { timeout: 20_000 });
  await expect.poll(() => page.frameLocator('iframe').locator('#viewer .page').count(), { timeout: 20_000 }).toBeGreaterThan(1);
  await number(page).fill('2');
  await number(page).press('Enter');
  await expect.poll(() => savedPlace(page, id, 'pdf')).toBe('2');

  const other = await otherBrowser(browser, secondaryUser, baseURL!);
  await other.page.goto(`/app/view/${id}/pdf#page=1`);
  await expect(number(other.page)).toHaveValue('1', { timeout: 20_000 });
  await other.page.waitForTimeout(1500);
  expect(await savedPlace(page, id, 'pdf')).toBe('2');

  await other.page.goto('/app/');
  await other.page.goto(`/app/view/${id}/pdf`);
  await expect(number(other.page)).toHaveValue('2', { timeout: 20_000 });
  await other.context.close();
});
