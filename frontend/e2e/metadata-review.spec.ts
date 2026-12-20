import { test, expect, type Page } from '@playwright/test';

/* #2382 — fetch metadata for a selection, one book at a time. The books are the
 * seed library's own; searches and saves are stubbed so nothing is changed. */

const COVER = 'https://covers.invalid/picked.jpg';

async function stub(page: Page) {
  const searches: string[] = [];
  const saves: { id: string; title: unknown }[] = [];
  const covers: string[] = [];
  await page.route(COVER, (route) => route.fulfill({
    contentType: 'image/svg+xml', body: '<svg xmlns="http://www.w3.org/2000/svg" width="2" height="3"/>',
  }));
  await page.route('**/metadata/search', async (route) => {
    const query = new URLSearchParams(route.request().postData() ?? '').get('query') ?? '';
    searches.push(query);
    await route.fulfill({ json: {
      results: [{ title: `Found: ${query}`, authors: ['Somebody'], cover: COVER, source: { id: 'google' } }],
      providers: [{ id: 'google', name: 'Google Books', status: 'ok', count: 1, message: '' }],
    } });
  });
  await page.route('**/api/v1/books/*/metadata', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    const id = /books\/(\d+)\//.exec(route.request().url())![1];
    const sent = route.request().postDataJSON() as Record<string, unknown>;
    saves.push({ id, title: sent.title });
    const before = await (await page.request.get(route.request().url())).json() as Record<string, unknown>;
    await route.fulfill({ json: { ...before, title: sent.title } });
  });
  await page.route('**/api/v1/books/*/cover*', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    covers.push(route.request().postData() ?? '');
    await route.fulfill({ json: { ok: true } });
  });
  return { searches, saves, covers };
}

async function reviewTwoBooks(page: Page) {
  await page.goto('/app/');
  await page.getByTestId('catalog-page').getByRole('button', { name: 'Select', exact: true }).click();
  // A chosen card is renamed "Deselect …", so the first one left is the next.
  // Near the top: the bar that appears can cover a card's centre on a phone.
  // Only the grid's own cards: Discover above it shows books in any order.
  const unselected = page.getByTestId('catalog-grid').getByRole('button', { name: /^Select (?!all|multiple)./ });
  await unselected.first().click({ position: { x: 12, y: 12 } });
  await unselected.first().click({ position: { x: 12, y: 12 } });
  await page.getByRole('region', { name: '2 selected' }).getByRole('button', { name: 'Fetch metadata' }).click();
  const bar = page.getByRole('region', { name: 'Fetch metadata' });
  await expect(bar).toContainText('Book 1 of 2');
  return bar;
}

test('each selected book opens with its search run, and Save and Skip lead to the next', async ({ page }) => {
  const { searches, saves, covers } = await stub(page);
  const bar = await reviewTwoBooks(page);
  const first = await bar.locator('strong').innerText();

  // This book's search has run, and the next book's behind it.
  await expect(page.getByText(`Found: ${first}`)).toBeVisible();
  await expect.poll(() => searches.length).toBe(2);

  await page.getByRole('button', { name: 'Choose fields' }).click();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  // The cover waits for the save: Skip must be able to leave the book untouched.
  await expect(page.getByText('This cover is set when you save.')).toBeVisible();
  expect(covers).toEqual([]);
  await expect(bar).toContainText('The fields below are filled in.');

  await bar.getByRole('button', { name: 'Save and continue' }).click();
  await expect(bar).toContainText('Book 2 of 2');
  expect(saves.map((save) => save.title)).toEqual([`Found: ${first}`]);
  expect(covers).toHaveLength(1);
  const second = await bar.locator('strong').innerText();
  await expect(page.getByText(`Found: ${second}`)).toBeVisible();
  expect(searches).toEqual([first, second]);

  await bar.getByRole('button', { name: 'Skip' }).click();
  await expect(page.getByText('1 saved, 1 left as they were.')).toBeVisible();
  expect(saves).toHaveLength(1);
  await page.getByRole('button', { name: 'Back to your books' }).click();
  await expect(page.getByTestId('catalog-page')).toBeVisible();
});

test('Back returns to the book before, a reload keeps the place, and Stop leaves', async ({ page }) => {
  const { saves } = await stub(page);
  const bar = await reviewTwoBooks(page);
  await bar.getByRole('button', { name: 'Skip' }).click();
  await expect(bar).toContainText('Book 2 of 2');
  await page.reload();
  await expect(bar).toContainText('Book 2 of 2');
  await bar.getByRole('link', { name: 'Back' }).click();
  await expect(bar).toContainText('Book 1 of 2');
  await bar.getByRole('button', { name: 'Stop' }).click();
  await expect(page.getByTestId('catalog-page')).toBeVisible();
  expect(saves).toEqual([]);
});

