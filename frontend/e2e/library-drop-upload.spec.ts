import { expect, test, type Page } from '@playwright/test';

// #3105: a book dropped on the library uploads, without opening the Upload page.

async function fire(page: Page, type: string, from = 'body') {
  await page.evaluate(({ type, from }) => {
    const dataTransfer = new DataTransfer();
    dataTransfer.items.add(new File(['x'], 'dropped.epub', { type: 'application/epub+zip' }));
    document.querySelector(from)!.dispatchEvent(
      new DragEvent(type, { bubbles: true, cancelable: true, dataTransfer }));
  }, { type, from });
}

async function answerUploads(page: Page, body: object) {
  const bodies: string[] = [];
  await page.route('**/api/v1/upload', async (route) => {
    bodies.push(route.request().postData() ?? '');
    await route.fulfill({ json: body });
  });
  return bodies;
}

test('a book dropped on the library uploads right away', async ({ page }) => {
  const uploads = await answerUploads(page, {
    queued: ['dropped.epub'], errors: [{ filename: 'notes.xyz', error: 'Not allowed' }],
  });
  await page.goto('/app');
  await expect(page.getByTestId('catalog-page')).toBeVisible();

  await fire(page, 'dragover');
  await expect(page.getByText('Drop books to upload')).toBeVisible();
  await fire(page, 'drop');

  const result = page.getByTestId('library-drop-result');
  await expect(result).toContainText('1 file queued for import');
  await expect(result).toContainText('notes.xyz: Not allowed');
  await expect(page.getByText('Drop books to upload')).toBeHidden();
  expect(uploads).toHaveLength(1);
  expect(uploads[0]).toContain('dropped.epub');

  await result.getByRole('button', { name: 'Dismiss' }).click();
  await expect(result).toBeHidden();
});

test('a cover dragged inside the library is not an upload', async ({ page }) => {
  const uploads = await answerUploads(page, { queued: ['dropped.epub'], errors: [] });
  await page.goto('/app');
  await expect(page.getByTestId('catalog-page')).toBeVisible();

  await fire(page, 'dragstart');
  await fire(page, 'dragover');
  await fire(page, 'drop');
  await fire(page, 'dragend');
  await expect(page.getByTestId('library-drop-overlay')).toBeHidden();
  await expect(page.getByTestId('library-drop-result')).toBeHidden();
  expect(uploads).toHaveLength(0);
});

test('the Upload page handles its own drops once', async ({ page }) => {
  const uploads = await answerUploads(page, { queued: ['dropped.epub'], errors: [] });
  await page.goto('/app/upload');
  await expect(page.getByLabel('Choose books to upload')).toBeAttached();
  await fire(page, 'drop', 'label:has(input[type=file])');
  await expect(page.getByRole('status').filter({ hasText: 'dropped.epub' })).toBeVisible();
  await expect(page.getByTestId('library-drop-result')).toBeHidden();
  expect(uploads).toHaveLength(1);
});
