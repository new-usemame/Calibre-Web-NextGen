import { expect, test, type Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const builder = fileURLToPath(new URL('../../tests/fixtures/reader_archive.py', import.meta.url));
const passage = 'Amber lanterns glow beside the shore.';
const quote = 'Amber lanterns';
const chapter = [
  '<p id="first-paragraph">The first paragraph in the touch fixture.</p>',
  '<p><a href="#note" role="doc-noteref">Read the footnote</a></p>',
  '<aside id="note" role="doc-footnote" hidden="hidden"><p>The touch fixture footnote.</p></aside>',
  ...Array.from({ length: 54 }, () => `<p data-selectable="true">${passage}</p>`),
].join('');

const frame = (page: Page) => page.locator('iframe[title="Book content"]');
const layer = (page: Page) => page.getByTestId('reader-touch-layer');
const toolbar = (page: Page) => page.locator('header').filter({
  has: page.getByRole('button', { name: 'Table of contents', exact: true }),
});
const dialog = (page: Page) => page.getByRole('dialog', { name: 'Highlight color', exact: true });

async function openFixture(page: Page) {
  const response = await page.request.get('/api/v1/books?page=1&per_page=200&sort=new');
  const catalog = await response.json() as { items: { id: number; formats?: string[] }[] };
  const book = catalog.items.find(({ formats }) => formats?.some((format) => format.toLowerCase() === 'epub'));
  if (!book) throw new Error('No EPUB in the seeded catalogue');
  const { id } = book;
  const bytes = execFileSync('python3', [builder], { input: JSON.stringify([chapter]) });
  await page.route(`**/api/v1/books/${id}`, async (route) => {
    const detail = await route.fetch();
    await route.fulfill({
      response: detail,
      json: { ...await detail.json(), formats: [{ format: 'EPUB', content_url: `/show/${id}/epub`, size_bytes: bytes.length }] },
    });
  });
  await page.route(`**/show/${id}/**`, (route) => route.fulfill({ contentType: 'application/epub+zip', body: bytes }));
  await page.route(`**/api/v1/books/${id}/bookmark*`, (route) => route.fulfill({ json: { bookmark: null } }));
  await page.route('**/api/v1/reader/settings', (route) => route.fulfill({ json: {
    reader: {
      theme: 'lightTheme', font: 'default', fontSize: 100, margin: 16, lineHeight: 150, spread: 'spread', reflow: false,
    },
  } }));
  await page.route(`**/annotations/${id}/data.json`, (route) => route.fulfill({ json: { annotations: [], devices: {} } }));
  const writes: { cfi_range: string; highlighted_text: string }[] = [];
  await page.route(`**/annotations/${id}`, async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    const body = route.request().postDataJSON() as (typeof writes)[number];
    writes.push(body);
    await route.fulfill({ status: 201, json: { ...body, annotation_id: 'touch-highlight', position_type: 'cfi' } });
  });
  await page.goto(`/app/read/${id}?lookup=1`);
  await expect(frame(page)).toBeVisible({ timeout: 30_000 });
  await expect(frame(page).contentFrame().locator('#first-paragraph')).toHaveText('The first paragraph in the touch fixture.');
  return writes;
}

type Point = { x: number; y: number };

async function pointer(page: Page, type: string, point: Point) {
  await layer(page).dispatchEvent(type, {
    pointerId: 1, pointerType: 'touch', isPrimary: true, button: 0,
    buttons: type === 'pointerup' ? 0 : 1, clientX: point.x, clientY: point.y,
  });
}

async function swipe(page: Page, from: Point, to: Point) {
  await pointer(page, 'pointerdown', from);
  await pointer(page, 'pointermove', to);
  await pointer(page, 'pointerup', to);
}

const frameLeft = (page: Page) => frame(page).evaluate((element) => element.getBoundingClientRect().left);

const selectedText = (page: Page) => frame(page).evaluate((element: HTMLIFrameElement) =>
  element.contentWindow?.getSelection()?.toString() ?? '',
);

async function visiblePassage(page: Page): Promise<{ start: Point; end: Point }> {
  const points = await frame(page).evaluate((element: HTMLIFrameElement, quoteLength) => {
    const doc = element.contentDocument!;
    const box = element.getBoundingClientRect();
    const glyph = (node: Node, offset: number) => {
      const range = doc.createRange();
      range.setStart(node, offset);
      range.setEnd(node, offset + 1);
      const rect = range.getBoundingClientRect();
      return { x: box.left + rect.right - rect.width * 0.15, y: box.top + rect.top + rect.height / 2 };
    };
    for (const paragraph of doc.querySelectorAll('[data-selectable]')) {
      const start = glyph(paragraph.firstChild!, 2);
      const end = glyph(paragraph.firstChild!, quoteLength - 1);
      if (start.x > 16 && end.x < innerWidth - 16 && start.y > 80 && end.y < innerHeight - 120) return { start, end };
    }
    return null;
  }, quote.length);
  if (!points) throw new Error('No selectable fixture passage on the visible page');
  return points;
}

