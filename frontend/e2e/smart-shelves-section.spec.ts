import type { Page } from '@playwright/test';
import { test, expect } from './fixtures';

/** #585: the Smart shelves section can be moved on its own, and hidden. */

const sections = (page: Page) => page.locator('nav a[href$="/shelves"], nav a[href$="/magic"], nav a[href$="/authors"]')
  .evaluateAll((links) => links.map((link) => link.getAttribute('href')!.split('/').pop()!));
const edit = (page: Page) => page.getByRole('button', { name: 'Customize navigation' }).click();
const done = async (page: Page) => {
  const saved = page.waitForResponse((r) => r.url().endsWith('/api/v1/account/sidebar'));
  await page.getByRole('button', { name: 'Done' }).click();
  expect((await saved).status()).toBe(200);
};

test('Smart shelves moves on its own and can be hidden', async ({ secondaryUser }) => {
  test.skip(!!test.info().project.use.hasTouch, 'a touch screen keeps this list in a drawer; same list, same code');
  const { page } = secondaryUser;
  await page.setViewportSize({ width: 1280, height: 1000 });
  await page.goto('/app/');
  await expect.poll(() => sections(page)).toEqual(['authors', 'shelves', 'magic']);

  await edit(page);
  const handle = page.locator('nav li[data-key="smart_shelves"] button').first();
  await handle.focus();
  for (let i = 0; i < 13; i++) await page.keyboard.press('ArrowUp');
  await done(page);
  await page.reload();
  await expect.poll(() => sections(page)).toEqual(['magic', 'authors', 'shelves']);

  await edit(page);
  await page.getByRole('button', { name: 'Delete Smart shelves' }).click();
  await done(page);
  await page.reload();
  await expect.poll(() => sections(page)).toEqual(['authors', 'shelves']);
  await expect(page.locator('#sidebar-smart-shelves')).toHaveCount(0);

  await edit(page);
  await page.getByRole('button', { name: 'Restore Smart shelves' }).click();
  await done(page);
  await expect.poll(() => sections(page)).toEqual(['magic', 'authors', 'shelves']);
});
