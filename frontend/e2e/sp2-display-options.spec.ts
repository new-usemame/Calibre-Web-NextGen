import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { assertNoHorizontalOverflow } from './utils';

function preferenceWrite(
  response: import('@playwright/test').Response,
  name: string,
  value: boolean,
) {
  if (!response.url().includes('/api/v1/account/preferences')
      || response.request().method() !== 'POST') return false;
  const body = response.request().postDataJSON() as {
    preferences?: Record<string, boolean>;
  };
  return body.preferences?.[name] === value;
}

test('Reading tags stay visible by default and the account preference hides them persistently', async ({ page }) => {
  const csrf = await page.request.get('/api/v1/auth/csrf').then((response) => response.json()) as {
    csrf_token: string;
  };
  const headers = { 'X-CSRFToken': csrf.csrf_token };
  await page.request.post('/api/v1/account/preferences', {
    headers,
    data: { preferences: { reading_tags_hidden: false } },
  });
  await page.addInitScript(() => localStorage.removeItem('cwng:reading-tags-hidden-v1'));
  await page.route(/\/api\/v1\/books\?.*/, async (route) => {
    const response = await route.fetch();
    const payload = await response.json() as { items?: Array<Record<string, unknown>> };
    if (payload.items?.[0]) {
      payload.items[0].in_progress = true;
      payload.items[0].read = false;
    }
    await route.fulfill({ response, json: payload });
  });

  await page.goto('/app');
  await expect(page.getByTestId('reading-badge').first()).toBeVisible();
  await page.getByTestId('catalog-view-settings').click();
  const toggle = page.getByTestId('show-reading-tags');
  await expect(toggle).toBeChecked();

  const hiddenSaved = page.waitForResponse((response) =>
    preferenceWrite(response, 'reading_tags_hidden', true));
  await toggle.click();
  expect((await hiddenSaved).ok()).toBeTruthy();
  await expect(toggle).not.toBeChecked();
  await expect(page.getByTestId('reading-badge')).toHaveCount(0);
  expect(await page.evaluate(() =>
    localStorage.getItem('cwng:reading-tags-hidden-v1'))).toBe('1');

  await page.reload();
  await expect(page.getByTestId('reading-badge')).toHaveCount(0);
  await page.getByTestId('catalog-view-settings').click();
  const restoredToggle = page.getByTestId('show-reading-tags');
  await expect(restoredToggle).not.toBeChecked();

  const visibleSaved = page.waitForResponse((response) =>
    preferenceWrite(response, 'reading_tags_hidden', false));
  await restoredToggle.click();
  expect((await visibleSaved).ok()).toBeTruthy();
  await expect(restoredToggle).toBeChecked();
  await expect(page.getByTestId('reading-badge').first()).toBeVisible();
  await page.unrouteAll({ behavior: 'wait' });
});

test('View settings radios use the active theme accent', async ({ page }) => {
  await page.goto('/app');
  await page.getByTestId('catalog-view-settings').click();
  await page.getByRole('radio', { name: 'Dense' }).check();
  await page.getByRole('radio', { name: '3' }).check();

  for (const radio of [
    page.getByRole('radio', { name: 'Dense' }),
    page.getByRole('radio', { name: '3' }),
  ]) {
    const colors = await radio.evaluate((input) => {
      const probe = document.createElement('span');
      probe.style.color = 'var(--accent)';
      document.body.append(probe);
      const themeAccent = getComputedStyle(probe).color;
      probe.remove();
      return { radio: getComputedStyle(input).accentColor, themeAccent };
    });
    expect(colors.radio).toBe(colors.themeAccent);
  }

  await page.getByRole('radio', { name: 'Dense' }).focus();
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByRole('radio', { name: 'Compact' })).toBeChecked();
  await page.getByRole('radio', { name: '3' }).focus();
  await page.keyboard.press('ArrowRight');
  await expect(page.getByRole('radio', { name: '4' })).toBeChecked();

  // The extra preference makes the menu taller than short desktop and mobile
  // viewports. Keyboard focus must reveal the final option inside the menu.
  const menu = page.getByTestId('catalog-view-settings-menu');
  const lastRowCount = page.getByRole('radio', { name: '6', exact: true });
  await lastRowCount.focus();
  await expect(lastRowCount).toBeInViewport();
  const bounds = await Promise.all([menu.boundingBox(), lastRowCount.boundingBox()]);
  expect(bounds[0]).not.toBeNull();
  expect(bounds[1]).not.toBeNull();
  expect(bounds[1]!.y + bounds[1]!.height)
    .toBeLessThanOrEqual(bounds[0]!.y + bounds[0]!.height);

  // The row-count change refetches the list, which briefly disables Export in
  // this menu (#2475). Grade the settled colours, not a frame of the fade back.
  await expect(menu.getByRole('button', { name: 'Export CSV' })).toBeEnabled();
  // The keyboard checks above scroll the page to reveal the last option, and
  // how far depends on what sits above the toolbar (a help announcement, the
  // intro card, state other lanes change on the shared server). At some
  // offsets the sticky top bar covers half of the read-status filter row, and
  // axe reports Unread and Read as partially obscured 20.7px targets (#2654,
  // CI run 43248923191). That is the page mid-scroll, not a control that is
  // too small, so the scan grades the toolbar and the open menu from the top.
  await page.evaluate(() => window.scrollTo(0, 0));
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
  await page.evaluate(() => new Promise<void>((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
  }));
  await expect(menu).toBeVisible();
  await menu.evaluate(element => Promise.all(element.getAnimations({ subtree: true })
    .filter(animation => Number.isFinite(animation.effect?.getComputedTiming().endTime))
    .map(animation => animation.finished)));
  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  // Report every failing node, not just the rule id: #2654 has failed this
  // scan intermittently with only "target-size" in the log, which cannot name
  // the element or its measured size. axe's failureSummary carries the size.
  expect(results.violations
    .filter((violation) => ['critical', 'serious'].includes(violation.impact ?? ''))
    .flatMap((violation) => violation.nodes.map((node) => [
      violation.id,
      JSON.stringify(node.target),
      (node.failureSummary ?? '').replace(/\s+/g, ' ').trim(),
      node.html.slice(0, 200),
    ].join(' | ')))).toEqual([]);
});

