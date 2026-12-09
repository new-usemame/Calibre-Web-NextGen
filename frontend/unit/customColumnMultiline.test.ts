import assert from 'node:assert/strict';
import test from 'node:test';

import {
  apiValueToEditorLines,
  customValuesForForm,
  customValuesForSave,
  editorLinesToApiValue,
  isMultilineCustomColumn,
  pickerApply,
  pickerValues,
} from '../src/lib/customColumnMultiline.ts';

test('a multi-value API string loads as one value per line', () => {
  assert.equal(apiValueToEditorLines('A, B ,C'), 'A\nB\nC');
  assert.equal(apiValueToEditorLines(''), '');
  // A single-value dotted path is not split: it never goes through this helper.
  assert.equal(apiValueToEditorLines('Computers.DB'), 'Computers.DB');
});

test('textarea lines save back as the comma string, trimmed and in order', () => {
  assert.equal(editorLinesToApiValue(' B \nA\n\nC '), 'B, A, C');
  assert.equal(editorLinesToApiValue(''), '');
  assert.equal(editorLinesToApiValue('Computers..'), 'Computers..');
});

test('only multi-value and hierarchical columns use a textarea', () => {
  assert.equal(isMultilineCustomColumn({ is_multiple: false, hierarchical: true }), true);
  assert.equal(isMultilineCustomColumn({ is_multiple: false, hierarchical: false }), false);
  assert.equal(isMultilineCustomColumn({ is_multiple: true }), true);
});

test('form state converts only multi-value columns', () => {
  assert.deepEqual(customValuesForForm([
    { key: 'custom_column_1', is_multiple: true, value: 'A, B' },
    { key: 'custom_column_2', is_multiple: false, value: '778.3' },
  ]), {
    custom_column_1: 'A\nB',
    custom_column_2: '778.3',
  });
});

test('save converts multi-value lines but leaves single values unchanged', () => {
  assert.deepEqual(customValuesForSave(
    { custom_column_1: 'A\n B', custom_column_2: 'Computers.DB' },
    [
      { key: 'custom_column_1', is_multiple: true },
      { key: 'custom_column_2', is_multiple: false },
    ],
  ), {
    custom_column_1: 'A, B',
    custom_column_2: 'Computers.DB',
  });
});

test('the picker preselects lines and applies selections as lines', () => {
  assert.deepEqual(pickerValues('A\nB\nA\n', true), ['A', 'B']);
  assert.deepEqual(pickerValues('Computers.DB', false), ['Computers.DB']);
  assert.equal(pickerApply(new Set(['A', 'B']), true), 'A\nB');
  assert.equal(pickerApply(new Set(['A']), false), 'A');
  assert.equal(pickerApply(new Set(), false), '');
});
