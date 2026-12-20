import { test, expect } from '@playwright/test';

test('the cover disclosure and action dialog remain usable in the narrowest grid', async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem('cwng:catalog-density-v1', 'dense'));
  await page.setViewportSize({ width: 280, height: 800 });
  await page.goto('/app/');

  const grid = page.getByTestId('catalog-grid');
  await expect(grid).toHaveClass(/density_dense/);
  const details = grid.locator('a[aria-label^="Open details for"]').first();
  await expect(details).toBeVisible();
  const card = details.locator('..');
  const trigger = card.getByRole('button', { name: /^Actions for / });
  // Both boxes in one read, after the entrance animation: the page can move
  // between two separate measurements.
  const boxes = () => card.evaluate(async element => {
    for (let node: Element | null = element; node; node = node.parentElement) {
      await Promise.all(node.getAnimations().filter(a => a.playState === 'running'
        && Number.isFinite(a.effect?.getComputedTiming().endTime)).map(a => a.finished));
    }
    const box = (selector: string) => element.querySelector(selector)!.getBoundingClientRect().toJSON() as DOMRect;
    return { cover: box('[class*="coverWrap"]'), trigger: box('button[aria-label^="Actions for"]') };
  });
  await expect(trigger).toBeVisible();
  const { cover: coverBox, trigger: triggerBox } = await boxes();
  expect(triggerBox.width).toBeGreaterThanOrEqual(32);
  expect(triggerBox.height).toBeGreaterThanOrEqual(32);
  expect(triggerBox.x).toBeGreaterThanOrEqual(coverBox.x);
  expect(triggerBox.y).toBeGreaterThanOrEqual(coverBox.y);
  expect(triggerBox.x + triggerBox.width).toBeLessThanOrEqual(coverBox.x + coverBox.width);
  expect(triggerBox.y + triggerBox.height).toBeLessThanOrEqual(coverBox.y + coverBox.height);

  await trigger.focus();
  await trigger.press('Enter');
  const dialog = page.getByRole('dialog', { name: /^Actions for / });
  await expect(dialog).toBeVisible();
  const panel = await dialog.boundingBox();
  expect(panel).not.toBeNull();
  expect(panel!.x).toBeGreaterThanOrEqual(0);
  expect(panel!.x + panel!.width).toBeLessThanOrEqual(280);
  expect(panel!.y).toBeGreaterThanOrEqual(0);
  expect(panel!.y + panel!.height).toBeLessThanOrEqual(800);
  await expect(dialog.getByRole('link', { name: 'Read now', exact: true })).toBeVisible();
});
