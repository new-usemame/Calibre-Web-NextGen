import assert from 'node:assert/strict';
import test, { afterEach } from 'node:test';

import {
  dateLocale, dateRegions, formatDate, formatDateTime, formatRegionExample, formatTime, NUMERIC_DATE, resolveDateLocale, setDateRegion,
} from '../src/lib/dateFormat.ts';

// #3462: which locale dates are formatted with. English is stored as plain "en", which Intl reads as US
// English, so the browser's own region has to be consulted, and only for the interface language.

const moment = new Date(2026, 11, 5, 16, 28); // 5 December 2026, 4:28 pm in whatever zone the suite runs in
const tidy = (text: string) => text.replace(/\s/g, ' ');

function browser(ui: string | undefined, languages: string[]) {
  Object.defineProperty(globalThis, 'document', { value: { documentElement: { lang: ui ?? '' } }, configurable: true });
  Object.defineProperty(globalThis, 'navigator', { value: { languages, language: languages[0] }, configurable: true });
}

afterEach(() => {
  Reflect.deleteProperty(globalThis, 'document');
  Object.defineProperty(globalThis, 'navigator', { value: { languages: ['en-US'], language: 'en-US' }, configurable: true });
});

test('interface language en with a browser set to en-AU is formatted as en-AU', () => {
  assert.equal(resolveDateLocale('en', ['en-AU']), 'en-AU');
  browser('en', ['en-AU']);
  assert.equal(dateLocale(), 'en-AU');
  assert.equal(tidy(formatDate(moment)), '5 Dec 2026');
  assert.equal(tidy(formatDateTime(moment)), '5 Dec 2026, 4:28 pm');
  assert.equal(tidy(formatTime(moment)), '4:28 pm');
});

test('the same interface language follows each browser region', () => {
  const shown = (region: string) => { browser('en', [region]); return tidy(formatDateTime(moment)); };
  assert.equal(shown('en-US'), 'Dec 5, 2026, 4:28 PM');
  assert.equal(shown('en-NZ'), '5 Dec 2026, 4:28 pm');
  assert.equal(shown('en-GB'), '5 Dec 2026, 16:28');
});

test('the browser is consulted in its order of preference and other languages are skipped', () => {
  assert.equal(resolveDateLocale('en', ['en-GB', 'en-US']), 'en-GB');
  assert.equal(resolveDateLocale('en', ['de-DE', 'fr', 'en-NZ']), 'en-NZ');
});

test('a browser in another language still says which region the reader is in', () => {
  assert.equal(resolveDateLocale('en', ['de-DE']), 'en-DE');
  assert.equal(resolveDateLocale('en', ['nl']), 'en-NL');
  // Chrome and Firefox add en-US behind the reader's own language by themselves.
  assert.equal(resolveDateLocale('en', ['de-DE', 'de', 'en-US', 'en']), 'en-DE');
  assert.equal(resolveDateLocale('en', ['pt-BR', 'pt', 'en-US', 'en']), 'en-001', 'no English for Brazil: the international form');
  assert.equal(resolveDateLocale('en', ['es-US', 'en-US']), 'en-US');
  browser('en', ['de-DE', 'de', 'en-US', 'en']);
  assert.equal(tidy(formatDateTime(moment)), '5 Dec 2026, 16:28');
  assert.equal(tidy(formatDate(moment, NUMERIC_DATE)), '05/12/2026');
});

test('a browser with no region of its own, or no languages, leaves the interface language alone', () => {
  assert.equal(resolveDateLocale('en', []), 'en');
  assert.equal(resolveDateLocale('en', ['en']), 'en');
  assert.equal(resolveDateLocale('de', ['en-US', 'en']), 'de');
});

test('a French interface does not pick up an English browser region', () => {
  assert.equal(resolveDateLocale('fr', ['en-AU']), 'fr');
  browser('fr', ['en-AU']);
  assert.match(tidy(formatDate(moment)), /^5 déc\.? 2026$/);
});

test('an interface language that names its own region keeps it', () => {
  assert.equal(resolveDateLocale('en-US', ['en-AU']), 'en-US');
  assert.equal(resolveDateLocale('pt_BR', ['pt-PT']), 'pt-BR');
  assert.equal(resolveDateLocale('zh_Hans_CN', ['zh-TW']), 'zh-Hans-CN');
});

