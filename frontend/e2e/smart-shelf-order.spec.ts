import type { Locator, Page } from '@playwright/test';
import { test, expect } from './fixtures';
import { assertNoHorizontalOverflow, assertNoPageErrors, collectPageErrors } from './utils';

/*
 * #3281: dragging on the Smart shelves page sets one personal order that the
 * sidebar shares. Runs as a throwaway user with its own shelves, so nothing
 * here reorders a shared account. Other specs may share public shelves with
 * everyone at any moment, so only this user's own are looked at.
 */

let own: string[] = [];
test.beforeEach(async ({ secondaryUser }) => {
  const { request } = secondaryUser.context;
  const { csrf_token } = await (await request.get('/api/v1/auth/csrf')).json() as { csrf_token: string };
  own = [];
  for (let i = 1; i <= 6; i++) {
    const created = await request.post('/magicshelf', { headers: { 'X-CSRFToken': csrf_token }, data: {
      name: `0 Shelf ${i}`, icon: '🪄',
      rules: { condition: 'AND', rules: [{ id: 'title', field: 'title', type: 'string', operator: 'contains', value: 'x' }] },
    } });
    expect(created.status()).toBe(200);
    own.push(String((await created.json() as { shelf_id: number }).shelf_id));
  }
});

const ids = (links: Element[]) => links.map((a) => a.getAttribute('href')!.split('/').pop()!);
const pageOrder = async (page: Page) =>
  (await page.locator('main li a[draggable="false"]').evaluateAll(ids)).filter((id) => own.includes(id));
const sidebarOrder = async (page: Page) =>
  (await page.locator('#sidebar-smart-shelves a').evaluateAll(ids)).filter((id) => own.includes(id));
const link = (page: Page, id: string) => page.locator(`main li a[draggable="false"][href$="/magic/${id}"]`);
const handle = (page: Page, id: string) =>
  page.locator('main li').filter({ has: page.locator(`a[href$="/magic/${id}"]`) }).getByRole('button', { name: /^Reorder / });

async function open(page: Page) {
  await page.goto('/app/magic');
  await expect(handle(page, own[5])).toBeVisible();
  await expect.poll(() => sidebarOrder(page)).toEqual(own);
  expect(await pageOrder(page), 'A–Z until somebody reorders').toEqual(own);
}

async function centre(locator: Locator) {
  const box = (await locator.boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

const saved = (page: Page) => page.waitForResponse((r) =>
  r.url().endsWith('/api/v1/magicshelves/order') && r.request().method() === 'POST');

test('dragging a card by mouse reorders the page and the sidebar, and it stays', async ({ secondaryUser }) => {
  const { page } = secondaryUser;
  await page.setViewportSize({ width: 1280, height: 900 });
  const errors = collectPageErrors(page);
  await open(page);

  // By the card itself: the release over its link must not open the shelf.
  const from = await centre(link(page, own[2]));
  const to = await centre(link(page, own[0]));
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 12 });
  const response = saved(page);
  await page.mouse.up();
  expect((await response).status()).toBe(200);

  const wanted = [own[2], own[0], own[1], ...own.slice(3)];
  await expect.poll(() => pageOrder(page)).toEqual(wanted);
  await expect.poll(() => sidebarOrder(page)).toEqual(wanted);
  await expect(page).toHaveURL(/\/app\/magic$/);
  await page.reload();
  await expect.poll(() => pageOrder(page)).toEqual(wanted);
  await expect.poll(() => sidebarOrder(page)).toEqual(wanted);

  // Escape puts the card back where it came from.
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 6 });
  await page.keyboard.press('Escape');
  await page.mouse.up();
  expect(await pageOrder(page)).toEqual(wanted);

  // Also when the button comes up later, with the pointer still over that card.
  // (Once the cards have slid home, or the press and the release hit different ones.)
  await page.waitForTimeout(400);
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 12, from.y, { steps: 3 });
  await page.keyboard.press('Escape');
  await page.waitForTimeout(400);
  await page.mouse.up();
  await page.waitForTimeout(200);
  await expect(page, 'letting go after Escape does not open the shelf').toHaveURL(/\/app\/magic$/);

  await page.getByRole('button', { name: 'Sort A–Z' }).click();
  await expect.poll(() => pageOrder(page)).toEqual(own);
  await expect.poll(() => sidebarOrder(page)).toEqual(own);
  // An ordinary click still opens a shelf.
  await link(page, own[0]).click();
  await expect(page).toHaveURL(new RegExp(`/magic/${own[0]}$`));
  assertNoPageErrors(errors);
});

