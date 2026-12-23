import { expect, test } from '@playwright/test';

// #3286: zh_Hans_CN has two underscores, and a browser rejects "zh-Hans_CN".
for (const locale of ['zh_Hans_CN', 'zh_Hant_TW']) {
  test(`Tasks and What's New write their dates in ${locale}`, async ({ page }) => {
    await page.route('**/api/v1/auth/me', async (route) => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...(await response.json()), locale } });
    });
    await page.route('**/api/v1/ingest-results', (route) => route.fulfill({ json: { items: [{
      id: 1, time: '2026-12-22T10:00:00Z', filename: 'uploaded.epub', added: true, message: 'Added',
      book: null, saved_to: null, detail: null,
    }] } }));
    await page.goto('/app/tasks');
    await expect(page.getByText('uploaded.epub')).toBeVisible();
    await expect(page.getByText(/2026年12月2[123]日/)).toBeVisible();
    await page.goto('/app/whats-new');
    await expect(page.getByText(/^20\d\d年\d+月\d+日$/).first()).toBeVisible();
  });
}
