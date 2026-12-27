import { expect, test, type Locator, type Page } from '@playwright/test';
import { readFile } from 'node:fs/promises';

type HitExtent = {
  visual: [number, number];
  effective: [number, number];
};

type BookList = {
  items: Array<{ id: number }>;
};

type BookDetail = {
  id: number;
  formats: Array<{ format: string }>;
};

const APP_PASSWORD_LABEL = `SC 2.5.8 target probe ${Date.now()}`;
const TEMP_FORMAT = 'TXT';
const TEMP_FORMAT_FILE = new URL('../../tests/fixtures/sample_books/alice_in_wonderland.txt', import.meta.url);

async function measureEffectiveHitExtent(control: Locator): Promise<HitExtent> {
  // elementFromPoint() uses viewport coordinates. Keeping the control in view
  // before probing is therefore part of the measurement, not test setup fluff.
  await control.scrollIntoViewIfNeeded();

  return control.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const centreX = rect.left + rect.width / 2;
    const centreY = rect.top + rect.height / 2;
    const ownsHit = (hit: Element | null) =>
      hit !== null && (hit === element || element.contains(hit));

    const findBoundary = (
      visualRadius: number,
      hitAtDistance: (distance: number) => boolean,
    ) => {
      const step = 0.25;
      let lastHit = 0;
      let firstMiss = visualRadius;

      // Walk from the visual centre through the visual edge and outward. The
      // first non-owned point captures clipping and paint-order interception.
      for (let distance = step; distance <= visualRadius + 40; distance += step) {
        if (!hitAtDistance(distance)) {
          firstMiss = distance;
          break;
        }
        lastHit = distance;
      }

      // Refine the hit/miss boundary so integer pixel-centre quantisation does
      // not turn a genuine 24px target into a reported 23px target.
      for (let iteration = 0; iteration < 12; iteration += 1) {
        const candidate = (lastHit + firstMiss) / 2;
        if (hitAtDistance(candidate)) lastHit = candidate;
        else firstMiss = candidate;
      }
      return (lastHit + firstMiss) / 2;
    };

    const top = findBoundary(rect.height / 2, (distance) =>
      ownsHit(document.elementFromPoint(centreX, centreY - distance)));
    const bottom = findBoundary(rect.height / 2, (distance) =>
      ownsHit(document.elementFromPoint(centreX, centreY + distance)));
    const left = findBoundary(rect.width / 2, (distance) =>
      ownsHit(document.elementFromPoint(centreX - distance, centreY)));
    const right = findBoundary(rect.width / 2, (distance) =>
      ownsHit(document.elementFromPoint(centreX + distance, centreY)));

    return {
      visual: [Number(rect.width.toFixed(0)), Number(rect.height.toFixed(0))],
      effective: [
        // Chromium resolves hit-test coordinates to device-pixel cells. The
        // two boundary searches therefore include one shared pixel cell;
        // remove it to report the CSS-pixel distance between the boundaries.
        Number((left + right - 1).toFixed(0)),
        Number((top + bottom - 1).toFixed(0)),
      ],
    };
  });
}

async function expectSc258Target(label: string, control: Locator) {
  await expect(control).toBeVisible();
  // Visible is not hit-testable: a card or menu still settling, or a layer
  // fading out over it, makes every probe miss and reports -1x-1 (#2940). A
  // trial click waits until the control is stable and receives the pointer at
  // its centre, which is the state a user's tap meets. It fails if the
  // control never becomes reachable, so a real obstruction still fails here.
  await control.click({ trial: true });
  const measured = await measureEffectiveHitExtent(control);
  console.log(
    `${label}: visual ${measured.visual[0]}x${measured.visual[1]}, `
      + `effective ${measured.effective[0]}x${measured.effective[1]}`,
  );
  expect.soft(measured.effective[0], `${label} effective clickable width`).toBeGreaterThanOrEqual(24);
  expect.soft(measured.effective[1], `${label} effective clickable height`).toBeGreaterThanOrEqual(24);
}

async function csrfHeaders(page: Page) {
  const response = await page.request.get('/api/v1/auth/csrf');
  await expect(response).toBeOK();
  const { csrf_token } = await response.json() as { csrf_token: string };
  return { 'X-CSRFToken': csrf_token };
}

async function findBookWithoutTxt(page: Page) {
  const listResponse = await page.request.get('/api/v1/books?per_page=100');
  await expect(listResponse).toBeOK();
  const list = await listResponse.json() as BookList;

  for (const { id } of list.items) {
    const detailResponse = await page.request.get(`/api/v1/books/${id}`);
    await expect(detailResponse).toBeOK();
    const detail = await detailResponse.json() as BookDetail;
    if (!detail.formats.some(({ format }) => format.toUpperCase() === TEMP_FORMAT)) return detail.id;
  }

  throw new Error('The fixture has no book that can receive the temporary TXT format');
}

async function bookHasFormat(page: Page, bookId: number, format: string) {
  const response = await page.request.get(`/api/v1/books/${bookId}`);
  if (!response.ok()) return false;
  const detail = await response.json() as BookDetail;
  return detail.formats.some(({ format: current }) => current.toUpperCase() === format);
}

