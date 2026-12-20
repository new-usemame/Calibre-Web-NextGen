import { test, expect } from '@playwright/test';

/* The classic editor builds its result list from text that comes from outside.
 * None of it may run, and all of it shows as it was written. */
test('classic editor shows a source\'s text literally', async ({ page }) => {
  const hostile = '<img src=x onerror="window.ran = true">';
  await page.route('**/metadata/search', (route) => route.fulfill({ json: {
    results: [{
      title: `Title ${hostile}`, authors: [`Author ${hostile}`], publisher: `Publisher ${hostile}`,
      series: `Series ${hostile}`, series_index: 1, tags: [`Tag ${hostile}`], description: '<p>About <b>it</b></p>',
      url: 'https://example.com/book', cover: '', source: { id: 'openlibrary', description: 'Open Library', link: 'https://openlibrary.org/' },
      identifiers: { openlibrary: `"><img src=x onerror="window.ran = true">` },
    }],
    providers: [{ id: 'openlibrary', name: 'Open Library', status: 'ok', count: 1, message: '' }],
  } }));
  const { items } = await (await page.request.get('/api/v1/books?per_page=1')).json() as { items: { id: number }[] };
  await page.goto(`/admin/book/${items[0].id}`);
  await page.locator('#get_meta').click();
  await page.locator('#keyword').fill('anything');
  await page.locator('#keyword').press('Enter');

  const result = page.locator('#book-list li.media').first();
  await expect(result.locator('.meta_title')).toHaveText(`Title ${hostile}`);
  await expect(result).toContainText(`Tag ${hostile}`);
  await expect(result.locator('.meta_description b')).toHaveText('it');
  await result.getByRole('button', { name: 'Apply' }).click();
  await expect(page.locator('#title')).toHaveValue(`Title ${hostile}`);
  expect(await page.evaluate(() => (window as unknown as { ran?: boolean }).ran)).toBeUndefined();
});