test('library density control persists and produces a denser mobile grid', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto('/app');
  await page.getByRole('button', { name: 'View settings' }).click();
  await page.getByRole('radio', { name: 'Dense' }).check();
  await expect(page.getByRole('radio', { name: 'Dense' })).toBeChecked();
  expect(await page.evaluate(() => localStorage.getItem('cwng:catalog-density-v1'))).toBe('dense');
  await page.reload();
  const cards = page.locator('a[aria-label^="Open details for"]');
  if (await cards.count() >= 4) {
    const tops = await cards.evaluateAll((nodes) => nodes.slice(0, 4).map((node) => node.getBoundingClientRect().top));
    expect(new Set(tops.map(Math.round)).size).toBe(1);
  }
  await assertNoHorizontalOverflow(page);
});

test('series offers the remembered grid/list alternative', async ({ page }) => {
  await page.goto('/app');
  const series = await page.evaluate(async () => {
    const response = await fetch('/api/v1/series');
    return response.ok ? (await response.json()).items?.[0] : null;
  });
  test.skip(!series, 'seed has no series');
  await page.goto(`/app/series/${series.id}`);
  await page.getByRole('button', { name: 'List view' }).click();
  await expect(page.getByRole('button', { name: 'List view' })).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate(() => localStorage.getItem('cwng:series-presentation-v1'))).toBe('list');
});

test('book detail exposes imported name, tag disclosure, and semantic progress', async ({ page }) => {
  await page.goto('/app');
  const book = await page.evaluate(async () => {
    const response = await fetch('/api/v1/books?per_page=1');
    return response.ok ? (await response.json()).items?.[0] : null;
  });
  test.skip(!book, 'seed has no book');
  await page.route(`**/api/v1/books/${book.id}`, async (route) => {
    const response = await route.fetch();
    const detail = await response.json();
    detail.original_filename = 'reader-selected-name.epub';
    detail.in_progress = true;
    detail.kosync_progress = 42.4;
    // 25 tags, not 10: the disclosure now only collapses when it hides at
    // least three tags, and its cap is 20 above the 700px cutover (#2080).
    // This spec is about the control's accessible name and expand behaviour,
    // so it needs a list that genuinely collapses in BOTH projects.
    detail.tags = Array.from({ length: 25 }, (_, i) => ({ id: i + 1000, name: `SP2 tag ${i + 1}` }));
    await route.fulfill({ response, json: detail });
  });
  try {
    await page.goto(`/app/book/${book.id}`);
    await expect(page.getByText('reader-selected-name.epub')).toBeVisible();
    const progress = page.getByRole('progressbar', { name: 'Reading progress' });
    await expect(progress).toHaveAttribute('aria-valuenow', '42');
    const disclosure = page.locator('button[aria-controls="book-tags"]');
    await expect(disclosure).toHaveAccessibleName('Show all 25 tags');
    await expect(page.getByText('SP2 tag 25')).toHaveCount(0);
    await disclosure.click();
    await expect(disclosure).toHaveAttribute('aria-expanded', 'true');
    await expect(page.getByText('SP2 tag 25')).toBeVisible();
  } finally {
    // The detail can revalidate while its disclosures change. Settle this
    // test's interceptors before the context disposes route.fetch responses.
    await page.unrouteAll({ behavior: 'wait' });
  }
});

