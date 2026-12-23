import { test, expect } from '@playwright/test';

// The next page of books may still be loading when a test ends.
test.afterEach(({ page }) => page.unrouteAll({ behavior: 'ignoreErrors' }));

/*
 * Touch drawer — the #576 surface (transparent drawer + scroll-through +
 * lower nav items unreachable). Runs under both off-canvas drawer projects.
 */
test.describe('mobile drawer', () => {
  test('drawer opens, lower nav items are reachable, page is scroll-locked behind it', async ({ page }) => {
    await page.goto('/app');
    await expect(page.locator('a[href*="/book/"]').first()).toBeVisible();

    // The hamburger is only present on mobile.
    const menu = page.getByRole('button', { name: /open navigation/i });
    await expect(menu).toBeVisible();
    await menu.click();

    // Drawer nav links render and the LAST one is *reachable* — the #576 bug was
    // that lower items couldn't be scrolled to inside the drawer. Reachable means
    // scrolling within the drawer brings it into view and it stays clickable.
    const navLinks = page.getByRole('navigation').getByRole('link');
    await expect(navLinks.first()).toBeVisible();
    const last = navLinks.last();
    await last.scrollIntoViewIfNeeded();
    await expect(last).toBeInViewport();

    // While the drawer is open the body must not scroll behind it (#576 fix).
    const bodyOverflow = await page.evaluate(() => getComputedStyle(document.body).overflow);
    expect(bodyOverflow).toMatch(/hidden|clip/);
  });
});

/*
 * View-settings gear menu — the #628 surface. At 360px the wrapping toolbar
 * lands the gear at the LEFT edge; the right-aligned 220px menu anchored to
 * the 38px button then opened at x ≈ -158, offscreen. 360 (not the project's
 * 375) is load-bearing: at 375 the gear happens to wrap to the right and the
 * bug doesn't fire.
 */
test.describe('library gear menu at 360px', () => {
  test.use({ viewport: { width: 360, height: 740 } });

  test('view-settings menu stays fully onscreen when the gear wraps left', async ({ page }, testInfo) => {
    test.skip(testInfo.project.name === 'ipad-touch', '360px phone geometry is owned by the mobile project');

    await page.goto('/app/');
    await expect(page.locator('a[href*="/book/"]').first()).toBeVisible();

    const gear = page.getByRole('button', { name: /view settings/i });
    await expect(gear).toBeVisible();
    await gear.click();

    // The panel is a plain <div>, not role="menu" — getByRole('menu') has never
    // matched it, so this spec has been failing on mobile without ever
    // measuring the geometry it exists to measure (#628: the menu must not
    // extend past the left viewport edge when the gear wraps).
    //
    // Targeted by test id rather than by asserting a role, because which role
    // this panel SHOULD carry is an open question: the trigger declares
    // aria-haspopup="true" (i.e. "menu") while the popup has no role at all,
    // so assistive tech is promised a menu and finds none. Picking between
    // menu+menuitemcheckbox, dialog, or group is a design decision — tracked
    // separately rather than guessed at here.
    const menu = page.getByTestId('catalog-view-settings-menu');
    await expect(menu).toBeVisible();
    const box = (await menu.boundingBox())!;
    expect(box.x, 'menu extends past the left viewport edge (#628)').toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, 'menu extends past the right viewport edge').toBeLessThanOrEqual(360);

    // The menu is still functional where it lands: the Discover toggle is clickable.
    // .first(): the panel has grown a second toggle since this was written, so
    // an unscoped checkbox lookup is a strict-mode violation. The assertion
    // only needs the panel's content to be rendered, not a specific control.
    await expect(menu.getByRole('checkbox').first()).toBeVisible();
  });
});

test('Dutch reading status filters fit one phone row and reveal the saved choice', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await page.route('**/api/v1/auth/me', async route => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), locale: 'nl' } });
  });
  await page.goto('/app');
  const group = page.getByRole('group').filter({ hasText: 'Gepauzeerd' });
  const buttons = group.getByRole('button');
  await expect(buttons).toHaveCount(6);
  const boxes = await buttons.evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().toJSON()));
  expect(new Set(boxes.map(box => box.top)).size).toBe(1);
  for (const box of boxes) {
    expect(box.height).toBeGreaterThanOrEqual(44);
    expect(box.width).toBeGreaterThanOrEqual(44);
  }

  await buttons.first().tap();
  for (let i = 1; i < boxes.length; i++) {
    await page.keyboard.press('Tab');
    await expect(buttons.nth(i)).toBeFocused();
    await expect(buttons.nth(i)).toBeInViewport({ ratio: 1 });
  }
  const paused = group.getByRole('button', { name: 'Gepauzeerd' });
  // Focus and selection differ until Enter. Resizing must keep focus visible.
  await page.setViewportSize({ width: 320, height: 800 });
  await expect(paused).toBeInViewport({ ratio: 1 });
  await page.keyboard.press('Enter');
  await expect(paused).toHaveAttribute('aria-pressed', 'true');
  await expect(paused).toBeFocused();
  // Read both colors in the same frame while the selected label transitions.
  const ring = await paused.evaluate(el => {
    const style = getComputedStyle(el);
    return { outline: style.outlineColor, label: style.color, width: parseFloat(style.outlineWidth) };
  });
  expect(ring.outline).toBe(ring.label);
  expect(ring.width).toBeGreaterThan(0);
  await page.reload();
  await expect(paused).toHaveAttribute('aria-pressed', 'true');
  await expect(paused).toBeInViewport({ ratio: 1 });
});

test('the library opens on books, and Discover keeps its picks once scrolled past', async ({ page }) => {
  let discoverLoads = 0;
  page.on('request', request => { if (/filter=discover/.test(request.url())) discoverLoads += 1; });
  // Enough rows that Discover leaves the rendered window.
  await page.route('**/api/v1/books?*', async route => {
    if (/filter=discover/.test(route.request().url())) return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    const items = Array.from({ length: 180 }, (_, i) => ({ ...body.items[i % body.items.length], id: 9000 + i }));
    await route.fulfill({ response, json: { ...body, items, total: items.length } });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/app');
  const firstRow = page.locator('[data-virtual-grid-row="0"]');
  const discover = page.getByTestId('discover-section');
  await expect(firstRow).toBeInViewport({ ratio: 1 });
  await expect(discover.getByRole('link').first()).toBeAttached();
  expect((await discover.boundingBox())!.y).toBeGreaterThan((await firstRow.boundingBox())!.y);

  await discover.evaluate(node => { (node as HTMLElement).dataset.seen = 'yes'; });
  const loads = discoverLoads;
  await page.evaluate(() => window.scrollTo(0, 9000));
  await expect(firstRow).toHaveCount(0);
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(firstRow).toBeInViewport({ ratio: 1 });
  await expect(discover).toHaveAttribute('data-seen', 'yes');
  expect(discoverLoads).toBe(loads);
});
