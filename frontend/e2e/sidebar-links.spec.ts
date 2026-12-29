import {test, expect} from '@playwright/test';

// Admin-set sidebar links (#1785), against the real settings API. Restores
// what was there, so other specs see the sidebar they expect.
test('an admin adds a link and it opens from the sidebar in a new tab', async ({page}, info) => {
  test.skip(info.project.name !== 'desktop', 'changes one setting shared by every project');
  const name = `Shelfmark ${info.project.name}`;
  await page.goto('/app/admin/library');
  const form = page.locator('main');
  const links = form.getByRole('group', {name: 'Sidebar links'});
  const save = form.getByRole('button', {name: 'Save settings'});

  await links.getByRole('button', {name: 'Add link'}).click();
  const row = links.getByRole('listitem').last();
  await expect(row.getByLabel('Name')).toBeFocused();
  await row.getByLabel('Name').fill(name);
  await row.getByLabel('Web address').fill('shelfmark.example.invalid');
  await save.click();
  await expect(form.getByRole('status')).toContainText('https://');

  await row.getByLabel('Web address').fill('https://shelfmark.example.invalid/');
  await save.click();
  await expect(form.getByText('Settings saved.')).toBeVisible();

  await page.goto('/app/');
  const link = page.getByTestId('sidebar-links').getByRole('link', {name: new RegExp(`^${name}`), includeHidden: true});
  await expect(link).toHaveAttribute('href', 'https://shelfmark.example.invalid/');
  await expect(link).toHaveAttribute('target', '_blank');
  await expect(link).toHaveAttribute('rel', /noopener/);

  await page.goto('/app/admin/library');
  await links.getByRole('button', {name: `Remove ${name}`}).click();
  await save.click();
  await expect(form.getByText('Settings saved.')).toBeVisible();
  await page.goto('/app/');
  await expect(page.getByRole('link', {name: new RegExp(`^${name}`), includeHidden: true})).toHaveCount(0);
});
