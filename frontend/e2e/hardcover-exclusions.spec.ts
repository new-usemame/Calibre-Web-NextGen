import { test, expect, type Page } from '@playwright/test';

// #1307: the two per-book Hardcover switches on the edit page. The server's
// answers are played by the test, since its Hardcover sync is normally off.

async function openEditor(page: Page, exclusions: Record<string, boolean>) {
  await page.goto('/app/');
  const id = await page.evaluate(async () =>
    (await (await fetch('/api/v1/books?per_page=1')).json()).items?.[0]?.id ?? null);
  test.skip(id == null, 'no books');
  const saves: Record<string, unknown>[] = [];
  let stored = exclusions;
  await page.route(`**/api/v1/books/${id}/metadata`, async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON();
      saves.push(body);
      stored = body.hardcover_exclusions;
      await route.fulfill({ json: { id, ...body } });
      return;
    }
    const real = await route.fetch();
    await route.fulfill({ response: real, json: { ...(await real.json()), hardcover_exclusions: stored } });
  });
  await page.goto(`/app/book/${id}/edit`);
  await expect(page.getByRole('button', { name: 'Save changes' })).toBeVisible();
  return saves;
}

test('a book can be kept off Hardcover from the edit page', async ({ page }) => {
  const saves = await openEditor(page, { annotations: true, reading_progress: false });
  const group = page.getByRole('group', { name: 'Hardcover sync' });
  const notes = group.getByRole('checkbox', { name: /highlights and notes/ });
  const progress = group.getByRole('checkbox', { name: /reading progress/ });
  await expect(notes).toBeChecked();
  await expect(progress).not.toBeChecked();

  await progress.check();
  await notes.uncheck();
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect.poll(() => saves.length).toBe(1);
  expect(saves[0].hardcover_exclusions).toEqual({ annotations: false, reading_progress: true });
});

test('only the switches the server offers are shown', async ({ page }) => {
  await openEditor(page, { reading_progress: false });
  await expect(page.getByRole('checkbox', { name: /reading progress/ })).toBeVisible();
  await expect(page.getByRole('checkbox', { name: /highlights and notes/ })).toHaveCount(0);
});

test('without Hardcover sync the section is absent', async ({ page }) => {
  await openEditor(page, {});
  await expect(page.getByRole('group', { name: 'Hardcover sync' })).toHaveCount(0);
});
