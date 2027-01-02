import { test, expect, Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { snapshotReaderFrameForAxe } from './readerAxeSnapshot';
import { supportAskIsDue } from './support-ask';

const isPhoneProject = () => test.info().project.name === 'mobile';

/*
 * Automated accessibility gate (WCAG 2.2 AA) — Layer 2 of the verification system.
 *
 * After the 2026-07-04 remediation this gate FAILS on any 'critical' OR 'serious'
 * axe violation across the app's routes, plus keyboard/focus invariants axe can't
 * see (skip link, single <main>, no nested card tab stop). The cross-device
 * drawer keyboard contract lives in sidebar-drawer-a11y.spec.ts. KNOWN is the
 * named-debt allowlist (Class 9): it must stay EMPTY —
 * add a rule id ONLY with a tracking note and a follow-up, never to silence a red.
 *
 * See ~/.claude/skills/CWNG_a11y (the growing a11y skill) for how to grow this.
 */
const FAIL_IMPACTS = ['critical', 'serious'];

// Named debt only. EMPTY is the goal. { 'rule-id': 'why + tracking issue' }.
const KNOWN: Record<string, string> = {};

// Axe compares rendered color endpoints; normal-motion interaction specs keep
// their real transitions. global.css turns this preference into effectively
// zero durations, and axeScan asserts the context option reached the page.
test.use({ contextOptions: { reducedMotion: 'reduce' } });

async function axeScan(page: Page, label: string, themes: readonly ('dark' | 'light')[] = ['dark', 'light']) {
  await page.waitForLoadState('networkidle');
  // Clear any resting-pointer :hover before measuring: the navigation click
  // leaves the mouse at the old click point, and whatever link happens to sit
  // under it on the new page renders in its hover colour — axe would then grade
  // a transient interaction state as the resting contrast (flaky by layout).
  // (0,0) is page chrome padding, not a control, and never waits or scrolls.
  await page.mouse.move(0, 0);
  expect(
    await page.evaluate(() => matchMedia('(prefers-reduced-motion: reduce)').matches),
    'the a11y harness must disable transitions before comparing theme endpoints',
  ).toBe(true);
  for (const theme of themes) {
    await page.evaluate(async (slug) => {
      document.documentElement.setAttribute('data-theme', slug);
      // WebKit can expose a new surface color before descendants have painted
      // their inherited text color. Scan the settled palette, not that frame.
      await new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve())));
    }, theme);
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
      .analyze();

    const counts = (i: string) => results.violations.filter((v) => v.impact === i).length;
    test.info().annotations.push({
      type: 'axe',
      description: `${label}/${theme} — critical:${counts('critical')} serious:${counts('serious')} moderate:${counts('moderate')}`,
    });

    const failing = results.violations
      .filter((v) => FAIL_IMPACTS.includes(v.impact || ''))
      .filter((v) => !(v.id in KNOWN));

    // Surface the exact offending nodes so a failure is actionable, not a mystery.
    for (const v of failing) {
      for (const n of v.nodes) {
        console.log(`[a11y:${label}/${theme}] ${v.id} @ ${JSON.stringify(n.target)} :: ${(n.failureSummary || '').replace(/\n/g, ' ')}`);
      }
    }

    expect(
      failing.map((v) => `${v.id} [${v.impact}] — ${v.help} (${v.nodes.length} node/s)`),
      `Accessibility violations on ${label}/${theme}:\n${failing
        .map((v) => `  ${v.id} [${v.impact}]: ${v.helpUrl}`)
        .join('\n')}`,
    ).toEqual([]);
  }
}

// ── axe across the app's routes ──────────────────────────────────────────────
test('grid: no critical/serious a11y violations', async ({ page }) => {
  await page.goto('/app');
  await page.locator('a[href*="/book/"]').first().waitFor({ state: 'visible' }).catch(() => {});
  await axeScan(page, 'grid');
});

test('book detail: no critical/serious a11y violations', async ({ page }) => {
  await page.goto('/app');
  await page.locator('a[href*="/book/"]').first().click();
  await expect(page).toHaveURL(/\/book\/\d+/);
  await axeScan(page, 'book-detail');
});

test('edit book: no critical/serious a11y violations', async ({ page }) => {
  await page.goto('/app');
  const href = await page.locator('a[href*="/book/"]').first().getAttribute('href');
  const idMatch = href?.match(/\/book\/(\d+)/);
  test.skip(!idMatch, 'no book available');
  await page.goto(`/app/book/${idMatch![1]}/edit`);
  await axeScan(page, 'edit-book');
  const seriesIndex = page.getByRole('spinbutton').and(page.locator('input[name="series_index"]'));
  await seriesIndex.fill('2.5');
  await seriesIndex.press('ArrowUp');
  await expect(seriesIndex).toHaveValue('3.5');
  await seriesIndex.press('ArrowDown');
  await expect(seriesIndex).toHaveValue('2.5');
  expect(await seriesIndex.evaluate((field: HTMLInputElement) => field.checkValidity())).toBe(true);
});

