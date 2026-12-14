import { test, expect } from './fixtures';
import type { Locator, Page } from '@playwright/test';

/* Hover and press feedback on the cover buttons has to keep the icon visible
   in every theme, and a pressed chooser row has to keep its text readable. */
const THEMES = ['light', 'sepia', 'dark', 'midnight', 'high-contrast'];
const ICON_MIN = 3;
const TEXT_MIN = 4.5;

type Rgba = [number, number, number, number];

function parse(color: string): Rgba {
  const m = color.match(/rgba?\(([^)]+)\)/);
  if (!m) throw new Error('unparsed colour ' + color);
  const parts = m[1].split(/[,\s/]+/).filter(Boolean).map(Number);
  return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
}

function over(top: Rgba, bottom: Rgba): Rgba {
  const a = top[3] + bottom[3] * (1 - top[3]);
  const mix = (i: number) => (top[i] * top[3] + bottom[i] * bottom[3] * (1 - top[3])) / (a || 1);
  return [mix(0), mix(1), mix(2), a];
}

function luminance([r, g, b]: Rgba) {
  const lin = (c: number) => { c /= 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrast(a: Rgba, b: Rgba) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

/** Computed colours of an element and the background layers behind it. */
async function painted(target: Locator) {
  return target.evaluate((el) => {
    const layers: string[] = [];
    for (let node: Element | null = el; node; node = node.parentElement) layers.push(getComputedStyle(node).backgroundColor);
    const style = getComputedStyle(el);
    const svg = el.querySelector('svg');
    return { layers, color: style.color, icon: svg ? getComputedStyle(svg).color : style.color };
  });
}

function flatten(layers: string[]): Rgba {
  // The cover art behind the buttons is unknown, so start from mid grey.
  let bg: Rgba = [128, 128, 128, 1];
  for (const layer of [...layers].reverse()) bg = over(parse(layer), bg);
  return bg;
}

async function setTheme(page: Page, theme: string) {
  // The account theme wins over localStorage, so pin the palette on <html>.
  await page.evaluate((t) => {
    const root = document.documentElement;
    root.setAttribute('data-theme', t);
    new MutationObserver(() => {
      if (root.getAttribute('data-theme') !== t) root.setAttribute('data-theme', t);
    }).observe(root, { attributes: true, attributeFilter: ['data-theme'] });
  }, theme);
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
}

async function ratios(target: Locator) {
  const p = await painted(target);
  const bg = flatten(p.layers);
  return { icon: contrast(parse(p.icon), bg), text: contrast(parse(p.color), bg) };
}

test.describe('cover control contrast', () => {
  test.skip(({ hasTouch }) => hasTouch === true, 'hover and press feedback is for pointer devices');

  test('hover and pressed cover buttons keep the icon at 3:1 or better in every theme', async ({ page }) => {
    test.setTimeout(120_000);
    const report: string[] = [];
    for (const theme of THEMES) {
      await page.goto('/app');
      await setTheme(page, theme);
      const details = page.getByTestId('catalog-grid').locator('a[aria-label^="Open details for"]').first();
      await expect(details).toBeVisible();
      const card = details.locator('..');
      await details.hover();
      const buttons = [
        card.getByRole('button', { name: /^Actions for / }),
        card.locator('[class*="coverDownload"]'),
      ];
      for (const button of buttons) {
        await expect(button).toBeVisible();
        await button.hover();
        const hover = await ratios(button);
        await page.mouse.down();
        const pressed = await ratios(button);
        await page.mouse.move(0, 0);
        await page.mouse.up();
        const label = (await button.getAttribute('aria-label')) ?? '';
        const name = label.startsWith('Actions') ? 'menu' : 'download';
        report.push(theme + ' ' + name + ' hover ' + hover.icon.toFixed(2) + ' pressed ' + pressed.icon.toFixed(2));
        expect.soft(hover.icon, theme + ' ' + name + ' hover icon contrast').toBeGreaterThanOrEqual(ICON_MIN);
        expect.soft(pressed.icon, theme + ' ' + name + ' pressed icon contrast').toBeGreaterThanOrEqual(ICON_MIN);
      }
    }
    console.log(report.join('\n'));
  });

  test('a pressed format chooser row keeps its text readable in every theme', async ({ page }) => {
    test.setTimeout(120_000);
    await page.route(/\/api\/v1\/books\?.*/, async (route) => {
      const response = await route.fetch();
      const payload = await response.json() as { items?: Array<{ formats: string[] }> };
      if (payload.items?.[0] && !route.request().url().includes('filter=discover')) payload.items[0].formats = ['EPUB', 'PDF'];
      await route.fulfill({ response, json: payload });
    });
    for (const theme of THEMES) {
      await page.goto('/app');
      await setTheme(page, theme);
      const details = page.getByTestId('catalog-grid').locator('a[aria-label^="Open details for"]').first();
      await expect(details).toBeVisible();
      const card = details.locator('..');
      await details.hover();
      await card.getByRole('button', { name: /^Download / }).click();
      const row = page.getByRole('dialog').getByRole('link', { name: 'Download EPUB', exact: true });
      await expect(row).toBeVisible();
      const box = (await row.boundingBox())!;
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
      const pressed = await ratios(row);
      await page.mouse.move(0, 0);
      await page.mouse.up();
      console.log(theme + ' chooser pressed ' + pressed.text.toFixed(2));
      expect.soft(pressed.text, theme + ' pressed chooser row text contrast').toBeGreaterThanOrEqual(TEXT_MIN);
      await page.keyboard.press('Escape');
    }
  });

  test('the shelf drag handle on the card matches the cover buttons and keeps its icon at 3:1 or better in every theme', async ({ page, secondaryUser }) => {
    test.setTimeout(120_000);
    const csrf = await page.request.get('/api/v1/auth/csrf');
    const headers = { 'X-CSRFToken': (await csrf.json()).csrf_token as string };
    const created = await page.request.post('/api/v1/shelves', { headers, data: { name: 'Contrast ' + secondaryUser.username } });
    expect(created.ok(), await created.text()).toBeTruthy();
    const shelf = await created.json() as { id: number };
    const report: string[] = [];
    try {
      for (const theme of THEMES) {
        await page.goto('/app');
        await setTheme(page, theme);
        const handle = page.getByTestId('catalog-grid').locator('button[aria-label^="Add "][aria-label$=" to a shelf"]').first();
        const card = handle.locator('xpath=ancestor::*[@data-book-id][1]');
        await card.hover();
        await expect(handle).toBeVisible();
        const download = card.locator('[class*="coverDownload"]').first();
        const style = (l: Locator) => l.evaluate((el) => {
          const s = getComputedStyle(el);
          return [s.backgroundColor, s.borderTopColor, s.color].join(' ');
        });
        await handle.hover();
        const hover = await ratios(handle);
        const handleHover = await style(handle);
        await page.mouse.down();
        const pressed = await ratios(handle);
        const handlePressed = await style(handle);
        await page.mouse.move(0, 0);
        await page.mouse.up();
        await card.hover();
        await download.hover();
        const downloadHover = await style(download);
        await page.mouse.down();
        const downloadPressed = await style(download);
        await page.mouse.move(0, 0);
        await page.mouse.up();
        report.push(theme + ' handle hover ' + hover.icon.toFixed(2) + ' pressed ' + pressed.icon.toFixed(2) + ' [' + handleHover + ' | ' + handlePressed + ']');
        expect.soft(handleHover, theme + ' handle hover matches Download hover').toBe(downloadHover);
        expect.soft(handlePressed, theme + ' handle pressed matches Download pressed').toBe(downloadPressed);
        expect.soft(hover.icon, theme + ' handle hover icon contrast').toBeGreaterThanOrEqual(ICON_MIN);
        expect.soft(pressed.icon, theme + ' handle pressed icon contrast').toBeGreaterThanOrEqual(ICON_MIN);
      }
    } finally {
      await page.request.post('/api/v1/shelves/' + shelf.id + '/delete', { headers });
    }
    console.log(report.join('\n'));
  });

  test('the shelf drag handle shows the grab cursor at rest and grabbing while dragging', async ({ page, secondaryUser }) => {
    const csrf = await page.request.get('/api/v1/auth/csrf');
    const headers = { 'X-CSRFToken': (await csrf.json()).csrf_token as string };
    const created = await page.request.post('/api/v1/shelves', { headers, data: { name: 'Cursor ' + secondaryUser.username } });
    expect(created.ok(), await created.text()).toBeTruthy();
    const shelf = await created.json() as { id: number };
    try {
      await page.goto('/app');
      const handle = page.getByTestId('catalog-grid').locator('button[aria-label^="Add "][aria-label$=" to a shelf"]').first();
      await handle.locator('xpath=ancestor::*[@data-book-id][1]').hover();
      await expect(handle).toBeVisible();
      const cursor = () => handle.evaluate((el) => getComputedStyle(el).cursor);
      await handle.hover();
      expect(await cursor(), 'cursor at rest').toBe('grab');
      const box = (await handle.boundingBox())!;
      await page.mouse.down();
      await page.mouse.move(box.x + 160, box.y + 60, { steps: 8 });
      await expect(page.locator('[class*="ghost"]').first(), 'a drag is under way').toBeVisible();
      expect(await cursor(), 'cursor while dragging').toBe('grabbing');
      await page.keyboard.press('Escape');
      await page.mouse.up();
    } finally {
      await page.request.post('/api/v1/shelves/' + shelf.id + '/delete', { headers });
    }
  });

  test('shelf picker dialog rows show hover and press and keep their text at 4.5:1 or better in every theme', async ({ page, secondaryUser }) => {
    test.setTimeout(120_000);
    const csrf = await page.request.get('/api/v1/auth/csrf');
    const headers = { 'X-CSRFToken': (await csrf.json()).csrf_token as string };
    const created = await page.request.post('/api/v1/shelves', { headers, data: { name: 'Rows ' + secondaryUser.username } });
    expect(created.ok(), await created.text()).toBeTruthy();
    const shelf = await created.json() as { id: number; name?: string };
    const report: string[] = [];
    try {
      for (const theme of THEMES) {
        await page.goto('/app');
        await setTheme(page, theme);
        const handle = page.getByTestId('catalog-grid').locator('button[aria-label^="Add "][aria-label$=" to a shelf"]').first();
        await handle.locator('xpath=ancestor::*[@data-book-id][1]').hover();
        await handle.focus();
        await page.keyboard.press('Enter');
        const dialog = page.getByRole('dialog', { name: 'Add to shelf', exact: true });
        await expect(dialog).toBeVisible();
        const row = dialog.locator('li button').first();
        await expect(row).toBeVisible();
        await page.mouse.move(0, 0);
        const bg = () => row.evaluate((el) => getComputedStyle(el).backgroundColor);
        const restBg = await bg();
        const rest = await ratios(row);
        await row.hover();
        const hoverBg = await bg();
        const hover = await ratios(row);
        await page.mouse.down();
        const pressedBg = await bg();
        const pressed = await ratios(row);
        await page.mouse.move(0, 0);
        await page.mouse.up();
        report.push(theme + ' rows rest ' + rest.text.toFixed(2) + ' hover ' + hover.text.toFixed(2) + ' pressed ' + pressed.text.toFixed(2)
          + ' [' + restBg + ' | ' + hoverBg + ' | ' + pressedBg + ']');
        expect.soft(hoverBg, theme + ' row hover background differs from rest').not.toBe(restBg);
        expect.soft(pressedBg, theme + ' row pressed background differs from hover').not.toBe(hoverBg);
        expect.soft(pressedBg, theme + ' row pressed background differs from rest').not.toBe(restBg);
        expect.soft(rest.text, theme + ' row rest text contrast').toBeGreaterThanOrEqual(TEXT_MIN);
        expect.soft(hover.text, theme + ' row hover text contrast').toBeGreaterThanOrEqual(TEXT_MIN);
        expect.soft(pressed.text, theme + ' row pressed text contrast').toBeGreaterThanOrEqual(TEXT_MIN);
        await page.keyboard.press('Escape');
      }
    } finally {
      await page.request.post('/api/v1/shelves/' + shelf.id + '/delete', { headers });
    }
    console.log(report.join('\n'));
  });
});