test('a script is respected when the interface language has none', () => {
  assert.equal(resolveDateLocale('zh', ['zh-TW', 'zh-CN']), 'zh-CN');
});

test('a missing or unusable interface language is left to the browser', () => {
  assert.equal(resolveDateLocale(undefined, ['en-AU']), undefined);
  assert.equal(resolveDateLocale('', ['en-AU']), undefined);
  assert.equal(resolveDateLocale('C', ['en-AU']), undefined);
  assert.equal(resolveDateLocale('en_US.UTF-8', ['en-AU']), undefined);
});

test('a caller that knows the interface language can pass it', () => {
  browser('en', ['en-AU']);
  assert.match(tidy(formatDate(moment, { locale: 'fr' })), /^5 déc\.? 2026$/);
  assert.equal(tidy(formatDate(moment, { locale: 'en-US' })), 'Dec 5, 2026');
});

test('fields replace the default style instead of clashing with it', () => {
  browser('en', ['en-AU']);
  assert.equal(tidy(formatDate(moment, { year: 'numeric', month: 'long', day: 'numeric' })), '5 December 2026');
  assert.equal(tidy(formatDate(moment, NUMERIC_DATE)), '05/12/2026');
  browser('en', ['en-US']);
  assert.equal(tidy(formatDate(moment, NUMERIC_DATE)), '12/5/2026');
});

test('a calendar day passed with utc does not shift in a zone behind UTC', () => {
  const previous = process.env.TZ;
  process.env.TZ = 'America/Los_Angeles';
  try {
    browser('en', ['en-AU']);
    const day = '2026-12-05T00:00:00Z';
    assert.equal(tidy(formatDate(day, { utc: true })), '5 Dec 2026');
    assert.equal(tidy(formatDate(day, { year: 'numeric', month: 'long', day: 'numeric', utc: true })), '5 December 2026');
    assert.equal(tidy(formatDate(day)), '4 Dec 2026', 'without utc the same instant is the evening before');
  } finally {
    if (previous === undefined) delete process.env.TZ; else process.env.TZ = previous;
  }
});

test('a value that is not a date is an empty string, not an exception', () => {
  browser('en', ['en-AU']);
  assert.equal(formatDate('not a date'), '');
  assert.equal(formatDateTime(Number.NaN), '');
  assert.equal(formatTime(new Date('nope')), '');
});

test('strings and timestamps are accepted as well as dates', () => {
  browser('en', ['en-AU']);
  assert.equal(tidy(formatDate('2026-12-05T12:00:00Z', { utc: true })), '5 Dec 2026');
  assert.equal(tidy(formatDate(Date.UTC(2026, 11, 5, 12), { utc: true })), '5 Dec 2026');
});

test('a region chosen in Account replaces the one worked out from the browser', () => {
  assert.equal(resolveDateLocale('en', ['en-US'], 'AU'), 'en-AU');
  assert.equal(resolveDateLocale('en', ['en-AU'], 'US'), 'en-US');
  assert.equal(resolveDateLocale('fr', ['en-US'], 'CA'), 'fr-CA');
});

test('a region Intl has no data for in the interface language leaves Automatic in charge', () => {
  assert.equal(resolveDateLocale('fr', ['fr-FR'], 'NZ'), 'fr-FR');
});

test('changing the chosen region changes how dates are shown straight away', () => {
  browser('en', ['en-US']);
  setDateRegion('AU');
  assert.equal(tidy(formatDateTime(moment)), '5 Dec 2026, 4:28 pm');
  setDateRegion('');
  assert.equal(tidy(formatDateTime(moment)), 'Dec 5, 2026, 4:28 PM');
});

test('each region example shows that region, and Automatic ignores the saved choice', () => {
  browser('en', ['en-AU']);
  setDateRegion('US');
  assert.equal(tidy(formatRegionExample('', moment)), '5 Dec 2026, 4:28 pm');
  assert.equal(tidy(formatRegionExample('GB', moment)), '5 Dec 2026, 16:28');
  assert.equal(tidy(formatRegionExample('US', moment)), 'Dec 5, 2026, 4:28 PM');
  setDateRegion('');
});

test('only regions that change something are offered in a language', () => {
  assert.equal(dateRegions('en').length, 6);
  assert.deepEqual(dateRegions('fr'), ['CA']);
  assert.deepEqual(dateRegions('de'), []);
});
