import { test, expect, type Page } from '@playwright/test';
import { SPA_ROUTES, type SpaRouteName } from '../src/lib/routes';

/*
 * #1415: every page sits in the shared layout, so moving between pages never
 * moves the title. The list comes from the router's own table (App.tsx accepts
 * no path from anywhere else), so a new page is checked without being added here.
 */

/** Full-screen readers have no page header. */
const LEFT_OUT: SpaRouteName[] = ['reader', 'nativeReader'];
/** The book page shows its title beside the cover. */
const OWN_TITLE: SpaRouteName[] = ['book'];

const ROUTES = (Object.keys(SPA_ROUTES) as SpaRouteName[]).filter((name) => !LEFT_OUT.includes(name));

/** Open every door, so each route shows its own page and not "not available". */
async function allowEverything(page: Page) {
  await page.route('**/api/v1/auth/me', async (route) => {
    const response = await route.fetch();
    const me = await response.json();
    await route.fulfill({ response, json: {
      ...me, acquisition_access: true, features: { ...me.features, kindle_usb: true },
    } });
  });
}

const STATES = {
  'with its content': async () => {},
  'while it loads': async (page: Page) => {
    await page.route(/\/api\/v1\/(?!auth\/)/, () => { /* never answers */ });
  },
  'when it cannot load': async (page: Page) => {
    await page.route(/\/api\/v1\/(?!auth\/)/, (route) => route.fulfill({
      status: 404, json: { error: { code: 'not_found', message: 'Nothing here' } },
    }));
  },
};

for (const [state, prepare] of Object.entries(STATES)) {
  test(`every page keeps its title and icon in the same place ${state}`, async ({ page }) => {
    test.setTimeout(180_000);
    await prepare(page);
    await allowEverything(page);

    const problems: string[] = [];
    let expected: { route: string; place: string } | undefined;
    for (const name of ROUTES) {
      const path = SPA_ROUTES[name].replace(':id', '1');
      await page.goto(`/app${path}`);
      const layout = page.locator('#main [data-page-layout]');
      const found = await layout.first().waitFor({ timeout: 5_000 }).then(() => true, () => false);
      if (!found) { problems.push(`${path}: not inside <PageLayout>`); continue; }
      if (state === 'with its content') await page.waitForLoadState('networkidle', { timeout: 5_000 }).catch(() => {});

      const seen = await page.evaluate(() => {
        const main = document.getElementById('main')!;
        const origin = main.getBoundingClientRect();
        const place = (element: Element | null) => {
          const box = element?.getBoundingClientRect();
          return box && `${Math.round(box.left - origin.left)},${Math.round(box.top - origin.top)}`;
        };
        const title = main.querySelector('h1');
        return {
          layouts: main.querySelectorAll('[data-page-layout]').length,
          titles: main.querySelectorAll('h1').length,
          place: `icon ${place(main.querySelector('[data-page-icon] > *, [data-page-icon]'))}`
            + ` title ${place(title)} size ${title && getComputedStyle(title).fontSize}`,
          sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        };
      });
      if (seen.layouts !== 1) problems.push(`${path}: ${seen.layouts} layouts`);
      if (seen.sideways > 0) problems.push(`${path}: scrolls sideways by ${seen.sideways}px`);
      if (OWN_TITLE.includes(name)) continue;
      if (seen.titles !== 1) problems.push(`${path}: ${seen.titles} titles`);
      expected ??= { route: path, place: seen.place };
      if (seen.place !== expected.place) {
        problems.push(`${path}: ${seen.place}, but ${expected.route} has ${expected.place}`);
      }
    }
    expect(problems).toEqual([]);
  });
}
