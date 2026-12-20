import { expect, test, type Page } from '@playwright/test';

// #1721: grid or list on every book page. #1716: rows say what is read.

const books = (count: number) => Array.from({ length: count }, (_, i) => ({
  id: 9000 + i, title: `Row book ${i + 1}`, authors: ['Ann Author'], cover_url: null, formats: ['EPUB'],
  series: i === 0 ? 'The Long Series' : null, series_id: i === 0 ? 77 : null, series_index: i === 0 ? 2.5 : null,
  read: i === 1, in_progress: i === 2, hidden: false, favorited: false, shelves: [], tags: [],
}));

async function serve(page: Page, count = 6) {
  await page.route(/\/api\/v1\/books\?/, async (route) => {
    const url = new URL(route.request().url());
    const size = Number(url.searchParams.get('per_page') ?? 24);
    const at = (Number(url.searchParams.get('page') ?? 1) - 1) * size;
    const all = books(count);
    await route.fulfill({ json: {
      items: all.slice(at, at + size), page: at / size + 1, per_page: size, total: count,
    } });
  });
}
const row = (page: Page, title: string) => page.getByRole('listitem').filter({ hasText: title });
const toggle = (page: Page, name: 'Grid view' | 'List view') =>
  page.getByRole('group', { name: 'Show books as' }).getByRole('button', { name });

test('an author page in list view shows series, read labels and the book menu', async ({ page }) => {
  await serve(page);
  await page.goto('/app/authors/1');
  await toggle(page, 'List view').click();
  const first = row(page, 'Row book 1');
  await expect(first.getByRole('link', { name: 'The Long Series #2.5' })).toHaveAttribute('href', /\/series\/77$/);
  await expect(row(page, 'Row book 2').getByRole('img', { name: 'Read', exact: true })).toBeVisible();
  await expect(row(page, 'Row book 3').getByRole('img', { name: 'Reading' })).toBeVisible();
  await expect(row(page, 'Row book 4').getByTestId('book-row-series')).toHaveCount(0);
  await first.getByRole('button', { name: 'Actions for Row book 1' }).click();
  await expect(page.getByRole('dialog', { name: 'Actions for Row book 1' })).toBeVisible();
  await page.keyboard.press('Escape');
  // Anywhere on the row opens the book.
  await row(page, 'Row book 4').scrollIntoViewIfNeeded();
  const box = (await row(page, 'Row book 4').boundingBox())!;
  await page.mouse.click(box.x + 25, box.y + box.height / 2);
  await expect(page).toHaveURL(/\/book\/9003$/);
});

test('each kind of page keeps its own choice and the rest follow the default', async ({ page }) => {
  await serve(page);
  const pressed = (name: 'Grid view' | 'List view') => expect(toggle(page, name)).toHaveAttribute('aria-pressed', 'true');
  await page.goto('/app/authors/1');
  await toggle(page, 'Grid view').click();
  await page.goto('/app');
  await page.getByTestId('catalog-view-settings').click();
  await page.getByTestId('catalog-view-settings-menu').getByRole('radio', { name: 'List view' }).check();
  await pressed('List view');
  await page.goto('/app/publishers/1');
  await pressed('List view');
  await page.goto('/app/authors/1');
  await pressed('Grid view');
});

test('books are selected in the list itself', async ({ page }) => {
  await serve(page);
  await page.goto('/app/authors/1');
  await toggle(page, 'List view').click();
  await page.getByRole('button', { name: 'Select', exact: true }).click();
  await page.getByRole('button', { name: 'Select Row book 2' }).click();
  await page.getByRole('button', { name: 'Select Row book 4' }).click({ modifiers: ['Shift'] });
  await expect(page.getByRole('listitem').getByRole('button', { pressed: true })).toHaveCount(3);
});

test('a long list draws only the rows near the screen and still reaches the end', async ({ page }) => {
  await serve(page, 400);
  await page.goto('/app/authors/1');
  await toggle(page, 'List view').click();
  await expect(async () => {
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await expect(row(page, 'Row book 400')).toBeVisible({ timeout: 300 });
  }).toPass({ timeout: 30_000 });
  expect(await page.getByRole('listitem').count()).toBeLessThan(150);
});

for (const fails of [false, true]) {
  test(`Discover drops hidden bulk targets on ${fails ? 'failed' : 'successful'} sample replacement`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    let sample = 0;
    let replacing = false;
    await page.route(/\/api\/v1\/books\?/, async route => {
      const url = new URL(route.request().url());
      if (url.searchParams.get('filter') !== 'discover') return route.continue();
      if (replacing && fails) {
        return route.fulfill({ status: 400, json: { error: { code: 'bad_request', message: 'Sample unavailable' } } });
      }
      const book = { ...books(1)[0], id: ++sample, title: 'Pick ' + sample };
      await route.fulfill({ json: { items: [book], total: 1, page: 1, per_page: 1 } });
    });
    await page.goto('/app/discover');
    await toggle(page, 'Grid view').click();
    await page.getByRole('button', { name: 'Select', exact: true }).click();
    const choice = page.getByRole('button', { name: /^Select Pick / });
    await choice.click();
    await expect(page.getByText('1 selected', { exact: true })).toBeVisible();
    const original = sample;
    replacing = true;
    await toggle(page, 'List view').click();
    if (fails) {
      await expect(page.getByText('Sample unavailable', { exact: true })).toBeVisible();
    } else {
      await expect.poll(() => sample).toBeGreaterThan(original);
      await expect(row(page, 'Pick ' + sample)).toBeVisible();
    }
    await expect(page.getByText('1 selected', { exact: true })).toHaveCount(0);
  });
}
