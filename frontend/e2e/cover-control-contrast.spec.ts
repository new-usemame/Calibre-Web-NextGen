import { test, expect } from './fixtures';
import type { Locator, Page } from '@playwright/test';
import { libraryCards } from './utils';

// The next page of books may still be loading when a test ends.
test.afterEach(({ page }) => page.unrouteAll({ behavior: 'ignoreErrors' }));

/* Hover and press feedback on the cover buttons has to keep the icon visible
   in every theme, and a pressed chooser row has to keep its text readable. */
const THEMES = ['light', 'sepia', 'dark', 'midnight', 'high-contrast'];
const ICON_MIN = 3;
const TEXT_MIN = 4.5;

type Rgba = [number, number, number, number];

function parse(color: string): Rgba {
  const srgb = color.match(/color\(srgb ([^)]+)\)/);
  if (srgb) {
    const parts = srgb[1].split(/[\s/]+/).filter(Boolean).map(Number);
    return [parts[0] * 255, parts[1] * 255, parts[2] * 255, parts.length > 3 ? parts[3] : 1];
  }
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

const DE_MIN = 10;
const BG_CONTRAST_MIN = 1.3;

type Lab = [number, number, number];

function lab([r, g, b]: Rgba): Lab {
  const lin = (c: number) => { c /= 255; return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  const [rl, gl, bl] = [lin(r), lin(g), lin(b)];
  const f = (t: number) => t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116;
  const fx = f((0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl) / 0.95047);
  const fy = f(0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl);
  const fz = f((0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl) / 1.08883);
  return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
}

/** CIEDE2000 colour difference. */
function deltaE2000(c1: Rgba, c2: Rgba) {
  const [L1, a1, b1] = lab(c1);
  const [L2, a2, b2] = lab(c2);
  const C1 = Math.hypot(a1, b1), C2 = Math.hypot(a2, b2), Cb = (C1 + C2) / 2;
  const G = 0.5 * (1 - Math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)));
  const a1p = (1 + G) * a1, a2p = (1 + G) * a2;
  const C1p = Math.hypot(a1p, b1), C2p = Math.hypot(a2p, b2);
  const h1 = (Math.atan2(b1, a1p) * 180 / Math.PI + 360) % 360, h2 = (Math.atan2(b2, a2p) * 180 / Math.PI + 360) % 360;
  const dLp = L2 - L1, dCp = C2p - C1p;
  let dhp = 0;
  if (C1p * C2p !== 0) {
    if (Math.abs(h2 - h1) <= 180) dhp = h2 - h1;
    else if (h2 - h1 > 180) dhp = h2 - h1 - 360;
    else dhp = h2 - h1 + 360;
  }
  const dHp = 2 * Math.sqrt(C1p * C2p) * Math.sin(dhp * Math.PI / 360);
  const Lbp = (L1 + L2) / 2, Cbp = (C1p + C2p) / 2;
  let hbp = h1 + h2;
  if (C1p * C2p !== 0) {
    if (Math.abs(h1 - h2) <= 180) hbp = (h1 + h2) / 2;
    else if (h1 + h2 < 360) hbp = (h1 + h2 + 360) / 2;
    else hbp = (h1 + h2 - 360) / 2;
  }
  const rad = (d: number) => d * Math.PI / 180;
  const T = 1 - 0.17 * Math.cos(rad(hbp - 30)) + 0.24 * Math.cos(rad(2 * hbp)) + 0.32 * Math.cos(rad(3 * hbp + 6)) - 0.2 * Math.cos(rad(4 * hbp - 63));
  const dth = 30 * Math.exp(-(((hbp - 275) / 25) ** 2));
  const RC = 2 * Math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7));
  const SL = 1 + 0.015 * (Lbp - 50) ** 2 / Math.sqrt(20 + (Lbp - 50) ** 2);
  const SC = 1 + 0.045 * Cbp, SH = 1 + 0.015 * Cbp * T;
  const RT = -Math.sin(rad(2 * dth)) * RC;
  return Math.sqrt((dLp / SL) ** 2 + (dCp / SC) ** 2 + (dHp / SH) ** 2 + RT * (dCp / SC) * (dHp / SH));
}

async function rowPaint(row: Locator) {
  const p = await painted(row);
  const bg = flatten(p.layers);
  return {
    bg,
    text: contrast(parse(p.color), bg),
    bar: await row.evaluate((el) => getComputedStyle(el).boxShadow),
    textX: await row.evaluate((el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return range.getBoundingClientRect().left - el.getBoundingClientRect().left;
    }),
  };
}

function visibleEnough(a: Rgba, b: Rgba) {
  return deltaE2000(a, b) >= DE_MIN || contrast(a, b) >= BG_CONTRAST_MIN;
}

test.describe('cover control contrast', () => {
  test.skip(({ hasTouch }) => hasTouch === true, 'hover and press feedback is for pointer devices');

  test('hover and pressed cover buttons keep the icon at 3:1 or better in every theme', async ({ page }) => {
    test.setTimeout(120_000);
    const report: string[] = [];
    for (const theme of THEMES) {
      await page.goto('/app');
      await setTheme(page, theme);
      const details = libraryCards(page).first();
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
      const details = libraryCards(page).first();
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

  test('shelf picker dialog rows show a clearly visible hover and press and keep their text at 4.5:1 or better in every theme', async ({ page, secondaryUser }) => {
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
        const rest = await rowPaint(row);
        await row.hover();
        const hover = await rowPaint(row);
        await page.mouse.down();
        const pressed = await rowPaint(row);
        await page.mouse.move(0, 0);
        await page.mouse.up();
        const deHover = deltaE2000(rest.bg, hover.bg), dePressed = deltaE2000(hover.bg, pressed.bg);
        const crHover = contrast(rest.bg, hover.bg), crPressed = contrast(hover.bg, pressed.bg);
        const fmt = (c: Rgba) => 'rgb(' + c.slice(0, 3).map(Math.round).join(', ') + ')';
        report.push(theme + ' rows hover vs rest dE ' + deHover.toFixed(1) + ' cr ' + crHover.toFixed(2)
          + ' | pressed vs hover dE ' + dePressed.toFixed(1) + ' cr ' + crPressed.toFixed(2)
          + ' | text rest ' + rest.text.toFixed(2) + ' hover ' + hover.text.toFixed(2) + ' pressed ' + pressed.text.toFixed(2)
          + ' [' + fmt(rest.bg) + ' | ' + fmt(hover.bg) + ' | ' + fmt(pressed.bg) + ']');
        expect.soft(visibleEnough(rest.bg, hover.bg), theme + ' row hover background visibly differs from rest (dE ' + deHover.toFixed(1) + ', ratio ' + crHover.toFixed(2) + ')').toBe(true);
        expect.soft(visibleEnough(hover.bg, pressed.bg), theme + ' row pressed background visibly differs from hover (dE ' + dePressed.toFixed(1) + ', ratio ' + crPressed.toFixed(2) + ')').toBe(true);
        expect.soft(hover.bar, theme + ' row hover shows a left accent bar').toMatch(/inset/);
        expect.soft(hover.textX, theme + ' row text does not move on hover').toBeCloseTo(rest.textX, 1);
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
