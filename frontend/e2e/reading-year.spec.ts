import { expect, test } from '@playwright/test';
import { assertNoHorizontalOverflow } from './utils';

const YEAR = 2026;
const BOOKS = ['Emma', 'Persuasion', 'Dracula'].map((title, index) => ({
  id: 9_100 + index, title, authors: ['Jane Austen'], cover_url: null, large_cover_url: null, finished_on: `${YEAR}-0${index + 1}-05`,
}));

test('the library points to the past year, whose covers become a picture; a wrong date can be changed', async ({ page }) => {
  await page.clock.setFixedTime(new Date(`${YEAR}-12-28T12:00:00Z`));
  await page.addInitScript((year) => localStorage.removeItem(`cwng:year-card-closed-${year}`), YEAR);
  const saved: unknown[] = [];
  await page.route('**/api/v1/reading-year?*', (route) => route.fulfill({
    json: { year: YEAR, years: [YEAR], books: BOOKS, highlights: 12, kobo_minutes: 90 },
  }));
  await page.route('**/api/v1/reading-year/finished-on', async (route) => {
    const { ids, date } = route.request().postDataJSON();
    saved.push([ids, date]);
    await route.fulfill({ json: { changed: ids.length } });
  });

  await page.goto('/app');
  await page.getByRole('complementary', { name: `Your ${YEAR} in books` }).getByRole('link').click();
  await expect(page.getByRole('heading', { level: 1, name: `Your ${YEAR} in books` })).toBeVisible();
  await assertNoHorizontalOverflow(page);

  await page.getByRole('button', { name: 'Make a picture to share' }).click();
  const picture = page.getByRole('img', { name: `My ${YEAR} in books, 3 books` });
  await expect.poll(() => picture.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(1080);
  await page.getByRole('button', { name: 'Dracula', exact: true }).click();
  await expect(page.getByRole('img', { name: `My ${YEAR} in books, 2 books` })).toBeVisible();

  await page.getByRole('button', { name: /^Emma, finished .*Change the date$/ }).click();
  await page.getByLabel('When did you finish Emma?').fill(`${YEAR - 1}-06-01`);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect.poll(() => saved).toEqual([[[9100], `${YEAR - 1}-06-01`]]);
  await expect(page.getByLabel('When did you finish Emma?')).toHaveCount(0);
});
