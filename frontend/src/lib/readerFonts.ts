export interface ReaderFont {
  id: string;
  label: string;
  family: string;
  builtin: boolean;
  url?: string;
  format?: string;
}

/** Existing built-ins remain usable if the optional catalog request fails. */
export const BUILTIN_READER_FONTS: ReaderFont[] = [
  { id: 'default', label: 'Book default', family: 'initial', builtin: true },
  { id: 'Literata', label: 'Literata', family: "'Literata', serif", builtin: true },
  { id: 'Bitter', label: 'Bitter', family: "'Bitter', serif", builtin: true },
  { id: 'EB Garamond', label: 'EB Garamond', family: "'EB Garamond', serif", builtin: true },
  { id: 'Atkinson Hyperlegible Next', label: 'Atkinson Hyperlegible Next', family: "'Atkinson Hyperlegible Next', sans-serif", builtin: true },
  { id: 'OpenDyslexic', label: 'OpenDyslexic', family: "'OpenDyslexic', sans-serif", builtin: true },
  { id: 'Arial', label: 'Arial', family: 'Arial, Helvetica, sans-serif', builtin: true },
  { id: 'Yahei', label: 'Microsoft YaHei', family: '"Microsoft YaHei", sans-serif', builtin: true },
  { id: 'SimSun', label: 'SimSun', family: 'SimSun, serif', builtin: true },
  { id: 'KaiTi', label: 'KaiTi', family: 'KaiTi, serif', builtin: true },
];

// family, folder under /static/fonts, file name, and whether one file holds every weight.
const BUNDLED = [
  ['Literata', 'literata', 'Literata', false],
  ['Bitter', 'bitter', 'Bitter', true],
  ['EB Garamond', 'eb-garamond', 'EBGaramond', true],
  ['Atkinson Hyperlegible Next', 'atkinson-hyperlegible-next', 'AtkinsonHyperlegibleNext', true],
  ['OpenDyslexic', 'opendyslexic', 'OpenDyslexic', false],
] as const;

/** The fonts that come with the server. Each chapter is a document of its own, so each needs the
 * rules; a browser only fetches the font a page uses. `url` adds a reverse proxy's path. */
export function bundledFontFaceCss(url: (path: string) => string): string {
  return BUNDLED.flatMap(([family, folder, file, everyWeight]) =>
    (everyWeight
      ? [['400 700', 'normal', 'Regular'], ['400 700', 'italic', 'Italic']]
      : [['normal', 'normal', 'Regular'], ['normal', 'italic', 'Italic'],
        ['bold', 'normal', 'Bold'], ['bold', 'italic', 'BoldItalic']]
    ).map(([weight, style, cut]) =>
      `@font-face{font-family:'${family}';font-weight:${weight};font-style:${style};` +
      `font-display:swap;src:url('${url(`/static/fonts/${folder}/${file}-${cut}.woff2`)}') format('woff2');}`),
  ).join('');
}

export interface ReaderFontCatalog {
  items: ReaderFont[];
  limits: { max_file_bytes: number; max_fonts: number; max_total_bytes: number };
}

/** Only server-generated families and same-origin font URLs enter a stylesheet.
 * Labels remain ordinary text and never become CSS identifiers. */
export function readerFontFaceCss(items: ReaderFont[], origin: string): string {
  return items.flatMap(font => {
    if (!font.url || !/^[A-Za-z][A-Za-z0-9_-]{0,80}$/.test(font.family)
      || !['woff', 'woff2', 'truetype', 'opentype'].includes(font.format ?? '')) return [];
    try {
      const url = new URL(font.url, origin);
      if (url.origin !== new URL(origin).origin || !['http:', 'https:'].includes(url.protocol)) return [];
      return [`@font-face{font-family:${font.family};font-style:normal;font-weight:normal;` +
        `font-display:swap;src:url(${JSON.stringify(url.href)}) format('${font.format}');}`];
    } catch { return []; }
  }).join('');
}

export function readerFontFamily(items: ReaderFont[], id: string): string {
  return items.find(font => font.id === id)?.family || 'initial';
}
