import { test, expect, type Page } from '@playwright/test';

// #1486: Select, sort and the rest of the library toolbar scrolled away with
// the top of the page, so using them meant losing your place.

async function scrollIntoTheList(page: Page) {
  await page.goto('/app/');
  await expect(page.getByTestId('catalog-grid').getByRole('link').first()).toBeVisible();
  // Room to scroll whatever the size of the test library.
  await page.evaluate(() => {
    const spacer = document.createElement('div');
    spacer.style.height = '3000px';
    document.querySelector('[data-testid="catalog-page"]')!.appendChild(spacer);
  });
  await page.evaluate(() => {
    const grid = document.querySelector('[data-testid="catalog-grid"]')!;
    window.scrollTo(0, window.scrollY + grid.getBoundingClientRect().bottom);
  });
  await expect(page.getByTestId('catalog-toolbar')).toHaveAttribute('data-stuck', '');
}

test('select and sort stay in reach down the list', async ({ page }) => {
  await scrollIntoTheList(page);
  const toolbar = page.getByTestId('catalog-toolbar');
  const barBottom = await page.locator('header').first().evaluate((bar) => bar.getBoundingClientRect().bottom);

  for (const control of [toolbar.getByRole('combobox', { name: 'Sort order' }), toolbar.getByRole('button', { name: 'Select' })]) {
    await expect(control).toBeInViewport({ ratio: 1 });
    expect((await control.boundingBox())!.y).toBeGreaterThanOrEqual(barBottom);
  }
  // It may not take a big part of a phone's screen.
  const bottom = await toolbar.evaluate((element) => element.getBoundingClientRect().bottom);
  expect(bottom - barBottom).toBeLessThan(page.viewportSize()!.height * 0.2);

  // The books being looked at stay where they are, although every card changes
  // height when its buttons make way for a checkbox.
  // The last row a little below the toolbar. How far back that is depends on the
  // size of the library and on where the Discover strip sits.
  await page.evaluate((top) => {
    const cards = document.querySelectorAll('[data-virtual-grid-row] > [data-book-id]');
    window.scrollBy(0, cards[cards.length - 1].getBoundingClientRect().top - top - 150);
  }, bottom);
  const place = () => page.evaluate((top) => {
    const id = (window as unknown as { heldBook?: string }).heldBook;
    const cards = [...document.querySelectorAll<HTMLElement>('[data-virtual-grid-row] > [data-book-id]')];
    const card = id ? cards.find((item) => item.dataset.bookId === id)
      : cards.find((item) => item.getBoundingClientRect().top > top);
    (window as unknown as { heldBook?: string }).heldBook = card?.dataset.bookId;
    return card?.getBoundingClientRect().top;
  }, bottom);
  await page.waitForTimeout(300);
  const before = await place();
  expect(before).toBeDefined();
  // The page holds the first row clear of the toolbar, which is a line taller
  // while selecting. That can be the row after this one, and this one's own
  // height changes by 8px. Unheld, the books move by more than 50px.
  for (const name of ['Select', 'Done']) {
    await toolbar.getByRole('button', { name, exact: true }).click();
    await page.waitForTimeout(700);
    expect(Math.abs((await place())! - before!), `after ${name}`).toBeLessThanOrEqual(12);
  }
});

test('a new order starts at the top of the list', async ({ page }) => {
  await scrollIntoTheList(page);
  await page.getByTestId('catalog-toolbar').getByRole('combobox', { name: 'Sort order' }).selectOption('abc');
  const gap = () => page.evaluate(() =>
    document.querySelector('[data-testid="catalog-grid"]')!.getBoundingClientRect().top
    - document.querySelector('[data-testid="catalog-toolbar"]')!.getBoundingClientRect().bottom);
  await expect.poll(async () => { const now = await gap(); return now >= 0 && now < 80; }).toBe(true);
});

test('keyboard focus in the toolbar is never under the top bar', async ({ page }) => {
  await scrollIntoTheList(page);
  const toolbar = page.getByTestId('catalog-toolbar');
  await toolbar.getByRole('combobox', { name: 'Sort order' }).focus();
  await page.keyboard.press('Shift+Tab');
  const focused = page.locator(':focus');
  await expect(focused).toHaveText('On hold');
  const barBottom = await page.locator('header').first().evaluate((bar) => bar.getBoundingClientRect().bottom);
  await expect.poll(async () => (await focused.boundingBox())!.y).toBeGreaterThanOrEqual(barBottom);
});
