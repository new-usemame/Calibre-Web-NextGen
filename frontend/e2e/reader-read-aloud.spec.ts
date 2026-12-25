import { expect, test, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/*
 * #325: the page has to stay with the voice, and a page turned by hand has to
 * win. Test browsers have no voices, so a silent one stands in: it takes its
 * time, names each word as it gets there, and ends.
 */
const EPUB = path.resolve(path.dirname(fileURLToPath(import.meta.url)),
  '../../tests/fixtures/koreader_xpointer/alice-222.epub');

const standIn = () => {
  const w = window as any;
  const voice = { name: 'Quiet', lang: 'en-US', voiceURI: 'quiet', localService: true, default: true };
  let current: any = null;
  let timers: number[] = [];
  w.said = [];
  w.pace = 1;
  const synth = {
    speaking: false, pending: false, getVoices: () => [voice],
    cancel() { timers.forEach(clearTimeout); timers = []; current = null; synth.speaking = false; },
    speak(u: any) {
      current = u; synth.speaking = true; w.said.push(u.text);
      for (const word of u.text.matchAll(/\S+/g)) {
        timers.push(window.setTimeout(() => u.onboundary?.({ charIndex: word.index }), word.index * w.pace));
      }
      timers.push(window.setTimeout(() => {
        if (current !== u) return;
        current = null; synth.speaking = false; u.onend?.();
      }, u.text.length * w.pace));
    },
  };
  Object.defineProperty(window, 'speechSynthesis', { value: synth });
  w.SpeechSynthesisUtterance = class { constructor(public text: string) {} };
};

/** Whether the sentence being read has a word on the page. */
const withTheVoice = (page: Page) => page.evaluate(() => {
  const frame = document.querySelector('iframe')!;
  const shown = frame.closest('.epub-container')!.getBoundingClientRect();
  const shift = frame.getBoundingClientRect().left;
  const marked = (frame.contentWindow as any).CSS.highlights?.get('cwng-read-aloud');
  if (!marked) return false;
  return [...([...marked][0] as Range).getClientRects()]
    .some((r) => r.width > 0 && r.left + shift >= shown.left - 1 && r.left + shift < shown.right);
});

test('the page turns with the voice, and the voice follows a page turned by hand', async ({ page }) => {
  await page.addInitScript(standIn);
  await page.route('**/show/**', (route) =>
    route.fulfill({ status: 200, contentType: 'application/epub+zip', body: readFileSync(EPUB) }));
  // Other tests reopen this book at their own place, beside this one.
  await page.route('**/api/v1/books/*/bookmark**', (route) => (route.request().method() === 'GET'
    ? route.continue() : route.fulfill({ status: 200, contentType: 'application/json', body: '{"ok":true}' })));
  const list = await (await page.request.get('/api/v1/books?per_page=200&sort=new')).json() as
    { items: { id: number; formats?: string[] }[] };
  const book = list.items.find((b) => (b.formats ?? []).some((f) => f.toLowerCase() === 'epub'))!;
  await page.goto(`/app/read/${book.id}`);
  await expect(page.locator('iframe').first()).toBeAttached({ timeout: 30_000 });
  await expect(page.getByText(/\d%$/)).toBeVisible({ timeout: 30_000 });
  const next = page.getByRole('button', { name: /Next page/ });
  for (let i = 0; i < 3; i += 1) { await next.click(); await page.waitForTimeout(400); }

  // A phone's bar has no room for the button.
  const start = page.getByRole('button', { name: 'Read aloud' });
  if (!(await start.isVisible())) await page.getByRole('button', { name: 'Reading appearance' }).click();
  await start.click();
  const place = () => page.locator('[role="progressbar"]').locator('xpath=preceding-sibling::*[1]').innerText();
  const before = await place();
  await expect.poll(place, { timeout: 20_000 }).not.toBe(before);
  await expect.poll(() => withTheVoice(page)).toBe(true);

  await page.evaluate(() => { (window as any).pace = 60; });
  await page.getByRole('button', { name: 'Next sentence' }).click();
  await page.waitForTimeout(300);
  const left = await place();
  await next.click();
  await expect.poll(place).not.toBe(left);
  await expect.poll(() => withTheVoice(page)).toBe(true);
  const chosen = await place();
  await page.waitForTimeout(1500);
  expect(await place()).toBe(chosen);

  await page.getByRole('button', { name: 'Stop reading aloud' }).click();
  const said = await page.evaluate(() => (window as any).said.length);
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => (window as any).said.length)).toBe(said);
  expect(await withTheVoice(page)).toBe(false);
});
