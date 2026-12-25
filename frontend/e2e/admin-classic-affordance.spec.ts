import { test, expect } from '@playwright/test';

test('advanced server links disclose the intentional classic-view transition (#909)', async ({ page }) => {
  await page.goto('/app/admin');
  const adminNav = page.getByRole('navigation', { name: 'Admin navigation' });
  await expect(adminNav).toBeVisible();
  const cards = adminNav.locator('a').filter({ hasText: 'Opens in classic view' });
  await expect(cards).toHaveCount(5);
  // Duplicate detection has its own entry (#1048); it is a section of a page of the app now (#584).
  const duplicates = adminNav.getByRole('link', { name: 'Duplicates' });
  await expect(duplicates).toHaveAttribute('href', /\/app\/admin\/automation#duplicates$/);
  await duplicates.click();
  await expect(page.getByRole('heading', { name: 'Duplicates', level: 2 })).toBeInViewport();
});
