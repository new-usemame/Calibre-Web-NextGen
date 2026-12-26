import type { Page } from '@playwright/test';

/** The server asks an administrator for support a month after the first visit. A test can't wait that long. */
export async function supportAskIsDue(page: Page) {
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    const me = await response.json().catch(() => null);
    if (!me) return; // the test ended while this was on its way
    await route.fulfill({ response, json: { ...me, support: { show_project_links: true, url: null, label: null, ...me.support, ask: true } } });
  });
}