/* #3132: a result's tags used to wipe the book's own. */
test('fetched tags join the tags already there, and can replace them instead', async ({ page }) => {
  await page.route('**/metadata/search', (route) => route.fulfill({ json: {
    results: [{ title: 'Found', authors: ['Somebody'], tags: ['music', 'Harmonicas'], source: { id: 'kobo' } }],
    providers: [{ id: 'kobo', name: 'Kobo', status: 'ok', count: 1, message: '' }],
  } }));
  const { items } = await (await page.request.get('/api/v1/books?per_page=1')).json() as { items: { id: number }[] };
  await page.goto(`/app/book/${items[0].id}/edit`);
  const tags = page.getByRole('combobox', { name: 'Tags (comma separated)' });
  await tags.fill('To read, Music');
  await page.getByRole('button', { name: 'Fetch metadata from web' }).click();
  await page.getByRole('textbox', { name: 'Search for metadata' }).press('Enter');

  await page.getByRole('button', { name: 'Choose fields' }).click();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(tags).toHaveValue('To read, Music, Harmonicas');

  await page.getByRole('button', { name: 'Choose fields' }).click();
  await page.getByRole('radio', { name: 'Replace existing' }).check();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(tags).toHaveValue('music, Harmonicas');
});

/* #1403: a source's tags were all or nothing. */
test('fetched tags are chosen by group or one at a time', async ({ page }) => {
  await page.route('**/metadata/search', (route) => route.fulfill({ json: {
    results: [{ title: 'Found', authors: ['Somebody'], tags: ['music', 'Harmonicas', 'Bestsellers', 'Blues'],
      library_tags: ['Music', 'Blues'], source: { id: 'kobo' } }],
    providers: [{ id: 'kobo', name: 'Kobo', status: 'ok', count: 1, message: '' }],
  } }));
  const { items } = await (await page.request.get('/api/v1/books?per_page=1')).json() as { items: { id: number }[] };
  await page.goto(`/app/book/${items[0].id}/edit`);
  const field = page.getByRole('combobox', { name: 'Tags (comma separated)' });
  await field.fill('');
  await page.getByRole('button', { name: 'Fetch metadata from web' }).click();
  await page.getByRole('textbox', { name: 'Search for metadata' }).press('Enter');
  await page.getByRole('button', { name: 'Choose fields' }).click();

  const fresh = page.getByRole('group', { name: 'New tags' });
  await fresh.getByRole('checkbox', { name: 'Bestsellers' }).uncheck();
  await expect(fresh.getByRole('checkbox', { name: 'New tags' })).toBeChecked({ indeterminate: true });
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(field).toHaveValue('Music, Blues, Harmonicas');

  await field.fill('');
  await page.getByRole('button', { name: 'Choose fields' }).click();
  await fresh.getByRole('checkbox', { name: 'New tags' }).check();
  await fresh.getByRole('checkbox', { name: 'New tags' }).uncheck();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(field).toHaveValue('Music, Blues');
});

/* #2605: a source's page count goes into the column the admin chose for it. */
test('a fetched page count fills the chosen column', async ({ page }) => {
  await page.route('**/metadata/search', (route) => route.fulfill({ json: {
    results: [{ title: 'Found', authors: ['Somebody'], page_count: 412, source: { id: 'hardcover' } }],
    providers: [{ id: 'hardcover', name: 'Hardcover', status: 'ok', count: 1, message: '' }],
  } }));
  await page.route('**/api/v1/books/*/metadata', async (route) => {
    const book = await (await route.fetch()).json() as Record<string, unknown>;
    await route.fulfill({ json: { ...book, page_count_column: 'custom_column_99', custom_columns: [{
      id: 99, key: 'custom_column_99', label: 'pages', name: 'Length', datatype: 'int', is_multiple: false, value: '7',
    }] } });
  });
  const { items } = await (await page.request.get('/api/v1/books?per_page=1')).json() as { items: { id: number }[] };
  await page.goto(`/app/book/${items[0].id}/edit`);
  const length = page.getByLabel('Length');
  await expect(length).toHaveValue('7');
  await page.getByRole('button', { name: 'Fetch metadata from web' }).click();
  await page.getByRole('textbox', { name: 'Search for metadata' }).press('Enter');
  await page.getByRole('button', { name: 'Choose fields' }).click();
  await page.getByRole('checkbox', { name: /Page count/ }).uncheck();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(length).toHaveValue('7');

  await page.getByRole('button', { name: 'Choose fields' }).click();
  await page.getByRole('checkbox', { name: /Page count/ }).check();
  await page.getByRole('button', { name: 'Apply selected' }).click();
  await expect(length).toHaveValue('412');
});