test('smart shelf builder: no critical/serious a11y violations', async ({ page }) => {
  await page.goto('/app/magic/new');
  // The signed-in test user may use any supported locale. Identify the route by
  // structure rather than an English accessible name, and pin its one-landmark
  // invariant so a nested page-level <main> cannot return.
  await expect(page.locator('main#main h1')).toBeVisible();
  await expect(page.locator('main')).toHaveCount(1);
  await axeScan(page, 'smart-shelf-builder');
});

for (const [label, path] of [
  ['account', '/app/account'],
  ['devices', '/app/account/devices'],
  ['advanced-search', '/app/search'],
  ['shelves', '/app/shelves'],
  ['duplicates', '/app/duplicates'],
  ['admin', '/app/admin'],
] as const) {
  test(`${label}: no critical/serious a11y violations`, async ({ page }) => {
    if (isPhoneProject()) test.skip(); // covered on desktop; keep the mobile run lean
    await page.goto(path);
    await axeScan(page, label);
  });
}

// ── acquisition (book sources) — the two routes this feature adds ───────────
/*
 * Both routes are gated and ship switched off, so neither is reachable from
 * the seeded login: `/app/find-books` renders <NotFound/> unless
 * `me.acquisition_access` is true, and an empty Book sources page would scan
 * almost no controls. Grant access in the RESPONSE and serve a POPULATED
 * catalog, so axe grades the surfaces people actually meet — offer buttons,
 * state pills, switches, the approval queue, the add-catalog form — rather
 * than an empty state that hides all of them. Nothing on the server is
 * touched, so these are safe alongside the parallel lanes.
 *
 * Deliberately NOT phone-skipped like the route loop above: this UI is new,
 * its phone layout was changed in this branch, and mobile is where its
 * regressions would land.
 */
const ACQ_V1 = '/api/v1';

async function serveAcquisition(page: Page, replies: Record<string, unknown>): Promise<void> {
  // Registered first, reached last: the catch-all below must `fallback()` for
  // this override to be live at all.
  await page.route(`**${ACQ_V1}/auth/me`, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      contentType: 'application/json',
      body: JSON.stringify({ ...body, acquisition_access: true }),
    });
  });
  await page.route(`**${ACQ_V1}/**`, async (route) => {
    const { pathname } = new URL(route.request().url());
    const body = replies[pathname];
    if (body === undefined) return route.fallback();
    await route.fulfill({
      status: 200, contentType: 'application/json', body: JSON.stringify(body),
    });
  });
}

const ACQ_RUNTIME = { available: true, reasons: [] as string[] };

test('find books: no critical/serious a11y violations', async ({ page }) => {
  await serveAcquisition(page, {
    [`${ACQ_V1}/acquisition`]: {
      connections: [
        { id: 'c1', label: 'Project Gutenberg', adapter: 'opds', enabled: true, revision: 1 },
        { id: 'c2', label: 'Standard Ebooks', adapter: 'opds', enabled: true, revision: 1 },
      ],
      can_acquire: true,
      runtime: ACQ_RUNTIME,
    },
    [`${ACQ_V1}/acquisition/catalog`]: {
      title: 'Project Gutenberg',
      protocol: 'opds',
      publications: [{
        title: 'Frankenstein; Or, The Modern Prometheus',
        identity: 'pub-1',
        authors: ['Mary Wollstonecraft Shelley'],
        languages: ['en'],
        description: 'A student of natural philosophy assembles a living creature.',
        offers: [
          { format: 'EPUB', label: 'EPUB', identity: 'o-epub', relation: 'acquisition', offer_id: 'offer-epub' },
          { format: 'PDF', label: 'PDF', identity: 'o-pdf', relation: 'acquisition', offer_id: 'offer-pdf' },
        ],
        navigation: [],
      }],
      navigation: [
        { title: 'Popular', relations: [], selection: 'sel-popular' },
        { title: 'Latest', relations: [], selection: 'sel-latest' },
      ],
      pagination: [{ title: 'Next', relations: ['next'], selection: 'sel-next' }],
      searches: [{ title: 'Search this catalog', selection: 'sel-search' }],
      groups: [],
      facets: [{ title: 'Language', navigation: [{ title: 'English', relations: [], selection: 'sel-en' }] }],
    },
    // Terminal states only: a job still in flight keeps the page polling, and
    // `networkidle` would never settle for axe. These also render the richest
    // row content — a state pill, a receipt link and a retry.
    [`${ACQ_V1}/acquisition/wishes`]: {
      wishes: [
        { id: 'w1', title: 'Persuasion', author: 'Jane Austen', state: 'open', found: 2, searched_at: 1, created_at: 1, job_id: null, book_id: null },
        { id: 'w2', title: 'Sanditon', author: '', state: 'open', found: 0, searched_at: 1, created_at: 1, job_id: null, book_id: null },
      ],
    },
    [`${ACQ_V1}/acquisition/jobs`]: {
      jobs: [
        {
          id: 'j1', connection_id: 'c1', state: 'imported', add_to_my_library: true,
          cancel_requested: false, error_code: null, claim_count: 1, title: 'Romeo and Juliet',
          result: { book_ids: [224], disposition: 'imported' },
        },
        {
          id: 'j2', connection_id: 'c1', state: 'failed', add_to_my_library: false,
          cancel_requested: false, error_code: 'source_busy', claim_count: 2, title: 'Dracula',
        },
      ],
    },
  });

  await page.goto('/app/find-books');
  await expect(page.getByRole('heading', { name: 'Find books', level: 1 })).toBeVisible();
  await expect(page.locator('main')).toHaveCount(1);
  await axeScan(page, 'find-books');
});

