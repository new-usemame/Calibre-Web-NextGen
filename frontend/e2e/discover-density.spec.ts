import { test, expect } from './fixtures';

/** #1629: the Discover strip ignored the Library's Book density. */
test('Discover covers follow the Book density', async ({ page }) => {
  await page.goto('./');
  const strip = page.getByTestId('discover-section');
  const card = strip.locator('a[href*="/book/"]').first();
  await expect(card).toBeVisible();
  const widthAt = async (label: string) => {
    await page.getByRole('button', { name: 'View settings' }).click();
    await page.getByRole('radio', { name: label }).check();
    await page.keyboard.press('Escape');
    return (await card.boundingBox())!.width;
  };
  const large = await widthAt('Comfortable'), medium = await widthAt('Compact'), small = await widthAt('Dense');
  expect(large).toBeGreaterThan(medium);
  expect(medium).toBeGreaterThan(small);
});
