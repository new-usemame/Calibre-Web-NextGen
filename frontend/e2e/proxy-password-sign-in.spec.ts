import { test, expect } from '@playwright/test';

/* #3289: with reverse-proxy header login on, one browser can choose the password
 * sign-in and go back. The server side is in
 * tests/unit/test_3289_password_sign_in_behind_proxy.py. */

test('the account menu offers the password sign-in when the proxy signed you in', async ({ page }) => {
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), can_choose_local_sign_in: true } });
  });
  await page.goto('/app/about');
  await page.getByRole('button', { name: /^account:/i }).click();
  await expect(page.getByRole('link', { name: 'Sign in with a password' }))
    .toHaveAttribute('href', /\/login\?local=1$/);
});

test('the sign-in page names the proxy account you can go back to', async ({ page }) => {
  await page.route('**/api/v1/auth/me', (route) => route.fulfill({
    status: 401, json: { error: { code: 'unauthenticated', message: 'Login required' } },
  }));
  await page.route('**/api/v1/auth/config', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), proxy_account: 'alice' } });
  });
  await page.goto('/app/login');
  await expect(page.getByRole('link', { name: 'Continue as alice', exact: true }))
    .toHaveAttribute('href', /\/login\?local=0$/);
});