test('admin book sources: no critical/serious a11y violations', async ({ page }) => {
  await serveAcquisition(page, {
    [`${ACQ_V1}/admin/acquisition`]: {
      enabled: true, migration_status: 'ready', runtime: ACQ_RUNTIME,
    },
    [`${ACQ_V1}/admin/acquisition/connections`]: {
      connections: [
        { id: 'c1', label: 'Project Gutenberg', adapter: 'opds', enabled: true, revision: 1 },
        { id: 'c2', label: 'Standard Ebooks', adapter: 'opds', enabled: false, revision: 1 },
      ],
    },
    [`${ACQ_V1}/admin/acquisition/users`]: {
      users: [
        { id: 1, name: 'admin', access: false, auto_approve: false },
        { id: 496, name: 'vlreader', access: true, auto_approve: false },
      ],
    },
    [`${ACQ_V1}/admin/acquisition/wishes`]: {
      wishes: [{ id: 'w1', title: 'Persuasion', author: 'Jane Austen', state: 'open', found: 2, searched_at: 1, created_at: 1,
        job_id: null, book_id: null, user_id: 496, requested_by: 'vlreader' }],
    },
    [`${ACQ_V1}/admin/acquisition/jobs`]: {
      jobs: [{
        id: 'j3', connection_id: 'c1', state: 'awaiting_approval', owner_id: 496,
        add_to_my_library: true, cancel_requested: false, error_code: null,
        claim_count: 0, title: 'The Yellow Wallpaper',
      }],
    },
  });

  await page.goto('/app/admin/acquisition');
  await expect(page.getByRole('heading', { name: 'Book sources', level: 1 })).toBeVisible();
  // The queue is the section a failed read used to delete outright; scanning
  // it populated is the only way axe sees the Approve control at all.
  await expect(page.getByRole('heading', { name: 'Waiting for approval' })).toBeVisible();
  await expect(page.locator('main')).toHaveCount(1);
  await axeScan(page, 'admin-book-sources');
});

// Exercise the real reader independently in each palette before taking its
// static accessibility snapshot. The reader has its own persisted theme.
for (const theme of ['dark', 'light'] as const) {
test(`reader/${theme}: TOC traps focus + Escape, named progressbar, no critical/serious`, async ({ page }) => {
  if (isPhoneProject()) test.skip();
  await page.addInitScript((value) => localStorage.setItem('cwng.reader.theme', value), theme);
  // The seeded rig requires a readable EPUB. Await its detail query instead
  // of checking isVisible immediately after navigation and silently skipping
  // a still-loading reader link.
  const response = await page.request.get('/api/v1/books?per_page=200&sort=new');
  expect(response.ok()).toBeTruthy();
  const book = (await response.json()).items.find((item: { formats: string[] }) =>
    item.formats.some(format => format.toLowerCase() === 'epub'));
  expect(book, 'the seeded a11y rig must contain an EPUB').toBeTruthy();
  await page.goto(`/app/book/${book.id}`);
  const readLink = page.getByRole('link', { name: /^(Read now|Continue reading)/ });
  await expect(readLink).toBeVisible();
  await readLink.click();
  await page.getByRole('button', { name: /table of contents/i }).waitFor({ state: 'visible', timeout: 30_000 });

  await expect(page.getByRole('progressbar', { name: /reading progress/i })).toBeVisible();

  await page.getByRole('button', { name: /table of contents/i }).click();
  const toc = page.locator('nav[aria-label="Table of contents"]');
  await expect(toc).toBeVisible();
  const focusInToc = await page.evaluate(() =>
    !!document.activeElement?.closest('nav[aria-label="Table of contents"]'));
  expect(focusInToc, 'focus moved into the TOC drawer').toBeTruthy();
  await page.keyboard.press('Escape');
  await expect(toc).toBeHidden();

  const frames = page.locator('iframe:visible');
  await expect(frames.first(), 'the seeded EPUB must actually render').toBeVisible();
  for (const frame of await frames.all()) await snapshotReaderFrameForAxe(frame);
  await axeScan(page, 'reader', [theme]);
});
}