test.describe('phone EPUB gestures', () => {
  test.beforeEach(async ({ page, isMobile }) => {
    test.skip(!isMobile, 'Touch gestures require a mobile project');
    await page.setViewportSize({ width: 390, height: 844 });
  });

  test('taps, swipes and toolbar toggle leave room for the page', async ({ page }) => {
    await openFixture(page);
    await expect(layer(page)).toBeVisible();
    const first = await frameLeft(page);
    const paragraph = frame(page).contentFrame().locator('#first-paragraph');
    expect((await paragraph.boundingBox())!.width).toBeGreaterThanOrEqual(390 * 0.85);
    const height = (await layer(page).boundingBox())!.height;
    const center = { x: 195, y: 430 };

    await expect(toolbar(page)).toHaveCSS('opacity', '1');
    await page.touchscreen.tap(315, center.y);
    await expect.poll(() => frameLeft(page)).toBeLessThan(first - 300);
    const second = await frameLeft(page);
    // Turning a page puts the bar away; the middle brings it back.
    await expect(toolbar(page)).toHaveCSS('opacity', '0');
    expect((await layer(page).boundingBox())!.height).toBe(height);
    await page.touchscreen.tap(center.x, center.y);
    await expect(toolbar(page)).toHaveCSS('opacity', '1');
    await page.touchscreen.tap(center.x, center.y);
    await expect(toolbar(page)).toHaveCSS('opacity', '0');
    expect(await frameLeft(page)).toBe(second);

    await swipe(page, center, { x: center.x + 15, y: center.y - 120 });
    expect(await frameLeft(page)).toBe(second);
    await page.touchscreen.tap(75, center.y);
    await expect.poll(() => frameLeft(page)).toBe(first);
    await swipe(page, { x: 315, y: center.y }, { x: 75, y: center.y });
    await expect.poll(() => frameLeft(page)).toBe(second);
    await swipe(page, { x: 75, y: center.y }, { x: 315, y: center.y });
    await expect.poll(() => frameLeft(page)).toBe(first);

    await expect(toolbar(page)).toHaveCSS('opacity', '0');
    const contents = page.getByRole('button', { name: 'Table of contents', exact: true });
    await contents.focus();
    await expect(contents).toBeFocused();
    await expect(toolbar(page)).toHaveCSS('opacity', '1');
    await expect(page.getByRole('button', { name: 'Previous page', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Next page', exact: true })).toBeVisible();
  });

  test('long-press and drag select on a later page, with Copy and Highlight actions', async ({ page }) => {
    const writes = await openFixture(page);
    await expect(layer(page)).toBeVisible();
    await page.evaluate(() => {
      let attempt = 0;
      let copied = '';
      Object.defineProperty(navigator, 'clipboard', { value: {
        writeText: async (text: string) => {
          if (++attempt === 1) throw new DOMException('Clipboard refused', 'NotAllowedError');
          copied = text;
        },
        readText: async () => copied,
      } });
    });
    const first = await frameLeft(page);
    await page.touchscreen.tap(315, 430);
    await expect.poll(() => frameLeft(page)).toBeLessThan(first - 300);
    const second = await frameLeft(page);
    const { start, end } = await visiblePassage(page);

    async function selectQuote() {
      await pointer(page, 'pointerdown', start);
      await expect.poll(() => selectedText(page)).toBe('Amber');
      await pointer(page, 'pointermove', end);
      await expect.poll(() => selectedText(page)).toBe(quote);
      // Let epub.js's native selection debounce and the parent polling window pass.
      await page.waitForTimeout(650);
      await expect(dialog(page)).toHaveCount(0);
      await pointer(page, 'pointerup', end);
      await expect(dialog(page)).toBeVisible();
      expect(await selectedText(page)).toBe(quote);
    }

    await selectQuote();
    const copy = dialog(page).getByRole('button', { name: 'Copy', exact: true });
    await copy.tap();
    await expect(dialog(page).getByRole('alert')).toHaveText('Could not copy the selected text.');
    await copy.tap();
    await expect(dialog(page).getByRole('button', { name: 'Copied', exact: true })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(quote);

    await page.touchscreen.tap(315, 430);
    await expect(dialog(page)).toHaveCount(0);
    await expect.poll(() => selectedText(page)).toBe('');
    expect(await frameLeft(page)).toBe(second);

    await selectQuote();
    await dialog(page).getByRole('button', { name: 'Yellow', exact: true }).tap();
    await expect.poll(() => writes).toEqual([
      expect.objectContaining({ cfi_range: expect.stringMatching(/^epubcfi\(/), highlighted_text: quote }),
    ]);
    const mark = page.locator('[data-id="touch-highlight"] rect').first();
    await expect(mark).toBeAttached();
    await expect(dialog(page)).toHaveCount(0);
    const bounds = (await mark.boundingBox())!;
    await page.touchscreen.tap(bounds.x + bounds.width / 2, bounds.y + bounds.height / 2);
    await expect(dialog(page).getByRole('button', { name: 'Remove highlight', exact: true })).toBeVisible();
  });

  test('a tap on an in-book link opens the footnote', async ({ page }) => {
    await openFixture(page);
    const hit = page.getByRole('button', { name: 'Follow link: Read the footnote', exact: true });
    await expect(hit).toBeVisible();
    const box = (await hit.boundingBox())!;
    await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
    await expect(page.getByTestId('reader-note-sheet')).toContainText('The touch fixture footnote.');
  });
});

test('the desktop reader retains its page buttons with no touch layer', async ({ page, isMobile }) => {
  test.skip(isMobile, 'Desktop coverage');
  await openFixture(page);
  await expect(layer(page)).toHaveCount(0);
  const left = await frameLeft(page);
  await page.getByRole('button', { name: 'Next page', exact: true }).click();
  await expect.poll(() => frameLeft(page)).toBeLessThan(left - 300);
});
