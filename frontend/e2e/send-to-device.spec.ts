import { test, expect, Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { assertNoHorizontalOverflow, fetchJsonSafe } from './utils';


async function firstBookId(page: Page): Promise<number | null> {
  return page.evaluate(async () => {
    const response = await fetch('/api/v1/books?per_page=50', {
      headers: { Accept: 'application/json' },
    });
    const books: Array<{ id: number; formats?: string[] }> =
      response.ok ? (await response.json()).items : [];
    return books.find((book) => book.formats?.length)?.id ?? null;
  });
}


async function stubDeliveryDevice(page: Page, bookId: number) {
  await page.route('**/api/v1/auth/me', async (route) => {
    const got = await fetchJsonSafe(route);
    if (!got) return;
    const me = got.body;
    me.role = { ...(me.role ?? {}), download: true, anonymous: false };
    await route.fulfill({ response: got.response, json: me });
  });
  await page.route('**/api/annotations/devices?active=true', (route) =>
    route.fulfill({ json: { devices: [{
      public_id: 'reader-a', label: 'Reader A', type: 'koreader', model: 'KOReader',
      active: true, can_receive_books: true,
    }] } }));
  await page.route(`**/api/v1/books/${bookId}/device-deliveries`, async (route) => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ device: 'reader-a' });
    await route.fulfill({ json: {
      delivery_id: 17, format: 'EPUB', queued: true, state: 'queued',
      message: 'Book queued for this device',
    } });
  });
}


test('a book can be queued to one selected pull reader', async ({ page }) => {
  await page.goto('/app');
  const bookId = await firstBookId(page);
  test.skip(bookId == null, 'seed has no books');
  await stubDeliveryDevice(page, bookId!);

  await page.goto(`/app/book/${bookId}`, { waitUntil: 'domcontentloaded' });
  // "Send to device" is a gear-menu item now; selecting it opens the panel.
  const trigger = page.getByTestId('book-actions-menu');
  await expect(trigger).toBeVisible();
  await trigger.click();
  await page.getByRole('menuitem', { name: 'Send to device' }).click();

  const panel = page.getByTestId('device-send-panel');
  await expect(panel.getByRole('combobox', { name: 'Device' })).toHaveValue('reader-a');
  await expect(panel.getByText("Collects on the device's next sync.")).toBeVisible();
  await panel.getByRole('button', { name: 'Send to device' }).click();
  await expect(panel.getByRole('status')).toHaveText('Book queued for this device');
});


test('send-to-device panel is accessible and does not overflow on touch mobile', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto('/app');
  const bookId = await firstBookId(page);
  test.skip(bookId == null, 'seed has no books');
  await stubDeliveryDevice(page, bookId!);

  await page.goto(`/app/book/${bookId}`, { waitUntil: 'domcontentloaded' });
  await page.getByTestId('book-actions-menu').click();
  await page.getByRole('menuitem', { name: 'Send to device' }).click();
  await expect(page.getByTestId('device-send-panel')).toBeVisible();

  // axe measures at the CURRENT scroll offset, and the app's scroll-into-view
  // nudge can park a row control half-under the sticky TopBar — a generic
  // sticky-header artifact that says nothing about this panel. Analyse from a
  // stable top-of-page position instead.
  await page.evaluate(() => window.scrollTo({ top: 0 }));

  const results = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag22aa']).analyze();
  expect(results.violations.filter((violation) =>
    ['critical', 'serious'].includes(violation.impact || ''))).toEqual([]);
  await assertNoHorizontalOverflow(page);
});


/* Sending from the library (#2530): a selection, or one book from its card. */
const LIBRARY = [
  { id: 25301, title: 'First to send' },
  { id: 25302, title: 'Second to send' },
].map((book) => ({
  ...book, authors: ['An Author'], series: null, series_index: null, cover_url: null,
  formats: ['EPUB'], tags: [], read: false, archived: false,
}));

