import { test, expect, Page } from '@playwright/test';

/*
 * #3275 — a smart shelf offered only Newest, Oldest and Title, though the
 * server could already order it by author, series, publication date and rating.
 * Whatever the menu offers, the server must accept: a choice it doesn't know
 * comes back as Newest and the menu jumps away from what the reader picked.
 */

async function csrfToken(page: Page): Promise<string> {
  const res = await page.request.get('/api/v1/auth/csrf');
  return ((await res.json()) as { csrf_token: string }).csrf_token;
}

test('#3275 a smart shelf sorts by author, and by everything else its menu offers', async ({ page }) => {
  const headers = { 'X-CSRFToken': await csrfToken(page) };
  const created = await page.request.post('/magicshelf', {
    headers,
    data: {
      name: `e2e-3275-smart-${Date.now()}`,
      icon: '🪄',
      rules: {
        condition: 'AND',
        rules: [{ id: 'tag', field: 'tag', type: 'string', input: 'text', operator: 'not_contains', value: 'e2e-3275-never' }],
        valid: true,
      },
    },
  });
  expect(created.ok()).toBeTruthy();
  const shelfId = ((await created.json()) as { shelf_id: number }).shelf_id;

  try {
    await page.goto(`/app/magic/${shelfId}`);
    const sort = page.getByLabel('Sort order');
    await expect(sort).toHaveValue('new');

    const answered = (value: string) => page.waitForResponse((response) => {
      const url = new URL(response.url());
      return url.pathname === `/api/v1/magicshelf/${shelfId}` && url.searchParams.get('sort') === value;
    });

    const values = await sort.locator('option').evaluateAll(
      (options) => options.map((option) => (option as HTMLOptionElement).value));
    expect(values).toEqual(expect.arrayContaining(['authaz', 'authza', 'seriesaz', 'pubnew']));
    for (const value of values.filter((v) => v !== 'new')) {
      const response = answered(value);
      await sort.selectOption(value);
      expect(((await (await response).json()) as { sort: string }).sort, value).toBe(value);
    }

    const byAuthor = answered('authaz');
    await sort.selectOption({ label: 'Author A–Z' });
    await byAuthor;
    // The choice belongs to the shelf and is still there on the next visit.
    await page.reload();
    await expect(sort).toHaveValue('authaz');
  } finally {
    await page.request.post(`/magicshelf/${shelfId}/delete`, { headers }).catch(() => {});
  }
});