test('touch cover disclosure and action panel provide reachable targets', async ({ page, isMobile }) => {
  test.skip(isMobile !== true, 'coarse-pointer target-size regression');

  await page.goto('/app/');
  const details = page.locator('a[aria-label^="Open details for"]');
  await expect(details.first()).toBeVisible();

  const trigger = page.getByRole('button', { name: /^Actions for / }).first();
  await expectSc258Target('Touch card Actions', trigger);
  await trigger.click();
  const dialog = page.getByRole('dialog', { name: /^Actions for / });
  await expect(dialog).toBeVisible();
  for (const control of await dialog.locator('a,button').all()) {
    const box = await control.boundingBox();
    expect(box?.width, 'touch action panel target width').toBeGreaterThanOrEqual(44);
    expect(box?.height, 'touch action panel target height').toBeGreaterThanOrEqual(44);
  }
  await page.keyboard.press('Escape');

  // Book detail continues to offer the same full-size actions.
  const href = await details.first().getAttribute('href');
  const bookId = href!.match(/\/book\/(\d+)$/)![1];
  await page.goto(`/app/book/${bookId}`);
  await expectSc258Target(
    'Book page Read now',
    page.getByRole('link', { name: /^(Read now|Continue reading)/ }),
  );
  await page.getByTestId('book-actions-menu').click();
  await expectSc258Target(
    'Book page Edit metadata menuitem',
    page.getByRole('menuitem', { name: 'Edit metadata' }),
  );
  await page.keyboard.press('Escape');
  await expectSc258Target(
    'Book page Add to shelf',
    page.getByRole('button', { name: 'Add to shelf' }),
  );

  // Shelf removal is reachable from the same touch-sized card panel.
  const headers = await csrfHeaders(page);
  const created = await page.request.post('/api/v1/shelves', {
    headers,
    data: { name: `sc258-card-actions-${Date.now()}` },
  });
  expect(created.ok(), 'temporary shelf creation').toBeTruthy();
  const shelfId = ((await created.json()) as { id: number }).id;
  try {
    const added = await page.request.post(`/api/v1/shelves/${shelfId}/books/${bookId}`, { headers });
    expect(added.ok(), 'temporary shelf membership').toBeTruthy();
    await page.goto(`/app/shelf/${shelfId}`);
    const shelfTrigger = page.getByRole('button', { name: /^Actions for / }).first();
    await expectSc258Target('Shelf card Actions', shelfTrigger);
    await shelfTrigger.click();
    await expectSc258Target('Shelf panel Remove from shelf',
      page.getByRole('dialog').getByRole('button', { name: 'Remove from shelf', exact: true }));
    await page.keyboard.press('Escape');
  } finally {
    await page.request.post(`/api/v1/shelves/${shelfId}/delete`, { headers }).catch(() => undefined);
  }
});

test('compact controls expose at least a 24x24 effective clickable target', async ({ page }) => {
  // Keep the desktop browser context (fine pointer) while exercising the
  // responsive menu. Mobile emulation would activate the unrelated 44px
  // coarse-pointer rule and make the pre-fix control pass.
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto('/app/');
  await expectSc258Target('TopBar menu button', page.getByRole('button', { name: 'Open navigation' }));

  let appPasswordId: number | undefined;
  let formatBookId: number | undefined;
  let formatQueued = false;
  let mutationHeaders: Record<string, string> | undefined;

  try {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/app/account');

    const created = page.waitForResponse((response) =>
      response.url().includes('/api/v1/account/app-passwords')
        && response.request().method() === 'POST'
        && response.status() === 201);
    await page.getByLabel('App password label').fill(APP_PASSWORD_LABEL);
    await page.getByRole('button', { name: 'Generate' }).click();
    const createdPayload = await (await created).json() as { id: number };
    appPasswordId = createdPayload.id;

    const revokeButton = page.getByRole('button', { name: `Revoke ${APP_PASSWORD_LABEL}` });
    await expectSc258Target('Account revoke button', revokeButton);

    mutationHeaders = await csrfHeaders(page);
    formatBookId = await findBookWithoutTxt(page);
    const uploadResponse = await page.request.post(`/api/v1/books/${formatBookId}/formats`, {
      headers: mutationHeaders,
      multipart: {
        file: {
          name: 'sc258-target-precondition.txt',
          mimeType: 'text/plain',
          buffer: await readFile(TEMP_FORMAT_FILE),
        },
      },
    });
    await expect(uploadResponse).toBeOK();
    expect(uploadResponse.status()).toBe(202);
    formatQueued = true;

    await expect.poll(
      () => bookHasFormat(page, formatBookId!, TEMP_FORMAT),
      { message: `temporary ${TEMP_FORMAT} format was not attached by ingest`, timeout: 30_000 },
    ).toBe(true);

    await page.goto(`/app/book/${formatBookId}`);
    // The per-format delete button moved from Edit metadata to the book page's
    // Files section with the book-page actions cleanup.
    const deleteButton = page.getByTestId('book-files')
      .getByRole('button', { name: `Delete ${TEMP_FORMAT}` });
    await expectSc258Target('Book page Files format delete button', deleteButton);
  } finally {
    if (formatQueued && formatBookId !== undefined) {
      const deleted = await page.request.post(
        `/api/v1/books/${formatBookId}/formats/${TEMP_FORMAT}/delete`,
        { headers: mutationHeaders ?? await csrfHeaders(page) },
      );
      expect(deleted.status(), 'temporary format cleanup').toBe(204);
      await expect.poll(
        () => bookHasFormat(page, formatBookId!, TEMP_FORMAT),
        { message: `temporary ${TEMP_FORMAT} format was not cleaned up` },
      ).toBe(false);
    }

    if (appPasswordId !== undefined) {
      const revoked = await page.request.post(
        `/api/v1/account/app-passwords/${appPasswordId}/delete`,
        { headers: mutationHeaders ?? await csrfHeaders(page) },
      );
      expect(revoked.status(), 'temporary app-password cleanup').toBe(204);
    }
  }
});
