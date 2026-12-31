import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { assertNoHorizontalOverflow } from './utils';

// Share my place (spec state/kindle-kids/specs/2026-10-11-share-my-place.md,
// criteria 14-15 and §10): one checkbox per device that can honor it, saved
// with PATCH /api/annotations/devices/<id> {share_place}, shown only while the
// server's share_place_gates switch is on. The device list and the PATCH are
// stubbed so the spec pins the page's contract, not server state.

const kobo = {
  public_id: 'device-1', label: 'Libra Colour', type: 'kobo', model: 'Kobo Libra Colour',
  firmware: '4.45.23684', first_seen: '2026-08-01T12:00:00', last_seen: '2026-08-09T12:00:00',
  annotation_count: 3, origin_annotation_count: 3, inventory_count: 0, inventory_observed: null,
  storage_free: null, storage_total: null, storage_observed: null, active: true, share_place: false,
  place_control: 'per_device',
};
const browser = {
  ...kobo, public_id: 'browser-1', type: 'webreader', kind: 'webreader', label: 'Browser',
  model: 'CWNG web reader', browser_identity: 'account',
};
// Stock KOReader (never sent X-CWNG-Device-ID): the server cannot tell its
// requests apart, so it always shares and offers no checkbox.
const koreader = {
  ...kobo, public_id: 'koreader-1', type: 'koreader', kind: 'koreader', label: 'Clara KOReader',
  model: 'KOReader', place_control: 'always_shared',
};
const HELP = 'With sharing on, this device opens books where you stopped on another device or in the web reader. It also shows which books you’ve finished. With sharing off, it keeps its own place. After a reset, a Kobo with sharing off shows books as unread.';
const PLUGIN_NOTE = 'Always shares its place. Install or update the NextGen Sync plugin on this device to choose.';

async function stubDevices(page: Page, patch: (body: unknown) => Promise<{ status: number; json: unknown }>,
  gates = true) {
  const devices = [{ ...kobo }, { ...koreader }, { ...browser }];
  const sent: { id: string; body: unknown }[] = [];
  await page.route('**/api/annotations/devices?*', route => route.fulfill({ json: {
    devices, total: devices.length, limit: 100, offset: 0, share_place_gates: gates,
  } }));
  await page.route(/\/api\/annotations\/devices\/[^/?]+$/, async (route) => {
    if (route.request().method() !== 'PATCH') return route.continue();
    const id = route.request().url().split('/').pop()!;
    const body = route.request().postDataJSON();
    sent.push({ id, body });
    const reply = await patch(body);
    if (reply.status === 200) {
      const device = devices.find(item => item.public_id === id)!;
      Object.assign(device, reply.json);
    }
    await route.fulfill({ status: reply.status, json: reply.json });
  });
  return sent;
}

const shareBox = (page: Page) => page.getByRole('checkbox', { name: 'Share my place', exact: true });
const open = async (page: Page, id: string) => {
  await page.goto(`/app/account/devices/${id}`);
  await expect(page.getByRole('heading', { name: 'Highlights and notes' })).toBeVisible();
};

test('Share my place saves per device and says what it does', async ({ page }) => {
  const sent = await stubDevices(page, async body => ({
    status: 200, json: { ...kobo, share_place: (body as { share_place: boolean }).share_place },
  }));
  // Stock KOReader can't choose, and is told why.
  await open(page, 'koreader-1');
  await expect(page.getByText(PLUGIN_NOTE, { exact: true })).toBeVisible();
  await expect(shareBox(page)).toHaveCount(0);

  await open(page, 'device-1');
  const libra = shareBox(page);
  await expect(libra).not.toBeChecked();
  await expect(libra).toHaveAccessibleDescription(HELP);

  await libra.focus();
  await page.keyboard.press('Space');
  await expect(libra).toBeChecked();
  await expect.poll(() => sent).toEqual([{ id: 'device-1', body: { share_place: true } }]);
  await expect(libra).toBeEnabled();

  await libra.click();
  await expect(libra).not.toBeChecked();
  await expect.poll(() => sent[sent.length - 1]).toEqual({ id: 'device-1', body: { share_place: false } });
  await expect(page.getByRole('alert').filter({ hasText: 'Share my place' })).toHaveCount(0);

  await assertNoHorizontalOverflow(page);
  const scan = await new AxeBuilder({ page }).include('main').analyze();
  expect(scan.violations.filter(v => ['critical', 'serious'].includes(v.impact ?? ''))).toEqual([]);
});

test('a failed Share my place save reverts the box and says so', async ({ page }) => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const sent = await stubDevices(page, async () => {
    await held;
    return { status: 500, json: { error: 'internal' } };
  });
  await open(page, 'browser-1');
  const web = shareBox(page);
  await web.click();
  // Immediate: the box flips while the save is in flight and cannot be re-sent.
  await expect(web).toBeChecked();
  await expect(web).toBeDisabled();
  release();
  await expect(web).not.toBeChecked();
  await expect(web).toBeEnabled();
  const alert = page.getByRole('alert').filter({ hasText: 'Could not save Share my place. Try again.' });
  await expect(alert).toBeVisible();
  await expect(alert).toHaveCount(1);
  expect(sent).toEqual([{ id: 'browser-1', body: { share_place: true } }]);
});

test('with the server switch off the page shows no Share my place controls', async ({ page }) => {
  const sent = await stubDevices(page, async () => ({ status: 500, json: {} }), false);
  await page.goto('/app/account/devices');
  await expect(page.getByRole('link', { name: 'Libra Colour', exact: true })).toBeVisible();
  // The account Browser keeps today's name while the switch is off.
  await expect(page.getByRole('link', { name: 'Browser', exact: true })).toBeVisible();
  await open(page, 'device-1');
  await expect(shareBox(page)).toHaveCount(0);
  await expect(page.getByText(HELP, { exact: true })).toHaveCount(0);
  await expect(page.getByText(PLUGIN_NOTE, { exact: true })).toHaveCount(0);
  expect(sent).toEqual([]);
});

test('Share my highlights is offered where it works and saves per device', async ({ page }) => {
  const sent: unknown[] = [];
  const devices = [{ ...kobo, can_share_highlights: false },
    { ...koreader, place_control: 'per_device', can_share_highlights: true, share_highlights: false },
    { ...browser, can_share_highlights: true, share_highlights: true }];
  await page.route('**/api/annotations/devices?*', route => route.fulfill({ json: {
    devices, total: 3, limit: 100, offset: 0, share_place_gates: true } }));
  await page.route('**/api/annotations/devices/koreader-1', (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill(sent.length === 1 ? { json: { ...devices[1], share_highlights: true } } : { status: 500, json: {} });
  });
  const box = page.getByRole('checkbox', { name: 'Share my highlights', exact: true });
  await open(page, 'browser-1');
  await expect(box).toBeChecked();
  await open(page, 'device-1');
  await expect(box).toHaveCount(0);
  await open(page, 'koreader-1');
  await expect(box).toHaveAccessibleDescription(/Changing or deleting one changes it on all of them/);

  await box.click();
  await expect(box).toBeEnabled();
  await expect(box).toBeChecked();
  // The second save fails: the box goes back and says so.
  await box.click();
  await expect(page.getByRole('alert').filter({ hasText: 'Could not save Share my highlights. Try again.' })).toBeVisible();
  await expect(box).toBeChecked();
  expect(sent).toEqual([{ share_highlights: true }, { share_highlights: false }]);
  await assertNoHorizontalOverflow(page);
});