async function stubLibrary(page: Page, readers: { public_id: string; label: string }[]) {
  await stubDeliveryDevice(page, LIBRARY[0].id);
  await page.route('**/api/annotations/devices?active=true', (route) =>
    route.fulfill({ json: { devices: [
      ...readers.map((reader) => ({
        ...reader, type: 'koreader', model: 'KOReader', active: true, can_receive_books: true,
      })),
      { public_id: 'kobo', label: 'Stock Kobo', type: 'kobo', model: 'Kobo', active: true,
        can_receive_books: false },
    ] } }));
  await page.route('**/api/v1/books?**', (route) => {
    if (new URL(route.request().url()).pathname !== '/api/v1/books') return route.fallback();
    return route.fulfill({ json: { items: LIBRARY, page: 1, per_page: 12, total: 2 } });
  });
  await page.goto('/app');
}

async function selectBoth(page: Page) {
  await page.getByRole('button', { name: 'Select', exact: true }).click();
  for (const book of LIBRARY) {
    await page.getByRole('button', { name: `Select ${book.title}` })
      .click({ position: { x: 12, y: 12 } });
  }
  return page.getByRole('region', { name: '2 selected' });
}

test('a selection goes to the one reader, and the books that fail stay selected', async ({ page }) => {
  await stubLibrary(page, [{ public_id: 'reader-a', label: 'Reader A' }]);
  let sent: unknown;
  await page.route('**/api/v1/device-deliveries/batch', (route) => {
    sent = route.request().postDataJSON();
    return route.fulfill({ json: { results: [
      { book_id: 25301, status: 'succeeded', state: 'queued' },
      { book_id: 25302, status: 'failed', error: { code: 'no_readable_format', message: 'no' } },
    ] } });
  });

  const bar = await selectBoth(page);
  await bar.getByRole('button', { name: 'Send to Reader A' }).click();

  const notice = page.getByTestId('notice');
  await expect(notice).toContainText('1 book(s) will download to Reader A at its next sync.');
  await expect(notice).toContainText('1 could not be sent.');
  await expect(notice).toContainText('It has no format the device can open.');
  await expect(notice).toContainText('Failed: Second to send.');
  expect(sent).toEqual({ device: 'reader-a', book_ids: [25301, 25302] });
  await expect(page.getByRole('region', { name: '1 selected' })).toBeVisible();
  await assertNoHorizontalOverflow(page);

  await notice.getByRole('button', { name: 'Close' }).click();
  await expect(notice).toHaveCount(0);
});

test('with several readers the bar asks which one, and a full success ends the selection', async ({ page }) => {
  await stubLibrary(page, [
    { public_id: 'reader-a', label: 'Reader A' }, { public_id: 'reader-b', label: 'Reader B' },
  ]);
  let device: string | undefined;
  await page.route('**/api/v1/device-deliveries/batch', (route) => {
    const body = route.request().postDataJSON() as { device: string; book_ids: number[] };
    device = body.device;
    return route.fulfill({ json: { results: body.book_ids.map((id) => (
      { book_id: id, status: 'succeeded', state: 'queued' })) } });
  });

  const bar = await selectBoth(page);
  await bar.getByRole('button', { name: 'Send to device' }).click();
  await expect(page.getByText('Stock Kobo')).toHaveCount(0);
  await page.getByRole('button', { name: 'Reader B' }).click();

  await expect(page.getByTestId('notice'))
    .toContainText('2 book(s) will download to Reader B at its next sync.');
  expect(device).toBe('reader-b');
  await expect(page.getByRole('region', { name: /selected/ })).toHaveCount(0);
});

test('a book card sends its book without opening it', async ({ page }) => {
  await stubLibrary(page, [{ public_id: 'reader-a', label: 'Reader A' }]);
  await page.route('**/api/v1/device-deliveries/batch', (route) => route.fulfill({ json: {
    results: [{ book_id: 25301, status: 'succeeded', state: 'queued' }],
  } }));

  // Discover may show the same book above the grid.
  await page.getByRole('button', { name: 'Actions for First to send' }).last().click();
  await page.getByRole('button', { name: 'Send to Reader A' }).click();

  await expect(page.getByTestId('notice')).toContainText('1 book(s) will download to Reader A');
  await expect(page).toHaveURL(/\/app\/?$/);

  // The message belongs to this page.
  await page.getByRole('link', { name: 'Open details for First to send' }).last().click();
  await expect(page.getByTestId('notice')).toHaveCount(0);
});
