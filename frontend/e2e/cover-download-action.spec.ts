import { test, expect } from './fixtures';
import type { Page } from '@playwright/test';

/* Upstream #757 and #1412: download a book from its cover without opening it. */
const cards = 'a[aria-label^="Open details for"]';

/** Give the first catalog book these formats, leaving the rest of the page real.
 *  A function receives the book's real formats, for a test that downloads one. */
async function firstBookFormats(page: Page, formats: string[] | ((real: string[]) => string[])) {
  let applied: string[] = [];
  await page.route(/\/api\/v1\/books\?.*/, async (route) => {
    // A request still in flight when the test ends (its page closing) must not fail the test.
    const response = await route.fetch().catch(() => null);
    if (!response) return;
    const payload = await response.json() as { items?: Array<{ formats: string[] }> };
    // The Discover rail lists books too; only the catalog grid's list counts.
    if (payload.items?.[0] && !route.request().url().includes('filter=discover')) {
      applied = typeof formats === 'function' ? formats(payload.items[0].formats) : formats;
      payload.items[0].formats = applied;
    }
    await route.fulfill({ response, json: payload });
  });
  await page.goto('/app');
  // On phones the Discover row sits inside catalog-grid; the library's own cards are in its rows.
  const details = page.getByTestId('catalog-grid').locator(`[data-virtual-grid-row] ${cards}`).first();
  await expect(details).toBeVisible();
  const id = (await details.getAttribute('href'))!.match(/\/book\/(\d+)/)![1];
  const title = (await details.getAttribute('aria-label'))!.replace(/^Open details for /, '');
  return { details, card: details.locator('..'), id, title, formats: applied };
}

test.describe('desktop cover', () => {
  test.skip(({ hasTouch }) => hasTouch === true, 'touch input has no hover stack; the menu covers it');

  test('Download sits below Read now and downloads the only file', async ({ secondaryUser }, info) => {
    const { page } = secondaryUser;
    const { details, card, id, title, formats } = await firstBookFormats(page, real => real.slice(0, 1));
    const format = formats[0].toLowerCase();
    await details.hover();
    const menu = card.getByRole('button', { name: `Actions for ${title}`, exact: true });
    const read = card.getByRole('button', { name: 'Read now', exact: true });
    const download = card.getByRole('link', { name: `Download ${title}`, exact: true });
    await expect(download).toBeVisible();
    await expect(download).toHaveAttribute('href', new RegExp(`/download/${id}/${format}$`));
    await expect(download).toHaveAttribute('download', '');
    const [m, r, d] = await Promise.all([menu, read, download].map(async l => (await l.boundingBox())!));
    const cover = (await card.locator('[class*="coverWrap"]').boundingBox())!;
    expect(r.y).toBeGreaterThan(m.y);
    expect(d.y).toBeGreaterThanOrEqual(r.y + r.height);
    expect(d.x).toBe(r.x);
    expect(d.y + d.height).toBeLessThanOrEqual(cover.y + cover.height);
    await page.screenshot({ path: info.outputPath('cover-download-stack.png'), clip: { x: cover.x - 8, y: cover.y - 8, width: cover.width + 16, height: cover.height + 16 } });
    if (info.project.name === 'desktop') {
      const file = page.waitForEvent('download', { timeout: 8_000 });
      await download.click();
      expect((await file).suggestedFilename()).toMatch(new RegExp(`\\.${format}$`, 'i'));
    }
  });

  test('a book with several formats asks which one', async ({ secondaryUser }, info) => {
    const { page } = secondaryUser;
    const { details, card, id, title } = await firstBookFormats(page, ['EPUB', 'PDF']);
    await details.hover();
    const download = card.getByRole('button', { name: `Download ${title}`, exact: true });
    await expect(download).toHaveAttribute('aria-haspopup', 'dialog');
    await download.click();
    const chooser = page.getByRole('dialog', { name: `Download ${title}`, exact: true });
    await expect(chooser).toBeVisible();
    await expect(chooser.getByRole('link')).toHaveText(['Download EPUB', 'Download PDF']);
    await expect(chooser.getByRole('link', { name: 'Download EPUB' }), 'keyboard focus starts on the first format').toBeFocused();
    await expect(chooser.getByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', new RegExp(`/download/${id}/pdf$`));
    await expect(chooser.getByRole('button', { name: 'Mark as read' })).toHaveCount(0);
    await page.screenshot({ path: info.outputPath('cover-download-chooser.png') });
    await page.keyboard.press('Escape');
    await expect(chooser).toHaveCount(0);
    await expect(download).toBeFocused();
  });

  test('a Kindle-only book offers Download without Read now', async ({ secondaryUser }) => {
    const { page } = secondaryUser;
    const { details, card, title } = await firstBookFormats(page, ['AZW3']);
    await details.hover();
    await expect(card.getByRole('button', { name: 'Read now', exact: true })).toHaveCount(0);
    await expect(card.getByRole('link', { name: `Download ${title}`, exact: true })).toBeVisible();
  });

  test('a card too small for Download and the status badges leaves it to the menu', async ({ secondaryUser }) => {
    const { page } = secondaryUser;
    const seen = new Set<string>();
    // Dense at full width and in a narrow window gives cards on both sides of 126px.
    for (const [density, width] of [['Comfortable', 1280], ['Compact', 1280], ['Dense', 1280], ['Dense', 700]] as const) {
      await page.setViewportSize({ width, height: 800 });
      await page.goto('/app');
      await page.getByTestId('catalog-view-settings').click();
      await page.getByRole('radio', { name: density, exact: true }).check();
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('catalog-grid')).toHaveClass(new RegExp(`density_${density.toLowerCase()}`));
      const details = page.getByTestId('catalog-grid').locator(`[data-virtual-grid-row] ${cards}`).first();
      const card = details.locator('..');
      await details.hover();
      const control = card.locator('[aria-label^="Download "]');
      const wrap = (await card.boundingBox())!;
      const cover = (await card.locator('[class*="coverWrap"]').boundingBox())!;
      const label = `${density} at ${width}px, card ${Math.round(wrap.width)}px`;
      if (wrap.width > 126) {
        await expect(control, label).toBeVisible();
        // Two rows of 24px badges and their gap sit at the bottom: stay above them.
        const box = (await control.boundingBox())!;
        expect(box.y + box.height, label).toBeLessThanOrEqual(cover.y + cover.height - 60);
        seen.add('shown');
      } else {
        await expect(control, label).toBeHidden();
        seen.add('hidden');
      }
    }
    expect([...seen].sort()).toEqual(['hidden', 'shown']);
  });
});