test.describe('login (unauthenticated)', () => {
  test.use({ storageState: { cookies: [], origins: [] } });
  test('login: no critical/serious a11y violations', async ({ page }) => {
    // /app/login, not /app: the shell only renders a login form when the
    // instance requires auth to browse. With anonymous browsing enabled it
    // serves the guest library instead, so the username field never appears
    // and this scan dies on a 45s timeout without auditing anything — the
    // same trap that took out global.setup.ts until it was fixed.
    await page.goto('/app/login');
    await page.locator('input[autocomplete="username"]').waitFor({ state: 'visible' });
    await axeScan(page, 'login');
  });
});

// ── keyboard / focus invariants axe can't observe ────────────────────────────
test('exactly one <main> landmark', async ({ page }) => {
  await page.goto('/app');
  await expect(page.locator('main#main')).toHaveCount(1);
});

test('skip link is the first tab stop and moves focus to <main>', async ({ page }) => {
  if (isPhoneProject()) test.skip();
  await page.goto('/app');
  await page.locator('a[href*="/book/"]').first().waitFor({ state: 'visible' });
  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await page.keyboard.press('Tab');
  const skip = page.locator('a[href="#main"]');
  await expect(skip).toBeFocused();
  await page.keyboard.press('Enter');
  // Activating the skip link puts focus at (or inside) the main landmark.
  const onMain = await page.evaluate(() => {
    const a = document.activeElement;
    return a?.id === 'main' || !!a?.closest('main#main');
  });
  expect(onMain).toBeTruthy();
});

test('book-card destinations are sibling tab stops; selection remains one toggle', async ({ page }) => {
  await page.goto('/app');
  await page.locator('a[href*="/book/"]').first().waitFor({ state: 'visible' });
  // The old BookCard put tabIndex=0 on an inner <article>, a second tab stop.
  await expect(page.locator('article[tabindex]')).toHaveCount(0);

  const bookLink = page.locator('a[aria-label^="Open details for"]').first();
  await expect(bookLink.locator('a, button, [tabindex]:not([tabindex="-1"])')).toHaveCount(0);
  const card = bookLink.locator('xpath=..');
  const seriesLink = card.locator('a[data-testid="book-card-series"]');
  const authorLinks = card.locator('a[href*="/authors/"]');
  await bookLink.focus();
  for (const link of await authorLinks.all()) {
    await page.keyboard.press('Tab');
    await expect(link).toBeFocused();
  }
  if (await seriesLink.count()) {
    await page.keyboard.press('Tab');
    await expect(seriesLink).toBeFocused();
  }
});

test('clickable announcement is a link with a sibling dismiss button', async ({ page }) => {
  await supportAskIsDue(page);
  await page.goto('/app');
  // The My Library intro occupies the same status slot ahead of the Ko-fi
  // banner in the queue; on a shared/long-lived server it may or may not still
  // be standing. Dismiss it (idempotent) so the banner under test always shows.
  const csrf = await page.request.get('/api/v1/auth/csrf');
  if (csrf.ok()) {
    const { csrf_token } = (await csrf.json()) as { csrf_token: string };
    await page.request.post('/api/v1/account/my-library-intro/dismiss', {
      headers: { 'X-CSRFToken': csrf_token },
    }).catch(() => undefined);
  }
  await page.evaluate(() => {
    localStorage.setItem('cwng_banner_dismissed:help-announcement-v1', '1');
    localStorage.removeItem('cwng_banner_dismissed:kofi-support-v1');
    localStorage.removeItem('cwng_kofi_banner_dismissed_v1');
  });
  await page.reload();

  const banner = page.locator('[data-announcement-id="kofi-support-v1"]');
  const link = banner.getByRole('link', { name: /You've used Calibre-Web NextGen.*How to help/ });
  const dismissButton = banner.getByRole('button', { name: 'Dismiss support message' });
  await expect(link).toBeVisible();
  await expect(link.locator(
    'a, button, input, select, textarea, [role="button"], [role="link"], [tabindex]:not([tabindex="-1"])',
  )).toHaveCount(0);
  await link.focus();
  await page.keyboard.press('Tab');
  await expect(dismissButton).toBeFocused();
  await axeScan(page, 'announcement-kofi');
});
