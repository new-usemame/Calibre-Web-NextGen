import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

async function openMetadataPanel(page: Page) {
  await page.goto('/app');
  const href = await page.locator('a[href*="/book/"]').first().getAttribute('href');
  const id = href?.match(/\/book\/(\d+)/)?.[1];
  expect(id, 'could not resolve a book id from the grid').toBeTruthy();
  await page.goto(`/app/book/${id}/edit`);
  await page.getByRole('button', { name: /fetch metadata from web/i }).click();
}

test('provider toggle persists to the server SSOT before the combined search', async ({ page }) => {
  let googleActive = true;
  let toggleBody: unknown;
  let searchObservedAfterToggle = false;

  await page.route('**/metadata/provider', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify([
        { id: 'google', name: 'Google Books', active: googleActive, initial: googleActive, globally_enabled: true },
        { id: 'openlibrary', name: 'Open Library', active: true, initial: true, globally_enabled: true },
        { id: 'admin-off', name: 'Admin Disabled', active: true, initial: true, globally_enabled: false },
      ]),
    });
  });
  await page.route('**/metadata/provider/google', async (route) => {
    toggleBody = route.request().postDataJSON();
    await new Promise((resolve) => setTimeout(resolve, 100));
    googleActive = (toggleBody as { value: boolean }).value;
    await route.fulfill({ status: 200, body: '' });
  });
  await page.route('**/metadata/search', async (route) => {
    searchObservedAfterToggle = !googleActive;
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        results: googleActive ? [
          { title: 'Google-only result', authors: [], cover: '', source: { id: 'google' } },
        ] : [
          { title: 'Open Library result', authors: [], cover: '', source: { id: 'openlibrary' } },
        ],
        providers: [
          { id: 'google', name: 'Google Books', status: googleActive ? 'ok' : 'disabled', count: googleActive ? 1 : 0, message: '' },
          { id: 'openlibrary', name: 'Open Library', status: 'ok', count: 1, message: '' },
        ],
      }),
    });
  });

  await openMetadataPanel(page);

  const google = page.getByRole('switch', { name: /Google Books/ });
  await expect(google).toHaveAttribute('aria-checked', 'true');
  await expect(page.getByText('Admin Disabled')).toHaveCount(0);

  const a11y = await new AxeBuilder({ page })
    .include('[class*="providerSection"]')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(a11y.violations.filter((violation) =>
    violation.impact === 'critical' || violation.impact === 'serious')).toEqual([]);

  await google.focus();
  await page.keyboard.press('Space');
  await expect(google).toHaveAttribute('aria-checked', 'false');
  await expect(page.getByRole('button', { name: /^Search$/ })).toBeDisabled();
  await expect(google).toBeEnabled();

  expect(toggleBody).toEqual({ id: 'google', value: false });
  await page.getByRole('button', { name: /^Search$/ }).click();
  await expect(page.getByText('Open Library result')).toBeVisible();
  await expect(page.getByText('Google-only result')).toHaveCount(0);
  expect(searchObservedAfterToggle, 'search reached the combined endpoint after the toggle persisted').toBe(true);
});

test('the author goes along with the book\'s own title, not with typed text', async ({ page }) => {
  const asked: URLSearchParams[] = [];
  await page.route('**/metadata/search', async (route) => {
    asked.push(new URLSearchParams(route.request().postData() ?? ''));
    await route.fulfill({ json: { results: [], providers: [] } });
  });
  await openMetadataPanel(page);
  const box = page.getByPlaceholder('Title, author, or ISBN');
  const hint = page.getByText(/author and ISBN of this book are used too/i);
  await expect(hint).toBeVisible();
  await box.press('Enter');
  await expect.poll(() => asked.length).toBe(1);
  expect(asked[0].get('authors')).toBeTruthy();

  await box.fill('something else');
  await expect(hint).toHaveCount(0);
  await box.press('Enter');
  await expect.poll(() => asked.length).toBe(2);
  expect([...asked[1].keys()].filter((key) => key === 'authors' || key === 'isbn')).toEqual([]);
});

test('a search says which sources refused, and an admin can fix a key there', async ({ page }) => {
  const source = (id: string, name: string, status: string, count = 0, message = '') =>
    ({ id, name, status, count, message, duration_ms: 1 });
  let saved: unknown;
  let saveStatus = 500;
  await page.route('**/metadata/search', (route) => route.fulfill({ json: {
    results: [],
    providers: [
      source('openlibrary', 'Open Library', 'empty', 0, 'No results.'),
      source('hardcover', 'Hardcover', 'missing_key', 0, 'Hardcover rejected the key.'),
      source('amazon', 'Amazon', 'blocked', 0, 'Wait a minute and search again.'),
      source('douban', 'Douban', 'disabled', 0, 'Disabled.'),
    ],
    log: { id: '3f9a1c20', lines: ['09:12:44 WARN amazon: 503 Service Unavailable'] },
  } }));
  await page.route('**/metadata/keys', (route) => route.fulfill({ json: [
    { id: 'hardcover', name: 'Hardcover', configured: false, can_edit: true, signup: 'https://example.org/key', help: 'Free account.' },
  ] }));
  await page.route('**/metadata/keys/hardcover', (route) => {
    saved = route.request().postDataJSON();
    return saveStatus === 200
      ? route.fulfill({ json: { id: 'hardcover', configured: true } })
      : route.fulfill({ status: saveStatus, json: { error: 'save failed' } });
  });

  await openMetadataPanel(page);
  await page.getByPlaceholder('Title, author, or ISBN').press('Enter');

  await expect(page.getByText('No matches found. 1 of 3 sources answered')).toBeVisible();
  await expect(page.getByText('Hardcover rejected the key.')).toBeVisible();
  await expect(page.getByText('Wait a minute and search again.')).toBeVisible();
  await expect(page.getByText('No match', { exact: true })).toBeHidden();
  await page.getByText('Source details').click();
  await expect(page.getByText('No match', { exact: true })).toBeVisible();

  await page.getByText('Search log').click();
  await expect(page.getByText('These lines are marked [search 3f9a1c20] in the server log.')).toBeVisible();
  await expect(page.getByText('503 Service Unavailable')).toBeVisible();

  await page.getByText('API keys').click();
  const key = page.getByLabel('Hardcover API key');
  await key.fill('secret');
  await key.press('Enter');
  await expect(page.getByText('The key could not be saved.')).toBeVisible();
  await expect(key).toHaveValue('secret');

  saveStatus = 200;
  await key.press('Enter');
  await expect(page.getByText('Key saved. Search again to use it.')).toBeVisible();
  await expect(page.getByText('Configured', { exact: true })).toBeVisible();
  await expect(key).toHaveValue('');
  expect(saved).toEqual({ value: 'secret' });

  const a11y = await new AxeBuilder({ page })
    .include('[class*="metaPanel"]')
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(a11y.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.html.slice(0, 130)} ${n.any[0]?.message ?? ""}`))).toEqual([]);
});
