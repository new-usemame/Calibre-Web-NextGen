import { test, expect, type Page } from '@playwright/test';

/* A person's book request stands still until an administrator decides, so the
 * administrator has to hear about it wherever they are, not only on the
 * settings page that holds the queue. */
async function openAccountMenu(page: Page, waiting: number) {
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), locale: 'en', book_requests_waiting: waiting } });
  });
  await page.goto('/app/');
  await page.getByRole('button', { name: /^Account/ }).click();
}

test('an administrator is told about waiting book requests and taken to them', async ({ page }) => {
  await openAccountMenu(page, 2);
  await expect(page.getByRole('button', { name: /^Account.*Book requests to approve: 2/ })).toBeVisible();
  await page.getByRole('link', { name: 'Book requests to approve: 2' }).click();
  await expect(page.getByRole('heading', { name: 'Book sources', level: 1 })).toBeVisible();
});

test('nothing is said when no request is waiting', async ({ page }) => {
  await openAccountMenu(page, 0);
  await expect(page.getByRole('link', { name: 'My account' })).toBeVisible();
  await expect(page.getByText('Book requests to approve')).toHaveCount(0);
});
