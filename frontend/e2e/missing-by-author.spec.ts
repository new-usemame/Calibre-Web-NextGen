import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

test('an author page shows what the library lacks, and asks for one or all of it', async ({ page }) => {
  const books = ['First', 'Second', 'Third'].map((title, i) => ({ work: `/works/OL${i}W`, title, year: 1900 + i, cover_id: null, requested: i === 0 }));
  const asked: string[][] = [];
  let down = true;
  await page.route('**/api/v1/auth/me', async (route) => { const response = await route.fetch(); await route.fulfill({ response, json: { ...await response.json(), acquisition_access: true } }); });
  await page.route('**/api/v1/acquisition/authors/*/missing', (route) => down
    ? route.fulfill({ status: 502, json: { error: { code: 'source_unavailable', message: 'down' } } })
    : route.fulfill({ json: { author: 'Somebody', books } }));
  await page.route('**/api/v1/acquisition/wishes', (route) => {
    asked.push(route.request().postDataJSON().books.map((book: { title: string; author: string }) => `${book.title}/${book.author}`));
    return route.fulfill({ status: 201, json: { wishes: [] } });
  });
  await page.goto('/app/authors');
  await page.locator('main a[href*="/authors/"]').first().click();
  const section = page.getByRole('region', { name: 'Not in your library' });
  await section.getByRole('button', { name: 'Show missing books' }).click();
  await expect(section.getByRole('alert')).toContainText('Open Library didn’t answer.');
  down = false;
  await section.getByRole('button', { name: 'Try again' }).click();
  await expect(section.getByRole('listitem')).toHaveCount(3);
  await expect(section.getByText('Requested', { exact: true })).toHaveCount(1);
  const findings = await new AxeBuilder({ page }).include('section[aria-labelledby=missing-by-author]').withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
  expect(findings.violations.map((v) => v.id)).toEqual([]);
  await section.getByRole('button', { name: 'Request all 2' }).click();
  await expect(section.getByText('Requested', { exact: true })).toHaveCount(3);
  expect(asked).toEqual([['Second/Somebody', 'Third/Somebody']]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