test('Customize panel can restore hidden Table view', async ({ page }) => {
  await page.goto('/app');
  // The Customize control lives in the sidebar, which is a drawer at mobile
  // widths — the button exists in the DOM but never becomes visible, so the
  // click times out at 45s. Open the drawer first when it is there. (Same
  // shape as the collapsed search field; the suite's sidebar spec already
  // drives the hamburger this way.)
  //
  // Wait for catalog content BEFORE probing for the hamburger: the TopBar
  // mounts asynchronously after goto resolves, and isVisible() is a one-shot
  // probe — under CI load it ran before the hamburger existed, skipped the
  // click, and the Customize click then retried against a closed drawer for
  // the full 45s (first attempt on #2006's run; the retry, warm, took 1.1s).
  // mobile.spec.ts's drawer spec uses this same content-first ordering.
  await expect(page.locator('a[href*="/book/"]').first()).toBeVisible();
  const hamburger = page.getByRole('button', { name: /open navigation/i });
  if (await hamburger.isVisible().catch(() => false)) await hamburger.click();
  await page.getByRole('button', { name: 'Customize navigation' }).click();
  const table = page.getByRole('checkbox', { name: 'Show Table view' });
  await expect(table).toBeVisible();
  if (!(await table.isChecked())) await table.check();
  await page.getByRole('button', { name: 'Done' }).click();
  await expect(page.getByRole('link', { name: 'Table view' })).toBeVisible();
});

test('login presents magic link and every configured provider in one named row', async ({ page }) => {
  await page.route('**/api/v1/auth/me', (route) => route.fulfill({
    status: 401, contentType: 'application/json',
    body: JSON.stringify({ error: { code: 'unauthenticated', message: 'Login required' } }),
  }));
  await page.route('**/api/v1/auth/config', (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({
      instance_name: 'Library', public_registration: false, register_email: false,
      mail_configured: false, standard_login_disabled: false, remote_login: true,
      oauth_providers: [
        { id: 1, name: 'Login with GitHub', url: '/oauth/github' },
        { id: 3, name: 'Continue with Household SSO', url: '/oauth/generic' },
      ],
    }),
  }));
  await page.goto('/app');
  const group = page.getByRole('group', { name: 'Login with' });
  await expect(group.getByRole('link', { name: 'Magic link' })).toBeVisible();
  await expect(group.getByRole('link', { name: 'Login with GitHub' })).toBeVisible();
  await expect(group.getByRole('link', { name: 'Continue with Household SSO' })).toBeVisible();
  await expect(page.getByText('generic', { exact: true })).toHaveCount(0);
});

test('shelf detail action toolbar never widens the body at 375px', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const csrfResponse = await page.request.get('/api/v1/auth/csrf');
  const { csrf_token } = await csrfResponse.json() as { csrf_token: string };
  const headers = { 'X-CSRFToken': csrf_token };
  const created = await page.request.post('/api/v1/shelves', {
    headers,
    data: { name: `sp2-overflow-${Date.now()}` },
  });
  expect(created.ok(), 'shelf create should succeed').toBeTruthy();
  const shelfId = ((await created.json()) as { id: number }).id;
  try {
    await page.goto(`/app/shelf/${shelfId}`);
    await expect(page.locator('h1')).toBeVisible();
    const widths = await page.evaluate(() => ({ scroll: document.body.scrollWidth, client: document.body.clientWidth }));
    expect(widths.scroll, 'body.scrollWidth must not exceed body.clientWidth at 375px').toBeLessThanOrEqual(widths.client);
  } finally {
    await page.request.post(`/api/v1/shelves/${shelfId}/delete`, { headers }).catch(() => {});
  }
});

test('View settings keep the focused option in sight when the menu loses height', async ({ page }) => {
  await page.goto('/app');
  await page.getByTestId('catalog-view-settings').click();
  const menu = page.getByTestId('catalog-view-settings-menu');
  const last = page.getByRole('radio', { name: '6', exact: true });
  await last.focus();
  await expect(last).toBeInViewport();
  const before = (await menu.boundingBox())!.height;

  const size = page.viewportSize()!;
  await page.setViewportSize({ width: size.width, height: size.height - 120 });
  await expect.poll(async () => (await menu.boundingBox())!.height).toBeLessThan(before);
  await expect(last).toBeInViewport();
});