test('the card menu lists Download right after Read now', async ({ secondaryUser }, info) => {
  const { page } = secondaryUser;
  const phone = info.project.use.hasTouch === true;
  if (phone) await page.setViewportSize({ width: 375, height: 812 });
  const { details, card, title } = await firstBookFormats(page, ['EPUB', 'PDF']);
  if (phone) await expect(card.locator('[aria-label^="Download "]')).toHaveCount(0);
  const trigger = card.getByRole('button', { name: `Actions for ${title}`, exact: true });
  if (phone) await trigger.tap(); else { await details.hover(); await trigger.click(); }
  const dialog = page.getByRole('dialog', { name: `Actions for ${title}`, exact: true });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('link')).toHaveText(['Read now', 'Download EPUB', 'Download PDF']);
  for (const link of await dialog.getByRole('link', { name: /^Download / }).all()) {
    await expect(link).toHaveAttribute('download', '');
    await expect(link).toHaveAttribute('target', '_blank');
  }
  await page.screenshot({ path: info.outputPath(`card-menu-download-${phone ? 'touch' : 'desktop'}.png`) });
});

test('selecting books leaves no Download on the cards', async ({ secondaryUser }) => {
  const { page } = secondaryUser;
  await page.goto('/app');
  const grid = page.getByTestId('catalog-grid');
  await expect(grid.locator(cards).first()).toBeVisible();
  await page.getByTitle('Select multiple', { exact: true }).click();
  await expect(grid.getByRole('button', { name: /^Select / }).first()).toBeVisible();
  await expect(grid.locator('[aria-label^="Download "]')).toHaveCount(0);
});

test('hiding card actions (#1054) takes Download with them', async ({ secondaryUser }) => {
  const { page } = secondaryUser;
  await page.goto('/app');
  const grid = page.getByTestId('catalog-grid');
  await expect(grid.locator(cards).first()).toBeVisible();
  await page.getByTestId('catalog-view-settings').click();
  const saved = page.waitForResponse(r => r.url().includes('/api/v1/account/preferences') && r.request().method() === 'POST');
  await page.getByTestId('show-card-actions').click();
  expect((await saved).ok()).toBeTruthy();
  await page.keyboard.press('Escape');
  await expect(grid.getByRole('button', { name: /^Actions for / })).toHaveCount(0);
  await expect(grid.locator('[aria-label^="Download "]')).toHaveCount(0);
});
