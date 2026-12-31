import { browserLocale } from './locale.ts';

/**
 * Every date and time the new UI shows goes through here (#3462).
 *
 * English is stored as plain "en", which Intl treats as US English ("Dec 5, 2026, 4:28 PM"). Most
 * people who read English are not American and expect "5 Dec 2026, 4:28 pm", and pages used to
 * disagree because each picked its locale its own way. The locale is now chosen in one place:
 *
 *   1. The interface language when it already names a region ("pt-BR", "zh-Hans-CN").
 *   2. Otherwise the first language the browser lists that matches the interface language, so UI
 *      "en" with a browser set to "en-AU" gives "en-AU".
 *   3. Otherwise the interface language as it is read in the region of the browser's first language:
 *      UI "en" in a German browser gives "en-DE", "5 Dec 2026, 16:28". Browsers put "en-US" behind the
 *      reader's own language by themselves, so there it doesn't count as a match for rule 2.
 *   4. Otherwise the interface language.
 *
 * A region chosen in Account replaces the one worked out above, where Intl has the interface
 * language for that region.
 *
 * Calendar dates that carry no time of day (a publication date, a reading-year day) must pass
 * `utc: true`, or they shift by a day in time zones behind UTC.
 */
export interface DateFormatOptions extends Intl.DateTimeFormatOptions {
  /** The value is a calendar day, not a moment: format it in UTC so the day cannot shift. */
  utc?: boolean;
  /** The interface language, when the caller has it; otherwise <html lang>. */
  locale?: string;
}

export type DateInput = Date | string | number;

/** 5/12/2026: what toLocaleDateString() gives with no options, for compact table cells. */
export const NUMERIC_DATE: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'numeric', day: 'numeric' };
/** 5/12/2026, 4:28:12 pm: what toLocaleString() gives with no options, for audit timestamps. */
export const NUMERIC_DATE_TIME: Intl.DateTimeFormatOptions = { ...NUMERIC_DATE, hour: 'numeric', minute: 'numeric', second: 'numeric' };

/** The regions Account offers besides Automatic. Keep in step with ALLOWED_DATE_REGIONS in cps/api/account.py. */
export const DATE_REGIONS = ['AU', 'CA', 'IE', 'NZ', 'GB', 'US'] as const;

/** The regions whose dates Intl knows in the interface language: all of them in English, Canada in French, none in German. */
export function dateRegions(ui: string | undefined): readonly string[] {
  const tag = browserLocale(ui);
  return tag ? DATE_REGIONS.filter((region) => inRegion(new Intl.Locale(tag), region)) : [];
}

/** The locale to format with, given the interface language and the browser's preferred languages. */
export function resolveDateLocale(ui: string | undefined, browser: readonly string[], region?: string): string | undefined {
  const automatic = automaticLocale(ui, browser);
  const tag = browserLocale(ui);
  if (!tag || !region) return automatic;
  return inRegion(new Intl.Locale(tag), region) ?? automatic;
}

function automaticLocale(ui: string | undefined, browser: readonly string[]): string | undefined {
  const tag = browserLocale(ui);
  if (!tag) return undefined;
  const wanted = new Intl.Locale(tag);
  if (wanted.region) return tag;
  const own = wanted.maximize();
  let first: Intl.Locale | undefined;
  let fallback = tag;
  for (const candidate of browser) {
    const canonical = browserLocale(candidate);
    if (!canonical) continue;
    const other = new Intl.Locale(canonical).maximize();
    if (other.language === own.language && other.script === own.script) {
      if (!first || other.region !== own.region) return canonical;
      if (fallback === tag) fallback = canonical;
    }
    first ??= other;
  }
  return (first?.region && inRegion(wanted, first.region)) || fallback;
}

/** `language` as it is read in `region`, if the browser knows how; English has an international form for the rest. */
function inRegion(language: Intl.Locale, region: string): string | undefined {
  const there = new Intl.Locale(language, { region });
  const known = new Intl.DateTimeFormat(there.toString()).resolvedOptions().locale === there.toString();
  if (known && there.maximize().script === language.maximize().script) return there.toString();
  return language.language === 'en' ? 'en-001' : undefined;
}

function browserLanguages(): readonly string[] {
  if (typeof navigator === 'undefined') return [];
  return navigator.languages?.length ? navigator.languages : navigator.language ? [navigator.language] : [];
}

let remembered: { key: string; locale: string | undefined } | null = null;

let chosenRegion = '';

/** The signed-in user's Account choice; empty means Automatic. */
export function setDateRegion(region: string | undefined): void {
  chosenRegion = region ?? '';
}

/** The locale every date is formatted with right now. */
export function dateLocale(ui?: string): string | undefined {
  const language = ui ?? (typeof document === 'undefined' ? undefined : document.documentElement.lang || undefined);
  const browser = browserLanguages();
  const key = `${language ?? ''}|${browser.join(',')}|${chosenRegion}`;
  if (remembered?.key !== key) remembered = { key, locale: resolveDateLocale(language, browser, chosenRegion) };
  return remembered.locale;
}

const STYLE_AND_FIELD_KEYS = [
  'dateStyle', 'timeStyle', 'weekday', 'era', 'year', 'month', 'day', 'dayPeriod',
  'hour', 'minute', 'second', 'fractionalSecondDigits', 'timeZoneName',
] as const;

function render(value: DateInput, options: DateFormatOptions | undefined, fallback: Intl.DateTimeFormatOptions): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const { utc, locale, ...intl } = options ?? {};
  const shaped = STYLE_AND_FIELD_KEYS.some((key) => (intl as Record<string, unknown>)[key] !== undefined) ? intl : { ...fallback, ...intl };
  return new Intl.DateTimeFormat(dateLocale(locale), utc ? { timeZone: 'UTC', ...shaped } : shaped).format(date);
}

/** A date: "5 Dec 2026". Pass fields or a style to change the shape. */
export function formatDate(value: DateInput, options?: DateFormatOptions): string {
  return render(value, options, { dateStyle: 'medium' });
}

/** A date and the time of day: "5 Dec 2026, 4:28 pm". */
export function formatDateTime(value: DateInput, options?: DateFormatOptions): string {
  return render(value, options, { dateStyle: 'medium', timeStyle: 'short' });
}

/** The time of day: "4:28 pm". */
export function formatTime(value: DateInput, options?: DateFormatOptions): string {
  return render(value, options, { timeStyle: 'short' });
}

/**
 * What a region choice looks like, for the Account picker. "" is Automatic, whatever is saved now.
 * Without the year, so that the longest one fits the field on a phone.
 */
export function formatRegionExample(region: string, value: Date = new Date()): string {
  const ui = typeof document === 'undefined' ? undefined : document.documentElement.lang || undefined;
  const locale = resolveDateLocale(ui, browserLanguages(), region);
  return [{ day: 'numeric', month: 'short' }, { timeStyle: 'short' }]
    .map((part) => new Intl.DateTimeFormat(locale, part as Intl.DateTimeFormatOptions).format(value)).join(', ');
}

/** The browser's time zone name, e.g. "Australia/Brisbane". */
export function browserTimeZone(): string {
  return new Intl.DateTimeFormat().resolvedOptions().timeZone;
}
