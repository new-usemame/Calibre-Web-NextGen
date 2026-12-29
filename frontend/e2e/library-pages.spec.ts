import { test, expect, type Page } from '@playwright/test';
import type { Book } from '../src/lib/api';
import { assertNoHorizontalOverflow, assertNoPageErrors, collectPageErrors } from './utils';

/*
 * #1625 — a reader with 6,000 books wants pages, not endless scrolling, and
 * wants "Books per page" to decide how long they are. The list is supplied at
 * the network boundary (95 books, 10 to a page) because CI seeds only a few.
 */

const TOTAL = 95;
const PER_PAGE = 10;

const book = (id: number): Book => ({
  id, title: `Paged book ${id}`, authors: [`Author ${id}`], series: null, series_index: null,
  cover_url: null, formats: ['EPUB'], tags: [], read: false, archived: false,
});

async function serveBooks(page: Page) {
  const asked: { page: number; size: number; sort: string | null }[] = [];
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    const me = await response.json();
    me.preferences = { ...(me.preferences ?? {}), discover_hidden: true };
    me.display = { ...(me.display ?? {}), books_per_page: PER_PAGE };
    await route.fulfill({ response, json: me });
  });
  await page.route('**/api/v1/books?**', async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('filter') === 'discover') return route.continue();
    const number = Number(url.searchParams.get('page'));
    const size = Number(url.searchParams.get('per_page'));
    asked.push({ page: number, size, sort: url.searchParams.get('sort') });
    const first = (number - 1) * size + 1;
    const items = Array.from({ length: Math.max(0, Math.min(size, TOTAL - first + 1)) }, (_, i) => book(first + i));
    await route.fulfill({ json: { items, page: number, per_page: size, total: TOTAL } });
  });
  return asked;
}

const titles = (page: Page) => page.getByTestId('catalog-grid').locator('[data-book-id]')
  .evaluateAll((cards) => cards.map((card) => Number(card.getAttribute('data-book-id'))).sort((a, b) => a - b));
const range = (first: number, last: number) => Array.from({ length: last - first + 1 }, (_, i) => first + i);

test('#1625 the library in pages: step, jump, Back, reload and a new sort', async ({ page }) => {
  const errors = collectPageErrors(page);
  const asked = await serveBooks(page);
  await page.goto('/app/');
  await page.getByTestId('catalog-view-settings').click();
  await page.getByRole('radio', { name: 'Pages of 10 books' }).check();
  await page.keyboard.press('Escape');

  const pager = page.getByTestId('book-pager');
  const box = pager.getByRole('textbox', { name: 'Go to page' });
  await expect(pager).toContainText('/ 10');
  await expect(box).toHaveValue('1');
  await expect.poll(() => titles(page)).toEqual(range(1, 10));
  await assertNoHorizontalOverflow(page);

  await pager.getByRole('button', { name: 'Next page' }).click();
  await expect.poll(() => titles(page)).toEqual(range(11, 20));
  await expect(page).toHaveURL(/[?&]page=2$/);

  await box.fill('10');
  await box.press('Enter');
  await expect.poll(() => titles(page)).toEqual(range(91, 95));
  await expect(pager.getByRole('button', { name: 'Next page' })).toHaveAttribute('aria-disabled', 'true');

  // A number past the end goes to the last page; there is nothing beyond it.
  await box.fill('400');
  await box.press('Enter');
  await expect(box).toHaveValue('10');

  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(range(11, 20));
  await expect(box).toHaveValue('2');

  asked.length = 0;
  await page.reload();
  await expect.poll(() => titles(page)).toEqual(range(11, 20));
  expect(asked, 'a reload asks for this page once, at the chosen size')
    .toEqual([{ page: 2, size: PER_PAGE, sort: 'recent' }]);

  // Opening a book and coming back lands on the same page.
  await page.locator('main a[href$="/book/15"]').first().click();
  await expect(page).toHaveURL(/\/book\/15$/);
  await page.goBack();
  await expect.poll(() => titles(page)).toEqual(range(11, 20));
  await expect(box).toHaveValue('2');

  // Page 2 of another order is a different set of books, so start over.
  await page.getByRole('combobox', { name: /sort/i }).selectOption('abc');
  await expect.poll(() => titles(page)).toEqual(range(1, 10));
  await expect(page).not.toHaveURL(/page=/);

  await page.goto('/app/?page=99');
  await expect.poll(() => titles(page), 'an old bookmark past the end').toEqual(range(91, 95));
  // Book 15 exists only in the list above, so its own page answers 404.
  assertNoPageErrors(errors.filter((error) => !error.includes('404')));
});
