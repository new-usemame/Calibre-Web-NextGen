import assert from 'node:assert/strict';
import { test } from 'node:test';
import { languageName } from '../src/lib/locale.ts';

test('a catalog language code is shown as a name in the reader\'s language', () => {
  assert.equal(languageName('eng', 'en'), 'English');
  assert.equal(languageName('de', 'fr'), 'allemand');
  assert.equal(languageName('es', 'zh_Hans_CN'), '西班牙语');
});

test('a value that is not a language code is shown as the catalog wrote it', () => {
  assert.equal(languageName('Old English (ca. 450)', 'en'), 'Old English (ca. 450)');
});
