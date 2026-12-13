import { expect, test, type Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/*
 * The classic reader has no note popup: a footnote link goes to the note and
 * the note's own link comes back. In Safari it did nothing at all (#2607).
 */
const FOOTNOTES = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/sample_books/test_long_footnotes.epub',
);

async function findEpubBookId(page: Page): Promise<number> {
  const res = await page.request.get('/api/v1/books?page=1&per_page=200&sort=new');
  const list = (await res.json()) as { items?: { id: number; formats?: string[] }[] };
  const found = (list.items || []).find((b) => (b.formats || []).some((f) => f.toLowerCase() === 'epub'));
  if (!found) throw new Error('no epub book in the library to host the fixture');
  return found.id;
}

async function frameText(page: Page): Promise<string> {
  return page.evaluate(() => {
    const frame = document.querySelector('iframe') as HTMLIFrameElement | null;
    try {
      return frame?.contentDocument?.body?.innerText ?? '';
    } catch {
      return '';
    }
  });
}

test.describe('classic reader links', () => {
  /**
   * Open the book at a text size and, optionally, a saved place. Both are
   * written into the page instead of the account, which other specs share.
   */
  async function openClassicReader(page: Page, { fontSize = 100, place = '' } = {}) {
    const id = await findEpubBookId(page);
    await page.route('**/show/**', (route) =>
      route.fulfill({ status: 200, contentType: 'application/epub+zip', path: FOOTNOTES }),
    );
    await page.route('**/api/v1/reader/settings', (route) => route.fulfill({ status: 200, json: {} }));
    await page.route(`**/read/${id}/epub?lookup=1`, async (route) => {
      const response = await route.fetch();
      const html = (await response.text())
        .replace(/readerSettings: .*/, () => `readerSettings: ${JSON.stringify({ fontSize })},`)
        .replace(/\bbookmark: .*/, () => `bookmark: ${JSON.stringify(place)},`);
      expect(html).toContain(`readerSettings: {"fontSize":${fontSize}}`);
      expect(html).toContain(`bookmark: ${JSON.stringify(place)},`);
      await route.fulfill({ response, body: html });
    });
    // lookup=1 opens a saved place but never writes one.
    await page.goto(`/read/${id}/epub?lookup=1`);
    if (place) return;
    await expect.poll(() => frameText(page), { timeout: 30_000 }).toContain('FOOTNOTES-ONE');
    // The reader redraws its opening page once, shortly after the first render,
    // which would undo an early jump. Go on only once the jump has held.
    await expect(async () => {
      await page.evaluate(() =>
        (window as unknown as { reader: { rendition: { display(t: string): Promise<void> } } })
          .reader.rendition.display('text/ch2.xhtml'));
      await page.waitForTimeout(1000);
      expect((await centre(page, '#r-same'))?.shown).toBe(true);
    }).toPass({ timeout: 30_000 });
  }

  /** Centre of a book element's first box, in the parent page's coordinates. */
  function centre(page: Page, selector: string) {
    return page.evaluate((sel) => {
      const view = document.querySelector('#viewer')!.getBoundingClientRect();
      for (const frame of Array.from(document.querySelectorAll<HTMLIFrameElement>('#viewer iframe'))) {
        const rect = frame.contentDocument?.querySelector(sel)?.getClientRects()[0];
        if (!rect) continue;
        const outer = frame.getBoundingClientRect();
        const x = outer.left + rect.left + Math.min(rect.width, 40) / 2;
        const y = outer.top + rect.top + rect.height / 2;
        return { x, y, shown: x > view.left && x < view.right && y > view.top && y < view.bottom };
      }
      return null;
    }, selector);
  }
  async function expectOnPage(page: Page, selector: string) {
    await expect.poll(async () => (await centre(page, selector))?.shown ?? false, { timeout: 20_000 }).toBe(true);
  }
  async function follow(page: Page, selector: string) {
    await expectOnPage(page, selector);
    // Let the turned page settle: a person reads before tapping.
    await page.waitForTimeout(700);
    const at = (await centre(page, selector))!;
    if (test.info().project.use.hasTouch) await page.touchscreen.tap(at.x, at.y);
    else await page.mouse.click(at.x, at.y);
  }

  test('a footnote goes to its note and back, in the same file and in another', async ({ page }) => {
    test.setTimeout(120_000);
    await openClassicReader(page);
    expect((await centre(page, '#fn-same'))?.shown).toBe(false);

    await follow(page, '#r-same');
    await expectOnPage(page, '#fn-same');
    await follow(page, '#b-same');
    await expectOnPage(page, '#r-same');

    await follow(page, '#r-other');
    await expectOnPage(page, '#fn-other');
    await follow(page, '#b-other');
    await expectOnPage(page, '#r-other');

    await follow(page, '#l-space');
    await expectOnPage(page, '#top-1');
  });

  test('links still work after the text size changes', async ({ page }) => {
    test.setTimeout(120_000);
    await openClassicReader(page);
    const before = (await centre(page, '#r-other'))!;
    await page.locator('#fontSizeFader').evaluate((slider: HTMLInputElement) => {
      slider.value = '150';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
      slider.dispatchEvent(new Event('change', { bubbles: true }));
    });
    await expect.poll(async () => (await centre(page, '#r-other'))?.y ?? 0).toBeGreaterThan(before.y + 5);
    await follow(page, '#r-other');
    await expectOnPage(page, '#fn-other');
  });

  test('with large text, a note in another file opens on its own page', async ({ page }) => {
    test.setTimeout(120_000);
    await openClassicReader(page, { fontSize: 150 });
    await follow(page, '#r-other');
    await expectOnPage(page, '#fn-other');
  });

  test('with large text, a book reopens on the saved page', async ({ page }) => {
    test.setTimeout(120_000);
    await openClassicReader(page, { fontSize: 150, place: 'epubcfi(/6/6!/4/20[fn-other])' });
    await expectOnPage(page, '#fn-other');
    await page.waitForTimeout(2000);
    expect((await centre(page, '#fn-other'))?.shown).toBe(true);
  });

  test('web links open a tab, script links do nothing', async ({ page, context }) => {
    test.setTimeout(120_000);
    await context.route('https://example.org/**', (route) => route.fulfill({ status: 200, body: 'outside' }));
    await openClassicReader(page);

    await follow(page, '#l-script');
    await page.waitForTimeout(500);
    expect(await page.evaluate(() => 'LINK_SCRIPT_RAN' in window)).toBe(false);
    await expectOnPage(page, '#l-web');

    const opened = context.waitForEvent('page');
    await follow(page, '#l-web');
    expect((await opened).url()).toContain('example.org/cwng-external');
    await expectOnPage(page, '#r-same');
  });
});
