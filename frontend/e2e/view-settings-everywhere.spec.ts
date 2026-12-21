import AxeBuilder from '@axe-core/playwright';
import { test, expect } from './fixtures';

// #2475: Export and the card options sit behind the same gear on every page
// with a book grid, not only on the library.
test('every book grid keeps Export and the card options in View settings', async ({ page }, info) => {
  await page.setViewportSize(info.project.use.viewport || { width: 1280, height: 800 });
  const { csrf_token } = await (await page.request.get('/api/v1/auth/csrf')).json();
  const headers = { 'X-CSRFToken': csrf_token };
  const name = `view-settings-${info.project.name}-${Date.now()}`;
  const { items } = await (await page.request.get('/api/v1/books?limit=1')).json();
  const shelf = await (await page.request.post('/api/v1/shelves', { headers, data: { name } })).json();
  let smartId: number | undefined;
  try {
    expect((await page.request.post(`/api/v1/shelves/${shelf.id}/books/${items[0].id}`, { headers })).ok()).toBeTruthy();
    const smart = await page.request.post('/magicshelf', { headers, data: {
      name, icon: 'fa-solid fa-wand-magic-sparkles', rules: { condition: 'AND', rules: [
        { id: 'title', field: 'title', type: 'string', operator: 'is_not_empty', value: null },
      ] },
    } });
    expect(smart.ok(), await smart.text()).toBeTruthy();
    smartId = (await smart.json()).shelf_id;

    const pages: [string, string][] = [
      ['shelf', `/app/shelf/${shelf.id}`],
      ['smart_shelf', `/app/magic/${smartId}`],
      ['advanced', `/app/search?title=${encodeURIComponent(items[0].title)}`],
      ['catalog', '/app/rated'],
    ];
    for (const [source, path] of pages) {
      await test.step(path, async () => {
        await page.goto(path);
        await page.getByTestId('catalog-view-settings').click();
        const menu = page.getByTestId('catalog-view-settings-menu');
        await expect(menu.getByTestId('show-shelf-tags')).toBeVisible();
        const payload = page.waitForRequest('**/api/v1/books/export');
        const file = page.waitForEvent('download');
        await menu.getByRole('button', { name: 'Export CSV' }).click();
        expect((await payload).postDataJSON()).toMatchObject({ source, format: 'csv' });
        await file;
        await expect(page.getByRole('button', { name: 'Export', exact: true })).toHaveCount(0);

        const box = (await menu.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
        const axe = await new AxeBuilder({ page }).include('[data-testid="catalog-view-settings-menu"]').analyze();
        expect(axe.violations.filter((v) => ['serious', 'critical'].includes(v.impact || ''))).toEqual([]);
        await page.keyboard.press('Escape');
        await expect(menu).toBeHidden();
      });
    }
  } finally {
    if (smartId) await page.request.post(`/magicshelf/${smartId}/delete`, { headers });
    await page.request.post(`/api/v1/shelves/${shelf.id}/delete`, { headers });
  }
});

test('the global library exports from View settings too', async ({ page, secondaryUser }, info) => {
  const { csrf_token } = await (await page.request.get('/api/v1/auth/csrf')).json();
  const updated = await page.request.post(`/api/v1/admin/users/${secondaryUser.id}`, {
    headers: { 'X-CSRFToken': csrf_token },
    data: { roles: { browse_global: true }, library_mode: 'personal_library' },
  });
  expect(updated.ok(), await updated.text()).toBeTruthy();
  const reader = secondaryUser.page;
  await reader.setViewportSize(info.project.use.viewport || { width: 1280, height: 800 });
  await reader.goto('/app/global');
  await reader.getByTestId('catalog-view-settings').click();
  const payload = reader.waitForRequest('**/api/v1/books/export');
  await reader.getByTestId('catalog-view-settings-menu').getByRole('button', { name: 'Export TXT' }).click();
  expect((await payload).postDataJSON()).toMatchObject({ source: 'global', format: 'txt' });
});

test('density picked on a shelf changes its grid and carries to the library', async ({ page }) => {
  const { csrf_token } = await (await page.request.get('/api/v1/auth/csrf')).json();
  const headers = { 'X-CSRFToken': csrf_token };
  const { items } = await (await page.request.get('/api/v1/books?limit=1')).json();
  const shelf = await (await page.request.post('/api/v1/shelves', { headers, data: { name: `density-${Date.now()}` } })).json();
  try {
    await page.request.post(`/api/v1/shelves/${shelf.id}/books/${items[0].id}`, { headers });
    await page.goto(`/app/shelf/${shelf.id}`);
    const grid = page.getByTestId('shelf-grid');
    await page.getByTestId('catalog-view-settings').click();
    await page.getByRole('radio', { name: 'Dense' }).check();
    await expect(grid).toHaveClass(/density_dense/);
    await page.goto('/app');
    await page.getByTestId('catalog-view-settings').click();
    await expect(page.getByRole('radio', { name: 'Dense' })).toBeChecked();
  } finally { await page.request.post(`/api/v1/shelves/${shelf.id}/delete`, { headers }); }
});