test('arrow keys on the handle move a shelf and keep the focus on it', async ({ secondaryUser }) => {
  const { page } = secondaryUser;
  await open(page);
  await handle(page, own[0]).focus();
  for (const [key, wanted] of [
    ['ArrowDown', [own[1], own[0], ...own.slice(2)]],
    ['ArrowRight', [own[1], own[2], own[0], ...own.slice(3)]],
  ] as const) {
    const response = saved(page);
    await page.keyboard.press(key);
    expect((await response).status()).toBe(200);
    await expect.poll(() => pageOrder(page)).toEqual(wanted);
    await expect(handle(page, own[0])).toBeFocused();
  }
  await page.reload();
  await expect.poll(() => pageOrder(page)).toEqual([own[1], own[2], own[0], ...own.slice(3)]);
});

test('a save that fails puts both lists back and says so', async ({ secondaryUser }) => {
  const { page } = secondaryUser;
  await open(page);
  await page.route('**/api/v1/magicshelves/order', (route) => route.fulfill({ status: 500, json: {} }));
  await handle(page, own[0]).press('ArrowDown');
  await expect(page.getByTestId('notice')).toContainText('Could not save the new order');
  expect(await pageOrder(page)).toEqual(own);
  expect(await sidebarOrder(page)).toEqual(own);
});

test('on a phone a finger drags by the handle, past the edge of the screen', async ({ secondaryUser, browser, browserName, baseURL }) => {
  test.skip(browserName !== 'chromium', 'synthetic touch goes through CDP');
  const context = await browser.newContext({
    baseURL, viewport: { width: 390, height: 664 }, hasTouch: true, isMobile: true,
    storageState: await secondaryUser.context.storageState(),
  });
  try {
    const page = await context.newPage();
    await open(page);
    const cdp = await context.newCDPSession(page);
    const touch = (type: 'touchStart' | 'touchMove' | 'touchEnd', touchPoints: { x: number; y: number }[]) =>
      cdp.send('Input.dispatchTouchEvent', { type, touchPoints });

    // A finger on the card, not the handle, scrolls and reorders nothing.
    const body = await centre(link(page, own[1]));
    await touch('touchStart', [body]);
    for (let y = body.y; y > body.y - 200; y -= 20) await touch('touchMove', [{ x: body.x, y }]);
    await touch('touchEnd', []);
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(50);
    expect(await pageOrder(page)).toEqual(own);

    // Opened again: the swipe above can still be coasting, and moves the handle.
    await open(page);
    const end = await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
    const at = await centre(handle(page, own[0]));
    await touch('touchStart', [at]);
    for (let y = at.y; y < 650; y += 25) await touch('touchMove', [{ x: at.x, y }]);
    // Held at the bottom edge, the page scrolls to its end and no further.
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThanOrEqual(end - 1);
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => window.scrollY)).toBeLessThanOrEqual(end + 1);
    const response = saved(page);
    await touch('touchEnd', []);
    expect((await response).status()).toBe(200);
    await expect.poll(() => pageOrder(page)).toEqual([...own.slice(1), own[0]]);
    await assertNoHorizontalOverflow(page);
  } finally {
    await context.close();
  }
});
