import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';

const repo = path.resolve(import.meta.dirname, '../..');
const values = ['Alpha', 'Beta', 'QA. 76..', 'Smith, Jr.', '__proto__', 'constructor',
  'Quote" autofocus onfocus="window.pickerInjected=true'];

async function mount(page: Page, classic: boolean, multiple: boolean, value = '', failFirst = false,
                     entries: { value: string; depth: number }[] = values.map(value => ({ value, depth: 0 })),
                     storedValues = value ? (multiple ? value.split(',') : [value]) : []) {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  let attempts = 0;
  await page.route('**/ajax/get_cc_tree/*', route => route.fulfill({ status: failFirst && attempts++ === 0 ? 503 : 200, json: {
    hierarchical: entries.some(entry => entry.depth > 0), is_multiple: multiple, entries,
  } }));
  // Personal browse visibility must not hide a column's editor choices.
  await page.route('**/api/v1/columns/*/tree', route => route.fulfill({ status: 404, json: {} }));
  let body: string;
  if (classic) {
    const modal = fs.readFileSync(path.join(repo, 'cps/templates/custom_column_modal.html'), 'utf8')
      .replace(/\{#[\s\S]*?#\}/g, '').replace(/\{\{ _\('([^']*)'\) \}\}/g, '$1');
    // Mirror book_edit.html: multiline only for multi-value or hierarchical.
    const multiline = multiple || entries.some(entry => entry.depth > 0);
    const attrs = 'id="custom_column_7" name="custom_column_7" data-custom-column-text';
    const field = multiline ? `<textarea ${attrs}></textarea>` : `<input ${attrs}>`;
    body = `<form id="book_edit_frm"><button type="button" class="btn-cc-picker"
      data-column-id="7" data-column-name="Shelf">Open</button>${field}</form>${modal}`;
  } else {
    body = `<div id="root"></div><script type="module">
      import RefreshRuntime from '/static/app/@react-refresh';
      RefreshRuntime.injectIntoGlobalHook(window);
      window.$RefreshReg$ = () => {}; window.$RefreshSig$ = () => type => type;
      window.__vite_plugin_react_preamble_installed__ = true;
      window.pickerTest = ${JSON.stringify({value, multiple})};
      await import('/static/app/component-tests/picker-harness.tsx');
    </script>`;
  }
  await page.route('**/picker-harness', route => route.fulfill({ contentType: 'text/html',
    body: `<html><body><script>window.__CWNG_PREFIX__='';</script>${body}</body></html>` }));
  await page.goto('/picker-harness');
  if (classic) {
    await page.addStyleTag({ content: '.modal {display:none} .modal.in {display:block}' });
    await page.addScriptTag({ path: path.join(repo, 'cps/static/js/libs/jquery.min.js') });
    await page.addScriptTag({ path: path.join(repo, 'cps/static/js/libs/bootstrap.min.js') });
    await page.evaluate(() => { (window as any).getPath = () => ''; });
    const field = page.locator('#custom_column_7');
    await field.fill(value);
    await field.evaluate((node, stored) => {
      (node as HTMLElement).dataset.ccValues = JSON.stringify(stored);
    }, storedValues);
    await page.addScriptTag({ path: path.join(repo, 'cps/static/js/get_cc_tree.js') });
    await page.getByRole('button', { name: 'Open', exact: true }).click();
  }
  if (failFirst) await expect(page.getByRole('button', { name: 'Try again', exact: true })).toBeVisible();
  else if (entries.some(entry => entry.value === 'Alpha')) {
    await expect(page.getByLabel('Alpha', { exact: true })).toBeVisible();
  }
  expect(errors).toEqual([]);
}

for (const classic of [false, true]) {
  test.describe(classic ? 'Classic picker' : 'New UI picker', () => {
    const result = (page: Page) => page.locator(classic ? '#custom_column_7' : '#result');
    test('filtering preserves selections and literal prototype/quote values stay data', async ({ page }) => {
      await mount(page, classic, true);
      await expect(page.getByLabel('constructor', { exact: true })).not.toBeChecked();
      await page.getByLabel('Alpha', { exact: true }).check();
      await page.getByLabel('Search or filter values', { exact: true }).fill('Beta');
      await page.getByLabel('Beta', { exact: true }).check();
      await page.getByLabel('Search or filter values', { exact: true }).fill('');
      await expect(page.getByLabel('Alpha', { exact: true })).toBeChecked();
      await page.getByLabel('__proto__', { exact: true }).check();
      const quoted = page.getByLabel(values[6], { exact: true });
      await quoted.check();
      await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
      expect((await result(page).inputValue()).split(',\n')).toEqual(['Alpha', 'Beta', '__proto__', values[6]]);
      expect(await page.evaluate(() => (window as any).pickerInjected)).toBeUndefined();
    });

    test('a single-value column replaces its value and preserves commas and dots', async ({ page }) => {
      await mount(page, classic, false, 'Smith, Jr.');
      await expect(page.getByLabel('Smith, Jr.', { exact: true })).toBeChecked();
      await page.getByLabel('QA. 76..', { exact: true }).check();
      await expect(page.getByLabel('Smith, Jr.', { exact: true })).not.toBeChecked();
      await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
      await expect(result(page)).toHaveValue('QA. 76..');
    });

    test('adding a flat value preserves spelling and cancel leaves the field alone', async ({ page }) => {
      await mount(page, classic, false, 'Alpha');
      await page.getByLabel('New value', { exact: true }).fill('QA. 76..');
      await page.getByRole('button', { name: 'Add', exact: true }).click();
      await expect(page.getByLabel('QA. 76..', { exact: true })).toBeChecked();
      await page.getByRole('button', { name: 'Cancel', exact: true }).click();
      await expect(result(page)).toHaveValue('Alpha');
    });

    test('failed choices cannot be applied and retry restores the picker', async ({ page }) => {
      await mount(page, classic, false, 'Alpha', true);
      await expect(page.getByRole('button', { name: 'Apply selection', exact: true })).toBeDisabled();
      await expect(result(page)).toHaveValue('Alpha');
      await page.getByRole('button', { name: 'Try again', exact: true }).click();
      await expect(page.getByLabel('Alpha', { exact: true })).toBeChecked();
      await page.getByLabel('Alpha', { exact: true }).uncheck();
      await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
      await expect(result(page)).toHaveValue('');
    });
  });
}

test('Classic picker distinguishes values that would display the same', async ({ page }) => {
  const crlf = 'History\r\nLocal Archives';
  const lf = 'History\nLocal Archives';
  await mount(page, true, true, lf, false, [
    { value: crlf, depth: 1 },
    { value: lf, depth: 2 },
    { value: 'History Local Archives', depth: 0 },
    { value: 'History [CRLF] Local Archives', depth: 0 },
  ], [crlf]);

  const crlfLabels = page.getByLabel('History [CRLF] Local Archives', { exact: true });
  const windows = crlfLabels.and(page.locator('label:has(.label) input'));
  const literal = crlfLabels.and(page.locator('label:not(:has(.label)) input'));
  const unix = page.getByLabel('History [LF] Local Archives', { exact: true });
  const plain = page.getByLabel('History Local Archives', { exact: true });
  await expect(windows).toBeChecked();
  await expect(literal).not.toBeChecked();
  await expect(unix).not.toBeChecked();
  await expect(plain).not.toBeChecked();
  await windows.uncheck();
  await unix.check();
  await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
  await expect(page.locator('#custom_column_7')).toHaveValue(lf);
  const selected = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(selected).toBe(JSON.stringify([lf]));
});


test('typing another category after a picker selection keeps the selected spelling', async ({ page }) => {
  const crlf = 'Local\r\nHistory';
  await mount(page, true, true, '', false, [{ value: crlf, depth: 0 }]);
  await page.getByLabel('Local History', { exact: true }).check();
  await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
  await page.locator('#custom_column_7').fill('Local\nHistory, Fiction');
  const selected = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(selected).toBe(JSON.stringify([crlf, 'Fiction']));
});

test('removing a picked value’s trailing space keeps the literal edit', async ({ page }) => {
  await mount(page, true, true, 'Local', false, [
    { value: 'Local', depth: 0 },
    { value: 'Local ', depth: 0 },
  ]);
  await page.getByLabel('Local', { exact: true }).uncheck();
  await page.getByLabel('Local ␠', { exact: true }).check();
  await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
  const field = page.locator('#custom_column_7');
  await expect(field).toHaveValue('Local ');
  await field.fill('Local');
  const selected = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(selected).toBe(JSON.stringify(['Local']));
});

test('editing one category keeps the exact value of the other picked category', async ({ page }) => {
  await mount(page, true, true, '', false, [
    { value: 'Local', depth: 0 },
    { value: 'Local ', depth: 0 },
    { value: 'Fiction', depth: 0 },
  ]);
  await page.getByLabel('Local ␠', { exact: true }).check();
  await page.getByLabel('Fiction', { exact: true }).check();
  await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
  await page.locator('#custom_column_7').fill('Local ,\nNonFiction');
  const selected = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(selected).toBe(JSON.stringify(['Local ', 'NonFiction']));
});

test('a stored comma does not swallow separate picked values when adding a category', async ({ page }) => {
  const picked = ['Science,Fiction', 'Science', 'Fiction'];
  await mount(page, true, true, '', false, picked.map(value => ({ value, depth: 0 })));
  for (const value of picked) {
    await page.getByLabel(value, { exact: true }).check();
  }
  await page.getByRole('button', { name: 'Apply selection', exact: true }).click();
  await page.locator('#custom_column_7').fill(picked.join(',\n') + ',\nHistory');
  const selected = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(selected).toBe(JSON.stringify([...picked, 'History']));

  await page.locator('#custom_column_7').fill([picked[0], picked[1], 'NonFiction'].join(',\n'));
  const edited = await page.locator('#book_edit_frm').evaluate(form =>
    new FormData(form as HTMLFormElement).get('custom_column_7_picker')
  );
  expect(edited).toBe(JSON.stringify([picked[0], picked[1], 'NonFiction']));
});
