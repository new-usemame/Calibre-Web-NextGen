import { test, expect, type Page } from '@playwright/test';

async function openSearch(page: Page) {
  await page.goto('/app/');
  const open = page.getByRole('button', { name: 'Search the library', exact: true });
  if (await page.evaluate(() => matchMedia('(max-width: 640px)').matches)) await open.click();
  return page.getByRole('combobox', { name: 'Search the library' });
}

test('library suggestions start unselected and submit either the typed text or the chosen match', async ({ page }) => {
  await page.route(url => url.pathname.endsWith('/api/v1/books') && url.searchParams.get('search') === 'christo'
    && url.searchParams.get('per_page') === '12', route => route.fulfill({ json: {
    items: [
      { title: 'Empire of Silence', authors: ['Christopher Ruocchio'] },
      { title: 'Christopher at Sea', authors: ['Christopher Ruocchio'] },
    ],
  } }));
  const input = await openSearch(page);
  const options = page.getByRole('search').getByRole('option');
  await input.fill('christo');
  await expect(options).toHaveText(['Christopher Ruocchio', 'Christopher at Sea']);
  await expect(input).not.toHaveAttribute('aria-activedescendant');
  await input.press('Enter');
  await expect(page).toHaveURL(/[?&]q=christo$/);
  await expect(options).toHaveCount(0);

  await openSearch(page);
  await input.fill('christo');
  await expect(options).toHaveCount(2);
  await input.press('ArrowDown');
  await expect(options.first()).toHaveAttribute('aria-selected', 'true');
  await input.press('Escape');
  await expect(input).toHaveValue('christo');
  await expect(options).toHaveCount(0);
  await input.press('Escape');
  await expect(input).toHaveValue('');
  await expect(input).toBeFocused();
  await expect(page).not.toHaveURL(/[?&]q=/);
  await input.fill('christo');
  await expect(options).toHaveCount(2);
  await input.press('ArrowUp');
  await input.press('Enter');
  await expect(page).toHaveURL(/[?&]q=Christopher%20at%20Sea$/);

  await openSearch(page);
  await input.fill('christo');
  if (test.info().project.use.hasTouch) await options.first().tap();
  else await options.first().click();
  await expect(page).toHaveURL(/[?&]q=Christopher%20Ruocchio$/);
});

test('a failed suggestion request leaves the typed query usable', async ({ page }) => {
  await page.route(url => url.pathname.endsWith('/api/v1/books') && url.searchParams.get('search') === 'atl'
    && url.searchParams.get('per_page') === '12', route => route.fulfill({ status: 503, json: {} }));
  const input = await openSearch(page);
  const failure = page.waitForResponse(response => response.status() === 503);
  await input.fill('atl');
  await failure;
  await expect(input).toHaveAttribute('aria-expanded', 'false');
  await input.press('Enter');
  await expect(page).toHaveURL(/[?&]q=atl$/);
});

test('suggestions ease off when the server answers slowly', async ({ page }) => {
  const asked: { term: string; at: number }[] = [];
  await page.route(url => url.pathname.endsWith('/api/v1/books') && url.searchParams.get('per_page') === '12'
    && !!url.searchParams.get('search'), async route => {
    asked.push({ term: new URL(route.request().url()).searchParams.get('search')!, at: Date.now() });
    await new Promise(done => setTimeout(done, 900));
    await route.fulfill({ json: { items: [{ title: 'Atlas of Rooms', authors: ['Ann Atl'] }] } });
  });
  const input = await openSearch(page);
  const options = page.getByRole('search').getByRole('option');
  await input.fill('atl');
  await expect(options).toHaveCount(2);
  const typed = Date.now();
  await input.fill('atla');
  await expect.poll(() => asked.map(({ term }) => term)).toEqual(['atl', 'atla']);
  expect(asked[1].at - typed).toBeGreaterThanOrEqual(1700);
});
