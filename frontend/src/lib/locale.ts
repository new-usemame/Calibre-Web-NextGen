/** Convert stored Babel locale tags to valid browser language tags. */
export function browserLocale(locale?: string): string | undefined {
  if (!locale) return undefined;
  try { return Intl.getCanonicalLocales(locale.replace(/_/g, '-'))[0]; }
  catch { return undefined; }
}

/** A book's language code ("eng", "pt-BR") as a name in the reader's language. */
export function languageName(code: string, locale?: string): string {
  try {
    return new Intl.DisplayNames([browserLocale(locale) ?? 'en'], { type: 'language' }).of(code) ?? code;
  } catch { return code; }
}
