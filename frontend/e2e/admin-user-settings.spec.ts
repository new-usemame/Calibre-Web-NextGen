import { test, expect } from './fixtures';
import { randomUUID } from 'node:crypto';

// An administrator limits what one account sees, renames it and gives it a new
// password in the new interface (#584); the account then signs in with it.
test('an administrator edits one account', async ({ page, browser }, info) => {
  test.skip(info.project.name !== 'desktop', 'one account is enough');
  const name = `edit584-${randomUUID().slice(0, 8)}`;
  await page.goto('/app/admin');
  const csrf = ((await (await page.request.get('/api/v1/auth/csrf')).json()) as { csrf_token: string }).csrf_token;
  const headers = { 'X-CSRFToken': csrf };
  const created = await page.request.post('/api/v1/admin/users', {
    headers, data: { name, password: 'Aa7!before-the-edit', roles: { viewer: true } },
  });
  expect(created.status(), await created.text()).toBe(201);
  const { id } = (await created.json()) as { id: number };
  try {
    await page.reload();
    await page.getByRole('link', { name: `Edit ${name}`, exact: true }).click();
    await expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();
    await page.getByLabel('Username').fill(`${name}-new`);
    await page.getByLabel('New password', { exact: true }).fill('Aa7!after-the-edit');
    await page.getByLabel('Only books with these tags').fill('No book has this tag');
    await page.getByRole('button', { name: 'Save settings' }).click();
    await expect(page.getByText('Settings saved.')).toBeVisible();
    await expect(page.getByRole('heading', { name: `${name}-new`, level: 1 })).toBeVisible();

    const other = await browser.newContext({ baseURL: new URL(page.url()).origin, storageState: { cookies: [], origins: [] } });
    const token = ((await (await other.request.get('/api/v1/auth/csrf')).json()) as { csrf_token: string }).csrf_token;
    const login = await other.request.post('/api/v1/auth/login', {
      headers: { 'X-CSRFToken': token }, data: { username: `${name}-new`, password: 'Aa7!after-the-edit', remember: false },
    });
    expect(login.ok(), await login.text()).toBeTruthy();
    expect(((await (await other.request.get('/api/v1/books')).json()) as { items: unknown[] }).items).toEqual([]);
    expect((await other.request.get(`/api/v1/admin/users/${id}/settings`)).status()).toBe(403);
    await other.close();
  } finally {
    await page.request.post(`/api/v1/admin/users/${id}/delete`, { headers });
  }
});
