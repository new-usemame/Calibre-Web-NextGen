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
 *   3. Otherwise the interface language.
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

/** The locale to format with, given the interface language and the browser's preferred languages. */
export function resolveDateLocale(ui: string | undefined, browser: readonly string[]): string | undefined {
  const tag = browserLocale(ui);
  if (!tag) return undefined;
  const wanted = new Intl.Locale(tag);
  if (wanted.region) return tag;
  const script = wanted.maximize().script;
  for (const candidate of browser) {
    const canonical = browserLocale(candidate);
    if (!canonical) continue;
    const other = new Intl.Locale(canonical);
    if (other.language === wanted.language && other.maximize().script === script) return canonical;
  }
  return tag;
}

function browserLanguages(): readonly string[] {
  if (typeof navigator === 'undefined') return [];
  return navigator.languages?.length ? navigator.languages : navigator.language ? [navigator.language] : [];
}

let remembered: { key: string; locale: string | undefined } | null = null;

/** The locale every date is formatted with right now. */
export function dateLocale(ui?: string): string | undefined {
  const language = ui ?? (typeof document === 'undefined' ? undefined : document.documentElement.lang || undefined);
  const browser = browserLanguages();
  const key = `${language ?? ''}|${browser.join(',')}`;
  if (remembered?.key !== key) remembered = { key, locale: resolveDateLocale(language, browser) };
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

/** The browser's time zone name, e.g. "Australia/Brisbane". */
export function browserTimeZone(): string {
  return new Intl.DateTimeFormat().resolvedOptions().timeZone;
}
