import { expect, test, type Page } from '@playwright/test';

// #548: a new token's secret is shown once, so the panel must not drop it, or
// claim to have copied it, before the admin has it.

const OLD = { id: 1, label: 'Old Wizarr', scopes: ['users:provision'], managed_roles: [] as string[], created_at: '2026-12-01T10:00:00+00:00', last_used_at: null };
const NEW = { ...OLD, id: 2, label: 'New Wizarr' };
const SECRET = 'cwng_st_example-secret';

async function openPanelWithNewToken(page: Page) {
  let rows = [OLD];
  await page.route('**/api/v1/admin/service-tokens**', async (route) => {
    const request = route.request();
    if (request.method() === 'POST') {
      rows = [NEW, ...rows];
      return route.fulfill({ status: 201, json: { ...NEW, token: SECRET } });
    }
    if (request.method() === 'DELETE') {
      const id = Number(new URL(request.url()).pathname.split('/').pop());
      rows = rows.filter((row) => row.id !== id);
      return route.fulfill({ status: 204 });
    }
    return route.fulfill({ json: { items: rows, scopes: [{ name: 'users:provision', description: 'Manage reader accounts' }], manageable_roles: ['upload', 'edit', 'delete_books'] } });
  });
  page.on('dialog', (dialog) => void dialog.accept());
  await page.goto('/app/admin');
  const panel = page.getByRole('region', { name: 'Service tokens' });
  await panel.getByLabel('Token label').fill(NEW.label);
  await panel.getByRole('button', { name: 'Create token' }).click();
  await expect(panel.getByText(SECRET, { exact: true })).toBeVisible();
  return panel;
}

test('revoking the old token keeps the new one on screen; revoking the new one clears it', async ({ page }) => {
  const panel = await openPanelWithNewToken(page);
  await panel.getByRole('button', { name: 'Revoke Old Wizarr' }).click();
  await expect(panel.getByRole('button', { name: 'Revoke Old Wizarr' })).toHaveCount(0);
  await expect(panel.getByText(SECRET, { exact: true })).toBeVisible();

  await panel.getByRole('button', { name: 'Revoke New Wizarr' }).click();
  await expect(panel.getByText(SECRET, { exact: true })).toHaveCount(0);
});

test('a copy that fails says so instead of reporting success', async ({ page }) => {
  // Plain HTTP on a LAN address has no navigator.clipboard.
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    document.execCommand = () => false;
  });
  const panel = await openPanelWithNewToken(page);
  await panel.getByRole('button', { name: 'Copy', exact: true }).click();
  await expect(panel.getByText('Could not copy. Select the token and copy it manually.')).toBeVisible();
  await expect(panel.getByText('Copied to clipboard.')).toHaveCount(0);
});

test('roles can be picked for a new token and changed on an existing one', async ({ page }) => {
  let row = { ...OLD };
  const sent: unknown[] = [];
  await page.route('**/api/v1/admin/service-tokens**', async (route) => {
    const request = route.request();
    if (request.method() !== 'POST') {
      return route.fulfill({ json: { items: [row], scopes: [], manageable_roles: ['upload', 'edit', 'delete_books'] } });
    }
    const body = request.postDataJSON();
    sent.push(body);
    if (new URL(request.url()).pathname.endsWith('/service-tokens')) {
      return route.fulfill({ status: 201, json: { ...NEW, ...body, token: SECRET } });
    }
    row = { ...row, ...body };
    return route.fulfill({ json: row });
  });
  await page.goto('/app/admin');
  const panel = page.getByRole('region', { name: 'Service tokens' });

  // Nothing is ticked to begin with, and the warning is beside the boxes.
  for (const name of ['Upload books', 'Edit metadata', 'Delete books']) {
    await expect(panel.getByRole('checkbox', { name })).not.toBeChecked();
  }
  await expect(panel.getByText('Whoever holds this token can sign in as any account it manages.')).toBeVisible();
  await panel.getByLabel('Token label').fill('New Wizarr');
  await panel.getByRole('checkbox', { name: 'Upload books' }).check();
  await panel.getByRole('button', { name: 'Create token' }).click();
  await expect(panel.getByText(SECRET, { exact: true })).toBeVisible();
  await expect(panel.getByRole('checkbox', { name: 'Upload books' })).not.toBeChecked();

  // On a phone the buttons go below the token's details, not beside them.
  const details = panel.getByRole('listitem').locator('div').first();
  expect((await details.boundingBox())!.width).toBeGreaterThan(200);
  await panel.getByRole('button', { name: 'Change roles for Old Wizarr' }).click();
  const item = panel.getByRole('listitem');
  await item.getByRole('checkbox', { name: 'Delete books' }).check();
  await item.getByRole('button', { name: 'Save' }).click();
  await expect(item.getByText('Also manages accounts that can: Delete books')).toBeVisible();
  await expect(item.getByRole('checkbox')).toHaveCount(0);
  expect(sent).toEqual([
    { label: 'New Wizarr', managed_roles: ['upload'] },
    { managed_roles: ['delete_books'] },
  ]);
});
