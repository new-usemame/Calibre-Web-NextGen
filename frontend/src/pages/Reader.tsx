import { observeReaderSelections } from '../../../cps/static/js/reading/selection-observer.js';
import {
  archiveMatchesFingerprint, chapterProgressCfi, resumeCfi, resumeForArchive,
  withResumeTimeout,
} from "../lib/readerResume";
import { type CSSProperties, useEffect, useRef, useState, useCallback, useId, useMemo } from 'react';
import { createPortal } from 'react-dom';
import { Link, useSearch } from 'wouter';
import ePub, { EpubCFI } from 'epubjs';
import { BETWEEN_PAGES, chapterStyles } from '../lib/reader/epubPlaces';
import {
  ChevronLeft, ChevronRight, X, List, Sun, Moon, Coffee, Loader2, Trash2,
  SlidersHorizontal, StickyNote, Undo2, Highlighter, MoonStar, Pencil, Maximize, Minimize,
  Search, MapPin, Copy, Bookmark, BookmarkCheck, BookA, Headphones,
} from 'lucide-react';
import {
  type ReaderSettings, isWorthResending, useBook, useBookmark, useReaderSettings,
  useAddPageBookmark, useMe, usePageBookmarks, useRemovePageBookmarks, type PageBookmark,
  useReadingSources, useRecordReaderOpen, useSaveBookmark, useSaveReaderSettings, useReaderFonts, type ReadingSource,
} from '../lib/queries';
import { annotationSourceLabel } from '../lib/annotationDevices';
import { apiPost, apiDelete, apiPatch, apiUrl, resourceUrl } from '../lib/api';
import { savePlace } from '../lib/keptBooks';
import { chapterAt, chapterStarts } from '../lib/reader/chapterStarts';
import type { ChapterStart } from '../lib/reader/chapterStarts';
import { ReaderSlider } from '../components/ReaderSlider';
import { setPageColor } from '../lib/themeColor';
import { useOffline } from '../lib/connection';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { VisuallyHidden } from '../components/VisuallyHidden';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { WordLookup } from '../components/WordLookup';
import { ReadAloudPlayer } from '../components/ReadAloudPlayer';
import { canReadAloud, useReadAloud, type ReadAloudProblem } from '../lib/reader/useReadAloud';
import { useT } from '../lib/i18n';
import { useAnnouncer } from '../lib/a11y/announcer';
import {
  DEFAULT_HIT_CAP, MIN_QUERY_LENGTH, searchBook, type SearchHit,
} from '../lib/reader/searchBook';
import { chapterLabelForHref, splitSearchExcerpt } from '../lib/reader/searchUi';
import { chapterPlace, opensDocument, type ChapterPlace } from '../lib/reader/chapterPlace';
import {
  bookmarksOnPage, inReadingOrder, pageExcerpt, type PageRange,
} from '../lib/reader/pageBookmarks';
import { flattenToc, tocFromNavigation, type TocItem } from '../lib/reader/toc';
import { safeLocalStorageGet, safeLocalStorageSet } from '../lib/safeStorage';
import { getReaderContentUrl, withLookupMode } from '../lib/readerTarget';
import { readerBookmarkBody } from '../lib/readerBookmark';
import {
  classifyHref, inBookTarget, isNoteElement, isNoterefAnchor, isOpenableHref,
  sanitizeNoteElement,
} from '../lib/readerLinks';
import { needsPlacing, resolveNativeAnnotations } from '../lib/reader/nativeAnnotations';
import { bundledFontFaceCss, readerFontFaceCss, readerFontFamily, BUILTIN_READER_FONTS, type ReaderFont } from '../lib/readerFonts';
import { restoreBookAttributeNamespaces } from '../lib/reader/attributeNamespaces';
import { useMediaQuery } from '../lib/useMediaQuery';
import { markPage, unmarkPage } from '../lib/reader/pageMark';
import type { PageSide, TapZone } from '../lib/reader/touchGestures';
import { ReaderTouchLayer, type TouchSelection } from './ReaderTouchLayer';
import styles from './Reader.module.css';

/*
 * Parent-side hit target for one visible run of one link in the book.
 *
 * Geometry only: the anchor itself is held in a ref, keyed by `key`, because a
 * DOM node from the book frame has no business in React state.
 */
interface LinkHit {
  key: string;
  /** The book's own href, verbatim — the hit target's stable identity. */
  href: string;
  left: number;
  top: number;
  width: number;
  height: number;
  label: string;
}

/** An open footnote, already sanitised. `target` is what "Go to note" displays. */
interface ReaderNote {
  html: string;
  label: string;
  target: string;
}

/*
 * Smallest hit target we will paint, in CSS pixels (WCAG 2.2 SC 2.5.8 asks for
 * 24). A footnote marker is often a 7px superscript digit, which is why tapping
 * one is a coin flip on a phone even when the routing is right. The box only
 * ever GROWS around the link's own rectangle and is then clipped to the page,
 * so it cannot push a neighbouring link's target off its own text.
 */
const MIN_LINK_HIT_PX = 24;

/** `epub:type` survives HTML parsing as a literal attribute name, but a book
 *  served as XHTML puts it in the OPS namespace. Ask for both. */
function epubTypeOf(element: Element): string | null {
  return element.getAttribute('epub:type')
    ?? element.getAttributeNS('http://www.idpf.org/2007/ops', 'type');
}

// Highlight colors as ARIA/label keys (SC 1.4.1: a color must never be conveyed
// by hue alone — every swatch + saved highlight carries the color's name).
const HILITE_ORDER = ['yellow', 'green', 'blue', 'red'] as const;
type HiliteColor = (typeof HILITE_ORDER)[number];

// Fill for a highlight the reader RENDERS. Wider than HILITE_ORDER on purpose:
// the palette the reader OFFERS is four colours, but a Kobo can hand us pink or
// grey (F-5769c9) and those have to paint as themselves rather than fall
// through to yellow. Rendered semi-transparent.
const HILITE_FILL: Record<string, string> = {
  yellow: '#e6c34a', red: '#d9534f', green: '#5cb85c', blue: '#5b9bd5',
  pink: '#e8afcf', grey: '#a0a0a0',
};

// What an unknown or absent colour paints as. Deliberately NOT a palette entry:
// a highlight still has to be visible, but falling back to yellow would make a
// colour we could not resolve indistinguishable from one the reader really did
// choose — the invented-colour bug this file's server side stopped doing.
const UNKNOWN_FILL = '#d0cbc2';

type ReaderTheme = 'light' | 'sepia' | 'dark' | 'black';

/** A saved highlight as the reader needs it: enough to list, jump to and edit. */
interface AnnRow {
  annotation_id: string;
  cfi_range: string | null;
  start_kobospan?: string | null;
  end_kobospan?: string | null;
  content_id?: string | null;
  start_offset?: number | null;
  end_offset?: number | null;
  highlighted_text: string | null;
  note_text: string | null;
  highlight_color: string | null;
  /** 'webreader' | 'kobo' | 'koreader' | 'textquote' | 'crosspoint' | 'calibre' | 'clippings' | null — shown so a device highlight is
   *  identifiable, and because only some origins carry a usable CFI. */
  source: string | null;
  /** Public id of the device that MADE this highlight, or null. Resolved
   *  against the `devices` map in the same response — never rendered raw, and
   *  never used to filter: see the loader below. */
  origin_device_id?: string | null;
  /** 'cfi' | 'pdf_quad' | 'comic_page' | 'koreader_xpointer' | 'unanchored' | 'text_quote' |
   *  null. Only 'unanchored' concerns this list: such a row is a note ABOUT the
   *  book with no passage attached, so it must not be drawn as a highlight that
   *  has lost its anchor. NULL means legacy EPUB CFI. */
  position_type: string | null;
  anchor_status?: string | null;
}

// epub.js ships loose types; the rendition/book objects are treated as `any`
// behind small typed wrappers so the rest of the component stays readable.
/* eslint-disable @typescript-eslint/no-explicit-any */

// !important on the body rules so a theme switch always wins over the book's own
// CSS and any previously-selected theme (without it, re-selecting a theme epub.js
// considers "already applied" can leave the prior background showing).
const THEMES: Record<ReaderTheme, { body: Record<string, string> }> = {
  light: { body: { background: '#fbf7ee !important', color: '#2a2a2a !important' } },
  sepia: { body: { background: '#f2e6cf !important', color: '#43381f !important' } },
  dark: { body: { background: '#15110c !important', color: '#cdc6bb !important' } },
  /*
   * A FOURTH theme, and not a duplicate of dark: the ground is pure black so an
   * OLED screen switches those pixels off, which is the whole point of a black
   * theme at night. `dark` is a warm near-black (#15110c) and still lights every
   * pixel.
   *
   * The classic reader has had this for years and stores it as `blackTheme`;
   * this reader mapped that value onto `dark`, so anyone who chose Black got the
   * brown-black instead and could not get back — the same shape as the column
   * preference that was being saved and ignored.
   *
   * Ink is the dark theme's #cdc6bb rather than pure white: 12.39:1 on black,
   * comfortably past the 4.5:1 AA floor, and it keeps the two dark themes
   * consistent so only the ground changes. Pure white measures 21:1 but haloes
   * badly on OLED in the dark, which is exactly when this theme gets used.
   */
  black: { body: { background: '#000000 !important', color: '#cdc6bb !important' } },
};

// #1303: Japanese and Traditional Chinese books progress right-to-left, which
// the EPUB declares as `page-progression-direction="rtl"` on <spine>. epub.js
// surfaces it as `metadata.direction` and uses it for layout, but `next()` and
// `prev()` always mean spine-FORWARD and spine-BACKWARD regardless — so it is
// the reader's job to decide which side of the screen each one belongs on. For
// an RTL book forward runs leftward, so the two zones swap. `packaging` is the
// current field; `package` is its deprecated alias, kept as a fallback because
// the classic reader still reads that one.
function isRtlBook(book: any): boolean {
  try {
    const metadata = book?.packaging?.metadata || book?.package?.metadata;
    return metadata?.direction === 'rtl';
  } catch {
    return false;
  }
}

/*
 * Fullscreen, with the vendor fallback that still matters and the feature test
 * that matters more.
 *
 * Safari only gained unprefixed Element.requestFullscreen in 16.4, so the webkit
 * spelling is still load-bearing for this project — the household reads on
 * Safari daily, and an unprefixed-only call would silently do nothing there.
 * moz/ms are not included: Firefox and Edge have shipped the standard names for
 * years, and the classic reader's copies of them are dead weight.
 *
 * The test is the important half. iOS Safari on iPhone has NO element
 * fullscreen at all (only video), so the control is hidden there rather than
 * rendered as a button that does nothing.
 */
interface FsDoc extends Document {
  webkitFullscreenEnabled?: boolean;
  webkitFullscreenElement?: Element | null;
  webkitExitFullscreen?: () => void;
}
interface FsElement extends HTMLElement {
  webkitRequestFullscreen?: () => void;
}

function fullscreenSupported(): boolean {
  const d = document as FsDoc;
  return !!(d.fullscreenEnabled || d.webkitFullscreenEnabled);
}
function fullscreenElement(): Element | null {
  const d = document as FsDoc;
  return d.fullscreenElement ?? d.webkitFullscreenElement ?? null;
}

const FONT_MIN = 75;
const FONT_MAX = 200;
// #1318: how many times a failed position save is re-sent before the reader is
// told. Three attempts over ~14s covers the SQLite contention window that causes
// these; past that it is not transient and silence would be the wrong answer.
const MAX_SAVE_RETRIES = 3;
const LS_THEME = 'cwng.reader.theme';
const LS_FONT = 'cwng.reader.font';

const THEME_TO_READER: Record<ReaderSettings['theme'], ReaderTheme> = {
  lightTheme: 'light', sepiaTheme: 'sepia', darkTheme: 'dark', blackTheme: 'black',
};
const READER_TO_THEME: Record<ReaderTheme, ReaderSettings['theme']> = {
  light: 'lightTheme', sepia: 'sepiaTheme', dark: 'darkTheme', black: 'blackTheme',
};

const BUNDLED_FONT_FACE_CSS = bundledFontFaceCss(resourceUrl);

const showInList = (entry: HTMLElement | null) => entry?.scrollIntoView({ block: 'center' });

/** The table of contents as nested lists, so every level is reachable and a
 *  screen reader announces where each entry sits in the book's outline. */
function TocList({ items, onPick, untitled, current, starts, nested = false }: {
  items: TocItem[];
  onPick: (href: string) => void;
  untitled: string;
  /** The entry the open page belongs to. */
  current?: string;
  /** How far into the book each entry begins, once that is known. */
  starts: ChapterStart[];
  nested?: boolean;
}) {
  const begins = (item: TocItem) => {
    const start = starts.find(({ label, href }) => href === item.href && label === item.label);
    return start && `${Math.round(start.at * 100)}%`;
  };
  return (
    <ul role="list" className={nested ? styles.tocNested : undefined}>
      {items.map((item, i) => (
        <li key={`${item.href}-${i}`}>
          <button className={styles.tocItem} onClick={() => onPick(item.href)}
            aria-current={item.href === current ? 'true' : undefined}
            aria-description={begins(item)}
            ref={item.href === current ? showInList : undefined}>
            <span>{item.label || untitled}</span>
            {begins(item) && <span className={styles.tocBegins} aria-hidden="true">{begins(item)}</span>}
          </button>
          {item.subitems.length > 0 && (
            <TocList items={item.subitems} onPick={onPick} untitled={untitled} current={current} starts={starts} nested />
          )}
        </li>
      ))}
    </ul>
  );
}

function applyDocumentTheme(doc: Document, theme: ReaderTheme) {
  const bg = THEMES[theme].body.background.replace(' !important', '');
  const fg = THEMES[theme].body.color.replace(' !important', '');
  doc.documentElement.style.setProperty('background', bg, 'important');
  if (doc.body) {
    doc.body.style.setProperty('background', bg, 'important');
    doc.body.style.setProperty('color', fg, 'important');
  }
  // Colours a book chose for white paper, and a browser's own link blue, can't be read on a dark page.
  setSheet(doc, 'cwng-links', theme === 'dark' || theme === 'black'
    ? `body * { color: inherit !important; background-color: transparent !important; }
      a[href], a[href] * { color: #8fbcff !important; }` : '');
}

/** A style sheet of ours in the book's page, replaced when the settings change. */
function setSheet(doc: Document, id: string, css: string) {
  const sheet = doc.getElementById(id) ?? doc.head?.appendChild(Object.assign(doc.createElement('style'), { id }));
  if (sheet) sheet.textContent = css;
}

/*
 * Long words may be split at the end of a line, as on an e-reader; without that, justified
 * text on a phone is full of holes. :where() leaves the last word to the book's own style.
 */
const TEXT_CSS = `/* For a book that names no font; the browser's own is Times. */
  :where(html) { font-family: 'Literata', Georgia, serif; }
  /* A row that can't break, such as stars set apart with fixed spaces, ran on over the next page. */
  :where(body) { overflow-wrap: break-word; }
  :where(body) { -webkit-hyphens: auto; hyphens: auto; hyphenate-limit-chars: 6 3 3; }
  :where(h1, h2, h3, h4, h5, h6, pre, code, a[href]) { -webkit-hyphens: manual; hyphens: manual; }`;

// The book's own font isn't a font to set: 'initial' would replace the one the book names.
const BOOK_FONT = 'initial';
function chooseFont(rendition: any, family: string) {
  if (family === BOOK_FONT) rendition.themes.removeOverride('font-family');
  else rendition.themes.font(family);
}

function applyDocumentTypography(doc: Document, settings: {
  fontPct: number; fontCssFamily: string; margin: number; lineHeight: number; scrolls: boolean;
  align: ReaderSettings['align'];
}) {
  if (!doc.body) return;
  // Left is where a line starts, which in Arabic is the right. Centred lines keep their place.
  setSheet(doc, 'cwng-align', settings.align === 'book' ? ''
    : `p, li, dd, blockquote { text-align: ${settings.align === 'left' ? 'start' : 'justify'} !important; }
      center *, [align="center"], [align="center"] *, [class*="center" i], [class*="center" i] * { text-align: center !important; }`);
  if (settings.scrolls) {
    // In pages the gap between the columns is the margin. A sheet, because epub.js writes its own padding on the body.
    setSheet(doc, 'cwng-scroll', `body { padding: 24px ${settings.margin}px !important; }
      img, svg, video, table { max-width: 100% !important; }
      img { height: auto; }`);
  }
  doc.body.style.setProperty('font-size', `${settings.fontPct}%`);
  if (settings.fontCssFamily === BOOK_FONT) doc.body.style.removeProperty('font-family');
  else doc.body.style.setProperty('font-family', settings.fontCssFamily, 'important');
  doc.body.style.setProperty('line-height', String(settings.lineHeight / 100), 'important');
}

const pageColor = (theme: ReaderTheme) => THEMES[theme].body.background.split(' ')[0];

/** The panels wear the colours of the page. On a dark page a dark app theme (high contrast) stays. */
function panelPalette(theme: ReaderTheme): string | undefined {
  if (theme === 'light' || theme === 'sepia') return theme;
  return ['light', 'sepia'].includes(document.documentElement.getAttribute('data-theme') ?? '') ? 'dark' : undefined;
}

function loadTheme(): ReaderTheme {
  const v = safeLocalStorageGet(LS_THEME);
  if (v === 'light' || v === 'sepia' || v === 'dark' || v === 'black') return v;
  // First reader visit follows the already-resolved per-user app palette.
  // Thereafter the reader's explicit page-theme choice remains independent.
  const appTheme = document.documentElement.getAttribute('data-theme');
  if (appTheme === 'light') return 'light';
  if (appTheme === 'sepia') return 'sepia';
  return 'dark';
}
function loadFont(): number {
  const v = Number(safeLocalStorageGet(LS_FONT));
  return v >= FONT_MIN && v <= FONT_MAX ? v : 100;
}

function readingSourceTime(value: string | null): string | null {
  if (!value) return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return null;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium', timeStyle: 'short',
  }).format(date);
}

function readingSourcePercent(value: number): string {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value);
}

/** True when a book frame holds a non-empty text selection right now. */
function liveSelection(rendition: any): boolean {
  try {
    return (rendition?.getContents?.() || []).some((contents: any) => {
      const selection = contents?.window?.getSelection?.();
      return !!selection && !selection.isCollapsed && !!selection.toString().trim();
    });
  } catch { return false; /* a disposed frame has no selection */ }
}

function clearReaderSelection(rendition: any) {
  try {
    (rendition?.getContents?.() || []).forEach((contents: any) => contents.window?.getSelection?.()?.removeAllRanges());
  } catch { /* a disposed frame has no selection */ }
}

/** Where the choices for a selection go: under the words, or over them near the end of the screen. */
function besideWords(contents: any): CSSProperties | undefined {
  try {
    const box = contents.window.getSelection().getRangeAt(0).getBoundingClientRect();
    const frame = contents.window.frameElement.getBoundingClientRect();
    const middle = frame.left + box.left + box.width / 2;
    const under = frame.top + box.bottom + 10;
    const half = Math.min(250, window.innerWidth / 2 - 8);
    return {
      left: Math.min(Math.max(middle, half + 8), window.innerWidth - half - 8), bottom: 'auto',
      top: under + 60 < window.innerHeight ? under : Math.max(8, frame.top + box.top - 62),
    };
  } catch { return undefined; }
}

/** Nearly a screen, so that the last lines are still there to go on from. */
function scrollAPage(box: HTMLElement, way: 1 | -1) {
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  box.scrollBy({ top: way * (box.clientHeight - 64), behavior: still ? 'auto' : 'smooth' });
}

/** A word or a short phrase, rather than a passage. */
function isLookupText(text: string): boolean {
  return /\p{L}/u.test(text) && text.length <= 60 && text.trim().split(/\s+/).length <= 4;
}

function SelectionCopy({ text }: { text: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setStatus('copied');
      announce(t('Copied to clipboard.'));
    } catch {
      setStatus('failed');
    }
  };
  return (
    <>
      <button type="button" className={styles.hiliteNote} onClick={copy}>
        <Copy size={15} aria-hidden="true" focusable={false} />
        <span>{status === 'copied' ? t('Copied') : t('Copy')}</span>
      </button>
      {status === 'failed' && (
        <span className={styles.hiliteCopyError} role="alert">{t('Could not copy the selected text.')}</span>
      )}
    </>
  );
}

export function Reader({ id }: { id: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const search = useSearch();
  const lookupMode = new URLSearchParams(search).get('lookup') === '1';
  const lookupModeRef = useRef(lookupMode);
  lookupModeRef.current = lookupMode;
  const requestedSource = new URLSearchParams(search).get('source');
  // A link from a list of highlights opens the book at one of them.
  const requestedHighlight = new URLSearchParams(search).get('highlight');
  const [placesOpen, setPlacesOpen] = useState(false);
  const { data: book, isLoading, error } = useBook(id);
  const webProgressRef = useRef<number | null | undefined>(undefined);
  webProgressRef.current = book?.web_progress;
  const { data: savedBookmark, isFetched: isBookmarkFetched } = useBookmark(id, 'epub');
  const { data: settingsData, isFetched: isSettingsFetched } = useReaderSettings();
  const { data: fontCatalog, isFetched: isFontsFetched, error: fontsError } = useReaderFonts();
  const saveBookmark = useSaveBookmark(id);
  // #2750: one open per book, outside lookup mode, so reading here puts the
  // book on Currently Reading like the classic reader. A guest's 401 is ignored.
  const { mutate: recordReaderOpen } = useRecordReaderOpen(id);
  const bookLoaded = Boolean(book);
  useEffect(() => {
    if (bookLoaded && !lookupMode) recordReaderOpen('epub');
  }, [id, bookLoaded, lookupMode, recordReaderOpen]);
  const saveSettings = useSaveReaderSettings();
  const readingSources = useReadingSources(id, placesOpen);

  const viewerRef = useRef<HTMLDivElement>(null);
  const toolbarRef = useRef<HTMLElement>(null);
  const coarsePointer = useMediaQuery('(pointer: coarse)');
  const [chromeVisible, setChromeVisible] = useState(true);
  // Whether the bar was reached with Tab. :focus-visible can't tell: any key turns it on, a page turn too.
  const tabbedRef = useRef(false);
  const touchSelectionRef = useRef<TouchSelection | null>(null);
  const placesTriggerRef = useRef<HTMLButtonElement>(null);
  const tocRef = useRef<HTMLElement>(null);
  const searchRef = useRef<HTMLElement>(null);
  const placesRef = useRef<HTMLElement>(null);
  const searchFieldRef = useRef<HTMLInputElement>(null);
  const searchAbortRef = useRef<AbortController | null>(null);
  // The in-flight scan, so the next one can wait for it to finish touching the
  // book's shared spine items. See the search effect for why abort alone is not
  // enough.
  const searchRunRef = useRef<Promise<unknown> | null>(null);
  const settingsRef = useRef<HTMLDivElement>(null);
  const popRef = useRef<HTMLDivElement>(null);
  // Edit/remove popover for an existing highlight (#782). Separate from popRef
  // (the create-color popover) so each has its own focus-trap lifecycle; the two
  // are mutually exclusive — opening one closes the other.
  const hlPopRef = useRef<HTMLDivElement>(null);
  // Note composer (#325). A third overlay with its own trap, mutually exclusive
  // with the two popovers above.
  const notePopRef = useRef<HTMLDivElement>(null);
  // Highlights & notes drawer (#325) — the in-reader counterpart to the
  // standalone Highlights page, which until now you had to leave the book for.
  const annRef = useRef<HTMLElement>(null);
  const annotationDescriptionId = useId();
  const annTriggerRef = useRef<HTMLButtonElement>(null);
  // The element that goes fullscreen: the whole reader, not just the book, so
  // the top bar and page-turn zones come with it.
  const shellRef = useRef<HTMLDivElement>(null);
  const noteFieldRef = useRef<HTMLTextAreaElement>(null);
  // annotation_id -> note_text for every highlight in this book. Seeded from
  // data.json on mount so a tapped highlight can show its note without a
  // round-trip, and kept in step with every create/edit/remove.
  const notesRef = useRef<Map<string, string>>(new Map());
  // True while a composer save is waiting on the server (#2550, #2778).
  const composerSaveInFlightRef = useRef(false);
  const [composerSaving, setComposerSaving] = useState(false);
  /* public_id -> label, from the same response as the rows. An OLDER backend
   * omits the envelope entirely, which is how a client can tell; an empty map
   * then means every row is simply unlabelled rather than wrong. */
  const [devices, setDevices] = useState<Record<string, { label?: string }>>({});
  const renditionRef = useRef<any>(null);
  const bookRef = useRef<any>(null);
  const archiveRef = useRef<ArrayBuffer | null>(null);

  // Localized color names for highlight swatches + accessible labels.
  const colorLabel = (c: HiliteColor) =>
    ({ yellow: t('Yellow'), green: t('Green'), blue: t('Blue'), red: t('Red') })[c];
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const settingsSaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const settingsPendingRef = useRef<Partial<ReaderSettings>>({});
  const lastCfiRef = useRef<string | null>(null);
  const lastPercentRef = useRef<number | null>(null);
  const lastShareWithDevicesRef = useRef(true);
  const sourceModeRef = useRef<'none' | 'preview' | 'browser'>('none');
  const saveRetries = useRef(0);
  // #1318 single-flight bookkeeping: one save in flight at a time, a coalesce
  // flag for relocations that happen during it, and a latch so a persistent
  // failure is announced once rather than on every page turn.
  const saveInFlight = useRef(false);
  const saveCoalesced = useRef(false);
  const saveFailureAnnounced = useRef(false);
  // Hold the freshest saved CFI so it survives re-renders without re-running the effect.
  const [remoteResume, setRemoteResume] = useState<{ cfi: string; percentage: number } | null>(null);
  const savedCfiRef = useRef<string | null>(null);
  /*
   * True while the book sits where a JUMP put it rather than where the reader
   * read to. Going to a saved highlight is "show me that passage", not "this is
   * my place now" — but epub.js cannot tell the two apart: `display()` reports a
   * relocation exactly like a page turn does, and the handler below used to
   * persist every one of them.
   *
   * Two things went wrong because of that. The mild one: tapping a highlight to
   * re-read it moved the reader's bookmark to the highlight. The severe one:
   * the same save carries a percentage, and the server finishes a book at
   * FINISHED_PERCENT_THRESHOLD (99.0, kosync.py) — so opening a highlight in a
   * book's last pages marked the whole book FINISHED and pushed that on to Kobo
   * sync and Hardcover. Un-finishing is guarded server-side; wrongly finishing
   * was not.
   *
   * Cleared by the reader's OWN navigation, deliberately not by the next
   * `relocated` event: one `display()` can report more than once while the
   * layout settles, and a fix keyed to the first report would quietly persist
   * the second. Keying on user intent instead means the flag holds however many
   * events a jump produces, and reading on from the destination still saves --
   * because at that point the reader really is reading there.
   */
  const previewingRef = useRef(false);
  /*
   * True while the book shows its start only as a placeholder: an automatic
   * device resume is waiting for the locations index before it can jump. A
   * page turn from that placeholder is not the reader choosing the start of the
   * book (#2358) -- saving it stamped a web bookmark newer than the device sync,
   * so the synced position was never used or offered again. Page turns keep the
   * preview armed until the jump lands or is given up; any other navigation is
   * an explicit choice and wins over the pending jump.
   */
  const autoResumePendingRef = useRef(false);
  /*
   * Set when the reader works with the text on the placeholder page while that
   * jump is pending -- selecting a passage or tapping one of their highlights.
   * That is acting on this page, like the highlight choice that already wins
   * over the jump. Left armed, the late jump re-rendered the view under the
   * open popover, so the selection and its "Add note" button vanished
   * mid-gesture. The synced position becomes the "Resume at N%" offer instead.
   */
  const actedOnPlaceholderRef = useRef(false);
  // Appearance changes retain the passage explicitly chosen for a preview,
  // which may differ from the first word on its containing page.
  const previewTargetRef = useRef<string | undefined>(undefined);
  const appearanceAnchorRef = useRef<string | undefined>(undefined);
  const captureReadingAnchor = useCallback((): string | undefined => {
    if (previewingRef.current && previewTargetRef.current) return previewTargetRef.current;
    const rendition = renditionRef.current;
    return rendition?.manager?.isRendered() ? rendition.currentLocation()?.start?.cfi : undefined;
  }, []);

  // The page a jump left behind, offered until the reader has turned a few pages from the new one.
  const [backTo, setBackTo] = useState<string | null>(null);
  const turnsRef = useRef(0);
  const leaveFrom = useCallback(() => {
    const here = captureReadingAnchor();
    turnsRef.current = 0;
    if (here) setBackTo((kept) => kept ?? here);
    setChromeVisible(true);
  }, [captureReadingAnchor]);
  useEffect(() => { if (!backTo) unmarkPage(viewerRef.current, 'found'); }, [backTo]);

  const [rendered, setRendered] = useState(false);

  // A device-manager deep link can request the drawer before the loading view
  // has mounted it. Open only after the reader exists so useFocusTrap can focus
  // the close button instead of capturing a null ref and leaving focus on body.
  useEffect(() => {
    if (rendered && requestedSource) setPlacesOpen(true);
  }, [rendered, requestedSource]);
  const [renderError, setRenderError] = useState<string | null>(null);
  // #1303: true for a right-to-left book; swaps which screen side turns forward.
  const [rtl, setRtl] = useState(false);
  const [toc, setToc] = useState<TocItem[]>([]);
  // Search results are named after the first entry, at any level, that points
  // into their document; a section in its own file is otherwise a raw path.
  const tocEntries = useMemo(() => flattenToc(toc), [toc]);
  const [tocOpen, setTocOpen] = useState(false);
  const [contentsTab, setContentsTab] = useState<'contents' | 'bookmarks'>('contents');
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
  const [searchTruncated, setSearchTruncated] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searchComplete, setSearchComplete] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [annOpen, setAnnOpen] = useState(false);
  const [openingSource, setOpeningSource] = useState<string | null>(null);
  const [previewSource, setPreviewSource] = useState<ReadingSource | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);
  // Resolved once: whether this browser can do element fullscreen at all.
  const [canFullscreen] = useState(fullscreenSupported);
  // Every saved highlight for this book, kept in step locally on each write so
  // the drawer never needs a refetch to look right.
  const [annList, setAnnList] = useState<AnnRow[]>([]);
  // State of the data.json load (#2780). A failed load, one still under way and
  // a book with no highlights all leave annList empty, and only the last may
  // say "No highlights yet": someone told that may conclude theirs were lost.
  const [annLoad, setAnnLoad] = useState<'loading' | 'loaded' | 'failed'>('loading');
  // Highlights from other devices are looked up in the text after that.
  const [annPlaced, setAnnPlaced] = useState(false);
  // Set by the open-book effect once the book is ready; the drawer's retry
  // calls it. Null before then and after the book closes.
  const loadAnnotationsRef = useRef<(() => void) | null>(null);
  // Ids created in this session since the last successful load: the only rows
  // a load answer that does not list them is allowed to keep.
  const createdSinceLoadRef = useRef<Set<string>>(new Set());
  const preferredAnnotation = useRef(new Map<string, string>());
  useEffect(() => {
    setAnnList([]);
    setAnnLoad('loading'); setAnnPlaced(false);
    createdSinceLoadRef.current = new Set();
    preferredAnnotation.current.clear();
  }, [id]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const settingsOpenRef = useRef(settingsOpen);
  settingsOpenRef.current = settingsOpen;
  useEffect(() => {
    if (!settingsOpen) appearanceAnchorRef.current = undefined;
  }, [settingsOpen]);
  const [theme, setTheme] = useState<ReaderTheme>(loadTheme);
  const [fontPct, setFontPct] = useState(loadFont);
  const [fontFamily, setFontFamily] = useState<ReaderSettings['font']>('default');
  const [margin, setMargin] = useState(16);
  const [lineHeight, setLineHeight] = useState(150);
  /*
   * One column or two, persisted per user (#325).
   *
   * The value was ALREADY being stored — `spread` is part of ReaderSettings and
   * the classic reader has written it for years — but this reader hardcoded
   * epub.js's `spread: 'auto'` and never read it back. So a reader who chose
   * "One column" in the classic view had that preference silently ignored here.
   * This is less "add a control" than "stop discarding an answer we already had".
   *
   * 'nonespread' maps to epub.js 'none' (never two up); 'spread' maps to 'auto',
   * which is two-up only when the viewport is wide enough — so the setting stays
   * sane on a phone instead of forcing columns onto a 320px screen.
   */
  const [spread, setSpread] = useState<ReaderSettings['spread']>('spread');
  // The rendition's render hook is registered once per book, yet it styles
  // every section rendered after that. It reads the reader's current choices
  // through this ref: a closure kept the values from when the book opened and
  // put them back at the next chapter (#2254).
  const fontChoices: ReaderFont[] = useMemo(() => fontCatalog?.items ?? BUILTIN_READER_FONTS, [fontCatalog]);
  // Only an uploaded font needs the catalog before the first page: its
  // @font-face rule comes from there. A built-in renders without it, so a slow
  // or failing catalog request (retried with backoff, about 7s on an error)
  // must not hold the book.
  const fontsReady = isFontsFetched || BUILTIN_READER_FONTS.some(font => font.id === fontFamily);
  const fontCssFamily = readerFontFamily(fontChoices, fontFamily);
  const fontFaceCss = useMemo(() => readerFontFaceCss(fontChoices, window.location.origin), [fontChoices]);
  const appearanceRef = useRef({ theme, fontPct, fontFamily, fontCssFamily, fontFaceCss, margin, lineHeight, spread, scrolls: false, align: 'book' as ReaderSettings['align'] });
  useEffect(() => {
    if (fontCatalog && !fontCatalog.items.some(font => font.id === fontFamily)) setFontFamily('default');
  }, [fontCatalog, fontFamily]);
  const [settingsHydrated, setSettingsHydrated] = useState(false);
  const [progress, setProgress] = useState(0);
  // Unknown until the book's index is built; 0% before that would be a guess.
  const [progressKnown, setProgressKnown] = useState(false);
  const [place, setPlace] = useState<ChapterPlace | null>(null);
  const [relocations, setRelocations] = useState(0);
  const [pageRange, setPageRange] = useState<PageRange | null>(null);
  const [lineWidth, setLineWidth] = useState<ReaderSettings['lineWidth']>('comfortable');
  const [fixedLayout, setFixedLayout] = useState(false);
  const [flow, setFlow] = useState<ReaderSettings['flow']>('pages');
  const scrolls = flow === 'scroll' && !fixedLayout;
  const [align, setAlign] = useState<ReaderSettings['align']>('book');
  // epub.js's scrolling box, once it holds a book.
  const [scrollBox, setScrollBox] = useState<HTMLElement | null>(null);
  const [chapterBefore, setChapterBefore] = useState(false);
  appearanceRef.current = { theme, fontPct, fontFamily, fontCssFamily, fontFaceCss, margin, lineHeight, spread, scrolls, align };
  // 40em is 80 to 90 characters in most book fonts. It grows with the text, so
  // larger type keeps the same number of characters on a line.
  const columnWidth = lineWidth === 'full' || fixedLayout ? null
    : spread === 'nonespread' || scrolls ? Math.round(40 * 16 * fontPct / 100) + margin * 2
      : 2 * (Math.round(40 * 16 * fontPct / 100) + margin * 2 + BETWEEN_PAGES);
  // Pending text selection awaiting a highlight-color choice.
  const [pendingSel, setPendingSel] = useState<{ cfiRange: string; text: string; at?: CSSProperties } | null>(null);
  const [lookup, setLookup] = useState<{ word: string; language: string } | null>(null);
  // Existing highlight the user tapped — drives the edit/remove popover (#782).
  // `note` is the row's current note_text ('' when it has none).
  const [activeHl, setActiveHl] = useState<
    { cfiRange: string; id: string; color: string; note: string } | null>(null);
  // Open note composer (#325). 'create' writes the highlight and its note in a
  // single POST; 'edit' PATCHes note_text on a highlight that already exists.
  const [composer, setComposer] = useState<{
    /* 'standalone' is a note ABOUT the book with no passage: no CFI, no colour,
     * nothing to paint. It shares the composer because the writing experience is
     * the same; only what it commits to differs. */
    mode: 'create' | 'edit' | 'standalone';
    cfiRange: string;
    text: string;
    annotationId?: string;
    unanchored?: boolean;
    // A string, not HiliteColor: 'create' and 'standalone' seed it from the
    // four the palette offers, but 'edit' carries whatever the existing
    // highlight already is, which for an imported one can be pink or grey.
    color: string;
    note: string;
  } | null>(null);
  // The composer as last rendered, for a save that resolves after the reader
  // may have closed it or opened another (#2550).
  const composerRef = useRef(composer);
  composerRef.current = composer;

  const epubFormat = book?.formats.find((f) => f.format.toLowerCase() === 'epub');
  const epubContentUrl = epubFormat
    ? withLookupMode(getReaderContentUrl(id, epubFormat.format, epubFormat.content_url), lookupMode)
    : null;

  const openReadingSource = useCallback(async (source: ReadingSource) => {
    const archive = archiveRef.current;
    const epubBook = bookRef.current;
    const rendition = renditionRef.current;
    if (!archive || !epubBook || !rendition) {
      announce(t('The book is still opening. Try again in a moment.'), { assertive: true });
      return;
    }
    setOpeningSource(source.id);
    try {
      const hint = source.resume;
      let target: string | undefined;
      if (hint.cfi) {
        if (hint.epub_sha256) {
          const validated = await resumeForArchive({
            percentage: hint.percentage ?? 0,
            synced_at: source.observed_at ?? '',
            mode: 'automatic',
            cfi: hint.cfi,
            epub_sha256: hint.epub_sha256,
          }, archive, async cfi => epubBook.getRange(cfi));
          target = validated?.cfi;
        } else if (await epubBook.getRange(hint.cfi)) {
          // Browser CFIs are written against the EPUB currently served by this
          // book id. Still resolve the range before trusting an old bookmark.
          target = hint.cfi;
        }
      }
      if (!target && hint.href && await archiveMatchesFingerprint(
        archive, hint.epub_sha256,
      )) {
        target = hint.href;
      }
      if (!target && hint.chapter_href
          && typeof hint.chapter_progression === 'number'
          && await archiveMatchesFingerprint(archive, hint.epub_sha256)) {
        if (!epubBook.locations.length()) {
          await withResumeTimeout(() => epubBook.locations.generate(1600));
        }
        target = chapterProgressCfi(
          epubBook, hint.chapter_href, hint.chapter_progression,
        );
      }
      if (!target && typeof hint.percentage === 'number'
          && Number.isFinite(hint.percentage)) {
        if (!epubBook.locations.length()) {
          await withResumeTimeout(() => epubBook.locations.generate(1600));
        }
        target = resumeCfi(epubBook.locations, { percentage: hint.percentage });
      }
      if (!target) throw new Error('No usable reading position');
      previewingRef.current = true;
      previewTargetRef.current = target;
      await rendition.display(target);
      sourceModeRef.current = 'preview';
      setRemoteResume(null);
      setPreviewSource(source);
      setPlacesOpen(false);
      announce(t('Opened {source} at {percent}%.', {
        source: source.label,
        percent: Math.round(source.progress_percent ?? hint.percentage ?? 0),
      }));
    } catch {
      announce(t('Could not open that reading position.'), { assertive: true });
    } finally {
      setOpeningSource(null);
    }
  }, [announce, t]);

  // C10: the TOC drawer and highlight popovers are overlays — trap focus while
  // open, restore on close, Escape closes (hooks run unconditionally every render).
  /*
   * Stable close handlers, one per overlay.
   *
   * NOT a tidiness change. useFocusTrap lists `onClose` in its effect's
   * dependencies, so an inline arrow — a new function identity on every render —
   * makes the trap re-run on EVERY RENDER of this component, not just when the
   * overlay opens. Each re-run re-focuses the dialog's first focusable and the
   * cleanup restores focus to the previous element.
   *
   * The visible symptom was in the note composer, whose first focusable is the
   * Cancel button in its header: the caret would leave the textarea and land on
   * Cancel whenever anything re-rendered the reader — a saved highlight arriving,
   * an annotation refresh, a keystroke in the controlled field. Measured as
   *     focusin TEXTAREA[Note] -> focusout TEXTAREA[Note] -> focusin BUTTON[Cancel]
   * It read as intermittent because it depended on whether a re-render happened
   * to follow the open.
   *
   * All six overlays had it; only the composer had a first focusable destructive
   * enough for anyone to notice.
   */
  const closeToc = useCallback(() => setTocOpen(false), []);
  const closeSettings = useCallback(() => setSettingsOpen(false), []);
  const closePendingSel = useCallback(() => {
    if (touchSelectionRef.current) {
      clearReaderSelection(renditionRef.current);
      touchSelectionRef.current = null;
    }
    setPendingSel(null);
  }, []);
  // What a finger picked stays marked while there is something to do with it.
  const picked = !!pendingSel || composer?.mode === 'create';
  useEffect(() => { if (!picked) unmarkPage(viewerRef.current, 'picked'); }, [picked]);
  useEffect(() => {
    setChromeVisible(true);
    if (!coarsePointer && touchSelectionRef.current) closePendingSel();
  }, [id, coarsePointer, closePendingSel]);
  const closeLookup = useCallback(() => setLookup(null), []);
  const lookUpSelection = () => {
    if (!pendingSel) return;
    const metadata = bookRef.current?.packaging?.metadata || bookRef.current?.package?.metadata;
    setLookup({ word: pendingSel.text, language: metadata?.language || '' });
    closePendingSel();
  };
  const closeActiveHl = useCallback(() => setActiveHl(null), []);
  const closeComposer = useCallback(() => setComposer(null), []);
  const closeAnnDrawer = useCallback(() => setAnnOpen(false), []);
  const closePlaces = useCallback(() => {
    setPlacesOpen(false);
    // Deep links have no clicked trigger for the trap to remember.
    requestAnimationFrame(() => placesTriggerRef.current?.focus());
  }, []);
  const closeSearch = useCallback(() => {
    searchAbortRef.current?.abort();
    searchAbortRef.current = null;
    setSearching(false);
    setSearchOpen(false);
  }, []);

  useFocusTrap(tocRef, { onClose: closeToc, active: tocOpen });
  useFocusTrap(settingsRef, { onClose: closeSettings, active: settingsOpen });
  useFocusTrap(popRef, { onClose: closePendingSel, active: !!pendingSel });
  useFocusTrap(hlPopRef, { onClose: closeActiveHl, active: !!activeHl });
  useFocusTrap(notePopRef, { onClose: closeComposer, active: !!composer });
  useFocusTrap(annRef, { onClose: closeAnnDrawer, active: annOpen });
  useFocusTrap(placesRef, { onClose: closePlaces, active: placesOpen });
  useFocusTrap(searchRef, { onClose: closeSearch, active: searchOpen });

  // Declared after the trap registration: the trap first establishes the
  // drawer boundary, then this puts the caret where a search starts.
  useEffect(() => {
    if (searchOpen) searchFieldRef.current?.focus();
  }, [searchOpen]);

  /*
   * Land the caret in the note field when the composer opens, so a phone user
   * can type immediately instead of hunting for the textarea.
   *
   * Declared AFTER useFocusTrap(notePopRef, …) on purpose, and it has to stay
   * there: React runs effects in declaration order, and the trap focuses the
   * dialog's first focusable — which is the Cancel button in the header, since
   * in create mode the colour swatches also precede the field. Running after it
   * is what puts the caret in the right place.
   *
   * A callback ref cannot do this job: refs attach BEFORE any effect runs, so
   * the trap would simply overwrite it. Verified by a focus trace when it was
   * briefly written that way.
   *
   * The dependency list is the composer's identity rather than the object, so
   * closing (all three become undefined) and reopening on the same highlight
   * still re-runs this.
   */
  useEffect(() => {
    if (!composer) return;
    const field = noteFieldRef.current;
    if (!field) return;
    field.focus();
    field.setSelectionRange(field.value.length, field.value.length);
  }, [composer?.mode, composer?.annotationId, composer?.cfiRange]); // eslint-disable-line react-hooks/exhaustive-deps

  // Search only after typing settles. Every replacement, close and unmount
  // aborts the scan so an obsolete full-book walk cannot compete with the next.
  useEffect(() => {
    searchAbortRef.current?.abort();
    searchAbortRef.current = null;

    const query = searchQuery.trim();
    if (!searchOpen || query.length < MIN_QUERY_LENGTH) {
      setSearching(false);
      setSearchHits([]);
      setSearchTruncated(false);
      setSearchComplete(false);
      setSearchError(null);
      return;
    }

    setSearching(true);
    setSearchHits([]);
    setSearchTruncated(false);
    setSearchComplete(false);
    setSearchError(null);

    const timer = window.setTimeout(() => {
      const epubBook = bookRef.current;
      if (!epubBook) {
        setSearching(false);
        setSearchError(t('Could not search this book.'));
        return;
      }
      const controller = new AbortController();
      searchAbortRef.current = controller;
      /*
       * Wait for the previous scan to actually STOP before starting this one.
       *
       * Aborting is not stopping. The signal is only checked between sections,
       * so an aborted scan is still inside `section.load()`/`search()` and will
       * still run its `finally` -> `section.unload()`. Spine items belong to the
       * Book and are shared, not copied per scan, so that late unload can clear
       * the very document this scan is reading. searchBook treats the resulting
       * throw as one unreadable chapter and continues, which means the failure
       * is SILENTLY MISSING MATCHES -- the one failure a search must not have.
       *
       * Serialising costs one section's latency on a query the reader has
       * already stopped typing, and buys a correct result set.
       */
      const prior = searchRunRef.current;
      const run = (async () => {
        if (prior) await prior.catch(() => undefined);
        if (controller.signal.aborted) return;
        return searchBook(epubBook, query, {
          signal: controller.signal,
          chapters: { entries: tocEntries, rangeOf: (cfi, doc) => new EpubCFI(cfi).toRange(doc) },
        });
      })();
      searchRunRef.current = run;
      void run.then((outcome) => {
        if (controller.signal.aborted || !outcome) return;
        setSearchHits(outcome.hits);
        setSearchTruncated(outcome.truncated);
        setSearchComplete(true);
        setSearching(false);
      }).catch(() => {
        if (controller.signal.aborted) return;
        setSearchError(t('Could not search this book.'));
        setSearchComplete(true);
        setSearching(false);
      });
    }, 300);

    return () => {
      window.clearTimeout(timer);
      searchAbortRef.current?.abort();
      searchAbortRef.current = null;
    };
  }, [searchOpen, searchQuery, tocEntries, t]);

  useEffect(() => () => searchAbortRef.current?.abort(), []);

  // Open the edit/remove popover for a highlight the reader was tapped on (#782).
  // Closes the create-color popover so the two never show at once.
  const openHighlightEditor = useCallback((cfiRange: string, annotationId: string, color: string) => {
    if (autoResumePendingRef.current) actedOnPlaceholderRef.current = true;
    setPendingSel(null);
    setComposer(null);
    setActiveHl({ cfiRange, id: annotationId, color, note: notesRef.current.get(annotationId) || '' });
  }, []);

  // Paint a highlight onto the live rendition (epub.js annotations API). The
  // data param stashes the server annotation id + color so the click callback
  // knows which row it represents; a real click callback (3rd arg) + 'cwng-hl'
  // className (4th arg) make tapping the highlight open the editor (#782).
  //
  // A highlight carrying a note is drawn with a dashed outline as well as the
  // fill (#325). epub.js paints into a parent-document SVG layer beside the
  // book iframe. Pass the distinction as SVG attributes through its paint API.
  // It is a shape difference, not a hue one, so it survives
  // SC 1.4.1 and reads on the light, sepia and dark page themes alike.
  const paintHighlight = useCallback((
    cfiRange: string, color: string, annotationId: string, hasNote = false,
  ) => {
    const fill = HILITE_FILL[color] || UNKNOWN_FILL;
    try {
      // epub.js keys paint by CFI, not our annotation ID. Replacing a paint
      // must remove its old SVG/listeners before registering the new owner.
      renditionRef.current?.annotations?.remove(cfiRange, 'highlight');
      renditionRef.current?.annotations?.highlight(
        cfiRange,
        { id: annotationId, color, hasNote },
        () => openHighlightEditor(cfiRange, annotationId, color),
        // ONE token only: epub.js does classList.add(className), which throws
        // InvalidCharacterError on a space-separated list and then paints nothing.
        hasNote ? 'cwng-hl-noted' : 'cwng-hl',
        hasNote
          ? {
            fill, 'fill-opacity': '0.35', stroke: fill, 'stroke-width': '1.5',
            'stroke-dasharray': '3 2', 'stroke-opacity': '0.95',
          }
          : { fill, 'fill-opacity': '0.35' },
      );
    } catch { /* epub.js throws on a stale/foreign CFI — ignore */ }
  }, [openHighlightEditor]);

  useEffect(() => {
    const rendition = renditionRef.current;
    const paints = new Map<string, AnnRow>();
    for (const row of annList) {
      if (row.cfi_range && (!paints.has(row.cfi_range)
        || preferredAnnotation.current.get(row.cfi_range) === row.annotation_id)) {
        paints.set(row.cfi_range, row);
      }
    }
    paints.forEach((row) => paintHighlight(
      row.cfi_range!, row.highlight_color ?? '', row.annotation_id, !!row.note_text?.trim(),
    ));
    return () => {
      paints.forEach((row) => {
        try { rendition?.annotations?.remove(row.cfi_range, 'highlight'); } catch { /* disposed */ }
      });
    };
  }, [annList, paintHighlight]);

  // epub.js keys an annotation by (cfiRange + type), so changing how one is
  // drawn means removing the old paint and re-adding it.
  const repaintHighlight = useCallback((
    cfiRange: string, color: string, annotationId: string, hasNote: boolean,
  ) => {
    if (!cfiRange) return; // Unresolved and standalone rows can still be edited.
    try { renditionRef.current?.annotations?.remove(cfiRange, 'highlight'); } catch { /* noop */ }
    paintHighlight(cfiRange, color, annotationId, hasNote);
  }, [paintHighlight]);

  // Create a highlight from the pending selection, persist it, paint it. The
  // create endpoint returns the new annotation row (incl. its id) — capture it
  // so the just-created highlight is immediately removable (#782).
  // Write a new highlight (optionally carrying a note) and paint it. Takes the
  // selection explicitly rather than reading `pendingSel`, because the note
  // composer clears that state before it saves. Resolves false when the server
  // refused the write; the caller tells the reader and keeps what they need to
  // retry (#2550), so the text selection is only cleared after a stored write.
  const persistHighlight = useCallback(async (
    cfiRange: string, text: string, color: string, note: string,
  ): Promise<boolean> => {
    try {
      // The create route answers with the stored row (`_data_json_row`), so the
      // listed row is built from what the SERVER recorded, falling back to what
      // we sent only where a field is absent. Two reasons. It keeps `source`
      // (and later the device fields) from being a client-side constant that
      // has to match the backend byte-for-byte to stay true. And it degrades
      // the safe way: absent-or-correct, never confidently wrong — so the
      // drawer cannot disagree with the Highlights page about a row both just
      // read from the same write.
      const created = await apiPost<Partial<AnnRow>>(`/annotations/${id}`, {
        cfi_range: cfiRange, highlighted_text: text, highlight_color: color,
        ...(note ? { note_text: note } : {}),
      });
      const newId = created?.annotation_id ?? '';
      if (note && newId) notesRef.current.set(newId, note);
      // A highlights load that answered after this save may already list
      // the row (#2780 retry), so replace by id rather than append twice.
      if (newId) createdSinceLoadRef.current.add(newId);
      setAnnList((rows) => [...rows.filter((r) => !newId || r.annotation_id !== newId), {
        annotation_id: newId,
        cfi_range: created?.cfi_range ?? cfiRange,
        highlighted_text: created?.highlighted_text ?? text,
        note_text: created?.note_text ?? (note || null),
        highlight_color: created?.highlight_color ?? color,
        source: created?.source ?? 'webreader',
        // Prefer what the server stored. A selection-made highlight is 'cfi';
        // taking the response rather than assuming keeps this row identical to
        // the one a reload would fetch.
        position_type: created?.position_type ?? 'cfi',
      }]);
      paintHighlight(cfiRange, color, newId, !!note);
    } catch {
      return false;
    }
    clearReaderSelection(renditionRef.current);
    touchSelectionRef.current = null;
    return true;
  }, [id, paintHighlight]);

  const offline = useOffline();
  const notSaved = useCallback((message: string) => announce(
    offline ? t('Highlights and bookmarks need a connection to your library.') : message,
    { assertive: true, show: true }), [announce, offline, t]);

  // One-tap colour highlight. On a refused write the selection and its colour
  // choices come back, so another tap retries the same highlight.
  const createHighlight = useCallback(async (color: string) => {
    const sel = pendingSel;
    if (!sel) return;
    setPendingSel(null);
    if (!await persistHighlight(sel.cfiRange, sel.text, color, '')) {
      setPendingSel((cur) => cur ?? sel);
      notSaved(t('Could not save that highlight.'));
    }
  }, [pendingSel, persistHighlight, notSaved, t]);

  // "Add note" on a fresh selection — hand the selection to the composer, which
  // creates the highlight and its note together on save.
  const startNoteForSelection = useCallback(() => {
    const sel = pendingSel;
    if (!sel) return;
    setPendingSel(null);
    setComposer({ mode: 'create', cfiRange: sel.cfiRange, text: sel.text, color: 'yellow', note: '' });
  }, [pendingSel]);

  /* Start a note that is not attached to anything. Opened from the drawer,
   * because that is where a reader's notes already live — asking them to select
   * text first would defeat the point. */
  const startStandaloneNote = useCallback(() => {
    setPendingSel(null);
    setActiveHl(null);
    setAnnOpen(false);
    setComposer({ mode: 'standalone', cfiRange: '', text: '', color: 'yellow', note: '' });
  }, []);

  // Editing does not require a resolved location or an event from the book
  // iframe. Keep the painted text transparent to native text selection.
  const editAnnotation = useCallback((row: AnnRow) => {
    // The drawer row unmounts; give the next focus trap a persistent return target.
    annTriggerRef.current?.focus();
    setAnnOpen(false);
    setPendingSel(null);
    setActiveHl(null);
    setComposer(null);
    if (row.position_type === 'unanchored') {
      setComposer({ mode: 'edit', unanchored: true, annotationId: row.annotation_id,
        cfiRange: '', text: '', color: row.highlight_color ?? '', note: row.note_text ?? '' });
    } else {
      setActiveHl({ cfiRange: row.cfi_range ?? '', id: row.annotation_id,
        color: row.highlight_color ?? '', note: row.note_text ?? '' });
    }
  }, []);

  // "Note" on an existing highlight — prefill from what we already hold.
  const startNoteForHighlight = useCallback(() => {
    const hl = activeHl;
    if (!hl) return;
    setActiveHl(null);
    setComposer({
      mode: 'edit', cfiRange: hl.cfiRange, text: '', annotationId: hl.id,
      // Carry the highlight's own colour through verbatim, even when it is one
      // the create palette does not offer (a Kobo pink or grey). Coercing it to
      // yellow here repainted an imported highlight yellow the moment its owner
      // opened the note composer. No swatch shows as pressed for such a colour,
      // which is correct — it is not one of the four on offer.
      color: hl.color,
      note: hl.note,
    });
  }, [activeHl]);

  // Single write of record for the composer, so Save and Remove note cannot
  // drift apart. Create mode POSTs highlight+note together; edit mode PATCHes
  // note_text (an empty string clears it), or DELETEs an unanchored row whose
  // note is removed; standalone POSTs an unanchored note.
  //
  // The composer stays open until the server has the change, so a failed save
  // keeps the typed note (and, for a create, the selection) for a retry that
  // sends the same request (#2550 create, #2778 edit, removal, standalone).
  // While a save is in flight a second press is ignored: a repeated create
  // would store the same note twice.
  const commitNote = useCallback(async (
    c: NonNullable<typeof composer>, rawNote: string,
  ) => {
    const note = rawNote.trim();
    // An empty standalone note is nothing at all: the backend rejects it, and
    // silently discarding is kinder than an error for a field the reader
    // simply left blank. An edit with no row id has nothing to write to.
    if ((c.mode === 'standalone' && !note) || (c.mode === 'edit' && !c.annotationId)) {
      setComposer(null);
      return;
    }
    if (composerSaveInFlightRef.current) return;
    composerSaveInFlightRef.current = true;
    setComposerSaving(true);
    // What to announce once the server has the change; null when it refused.
    let saved: string | null = null;
    try {
      if (c.mode === 'create') {
        if (await persistHighlight(c.cfiRange, c.text, c.color, note)) {
          saved = note ? t('Note saved') : t('Highlight saved');
        }
      } else if (c.mode === 'standalone') {
        const created = await apiPost<Partial<AnnRow>>(`/annotations/${id}`, {
          position_type: 'unanchored', note_text: note,
        });
        if (created?.annotation_id) createdSinceLoadRef.current.add(created.annotation_id);
        setAnnList((rows) => [...rows.filter((r) => !created?.annotation_id
          || r.annotation_id !== created.annotation_id), {
          annotation_id: created?.annotation_id ?? '',
          cfi_range: null,
          highlighted_text: null,
          note_text: created?.note_text ?? note,
          highlight_color: null,
          source: created?.source ?? 'webreader',
          position_type: created?.position_type ?? 'unanchored',
        }]);
        saved = t('Note saved');
      } else if (c.unanchored && !note) {
        // An unanchored row has no passage to retain after its note is removed.
        const annotationId = c.annotationId!;
        await apiDelete(`/annotations/${id}/${annotationId}`);
        notesRef.current.delete(annotationId);
        setAnnList((rows) => rows.filter((row) => row.annotation_id !== annotationId));
        saved = t('Note removed');
      } else {
        const annotationId = c.annotationId!;
        await apiPatch(`/annotations/${id}/${annotationId}`, { note_text: note });
        if (note) notesRef.current.set(annotationId, note);
        else notesRef.current.delete(annotationId);
        setAnnList((rows) => rows.map((r) =>
          r.annotation_id === annotationId ? { ...r, note_text: note || null } : r));
        repaintHighlight(c.cfiRange, c.color, annotationId, !!note);
        saved = note ? t('Note saved') : t('Note removed');
      }
    } catch {
      saved = null;
    } finally {
      composerSaveInFlightRef.current = false;
      setComposerSaving(false);
    }
    if (saved === null) {
      announce(t('Could not save that note.'), { assertive: true });
      return;
    }
    // Close only the composer that made this save: the reader may have
    // cancelled it and opened another while the request was in flight. Typing
    // and colour changes are locked while saving, so it is still this object.
    if (composerRef.current !== c) return;
    setComposer(null);
    announce(saved);
  }, [id, persistHighlight, repaintHighlight, announce, t]);

  /*
   * Jump the book to a saved highlight.
   *
   * Only web-origin rows are guaranteed a portable CFI. Device rows carry
   * Kobo-native anchors and get a CFI derived server-side only when the kepub is
   * on disk, and a re-generated kepub can shift the KoboSpan ids those were
   * computed from — so a stale or absent CFI is expected here, not exceptional.
   * epub.js throws on one; the row stays listed and readable either way, which
   * is better than hiding a highlight because we cannot navigate to it.
   */
  const goToAnnotation = useCallback((row: AnnRow) => {
    if (!row.cfi_range) return;
    // Two devices can highlight the same passage. Their rows remain separate;
    // the drawer entry the user chose owns the shared overlay's edit action.
    preferredAnnotation.current.set(row.cfi_range, row.annotation_id);
    paintHighlight(row.cfi_range, row.highlight_color ?? '', row.annotation_id, !!row.note_text?.trim());
    setAnnOpen(false);
    leaveFrom();
    setPreviewSource(null);
    // Set BEFORE display(): epub.js can report the relocation synchronously, so
    // arming the flag afterwards would arm it too late to suppress anything.
    previewingRef.current = true;
    previewTargetRef.current = row.cfi_range;
    try {
      Promise.resolve(renditionRef.current?.display(row.cfi_range)).catch(() => {
        // The jump never happened, so the book is still where the reader left
        // it. Disarm, or the next real page turn would be swallowed as if it
        // were part of a preview.
        previewingRef.current = false;
        announce(t('Could not open that highlight.'));
      });
    } catch {
      previewingRef.current = false;
      announce(t('Could not open that highlight.'));
    }
  }, [announce, t, paintHighlight]);

  // Once, when the book is open and its highlights have their places.
  const highlightOpenedRef = useRef(false);
  useEffect(() => {
    if (!requestedHighlight || !rendered || !annPlaced || highlightOpenedRef.current) return;
    highlightOpenedRef.current = true;
    const row = annList.find((entry) => entry.annotation_id === requestedHighlight);
    if (row?.cfi_range) {
      // The place they had reached is offered instead of jumped to.
      if (autoResumePendingRef.current) actedOnPlaceholderRef.current = true;
      goToAnnotation(row);
    } else setAnnOpen(true);
  }, [requestedHighlight, rendered, annPlaced, annList, goToAnnotation]);

  // Where a highlight was made, when that wasn't here.
  const madeOn = (row: AnnRow): string => {
    if (row.source === 'webreader') return '';
    return (row.origin_device_id && devices[row.origin_device_id]?.label)
      || (row.source ? annotationSourceLabel(row.source, t) : '');
  };
  const activeRow = activeHl && annList.find((row) => row.annotation_id === activeHl.id);
  const activeMadeOn = activeRow ? madeOn(activeRow) : '';

  const goToSearchResult = useCallback((cfi: string) => {
    closeSearch();
    leaveFrom();
    setPreviewSource(null);
    /*
     * A search hit is a preview, exactly like a highlight jump, and arms the
     * same flag -- see previewingRef.
     *
     * This is the composition that does NOT come for free. The two changes
     * merged with no conflict: the preview flag landed on `goToAnnotation`, and
     * search arrived as its own `display()` caller that the flag had never heard
     * of. Nothing was overwritten and nothing was reported, so search would have
     * shipped the same defect the flag exists to prevent -- looking up a word
     * near the end of a book would move the reader's place there and, past 99%,
     * mark the book finished.
     */
    previewingRef.current = true;
    previewTargetRef.current = cfi;
    try {
      Promise.resolve(renditionRef.current?.display(cfi)).then(() => {
        markPage(renditionRef.current?.getRange(cfi) ?? null, 'found');
      }).catch(() => {
        previewingRef.current = false;
        announce(t('Could not open that search result.'));
      });
    } catch {
      previewingRef.current = false;
      announce(t('Could not open that search result.'));
    }
  }, [announce, closeSearch, leaveFrom, t]);

  // A guest has no account to keep bookmarks in.
  const me = useMe().data;
  const canBookmark = !!me && !me.role?.anonymous;
  const { data: savedBookmarks, isError: bookmarksFailed } = usePageBookmarks(id, canBookmark);
  const pageBookmarks = useMemo(() => inReadingOrder(savedBookmarks ?? []), [savedBookmarks]);
  const bookmarksHere = useMemo(() => bookmarksOnPage(pageBookmarks, pageRange), [pageBookmarks, pageRange]);
  const addBookmark = useAddPageBookmark(id);
  const removeBookmarks = useRemovePageBookmarks(id);
  const bookmarkBusy = addBookmark.isPending || removeBookmarks.isPending;

  const removeBookmarkRows = (rows: PageBookmark[]) => removeBookmarks.mutate(rows.map((row) => row.id), {
    onSuccess: () => announce(t('Bookmark removed')),
    onError: () => notSaved(t('Could not remove the bookmark.')),
  });

  const toggleBookmark = () => {
    if (!pageRange || bookmarkBusy) return;
    if (bookmarksHere.length) {
      removeBookmarkRows(bookmarksHere);
      return;
    }
    const rendition = renditionRef.current;
    const locations = bookRef.current?.locations;
    let excerpt = '';
    try {
      excerpt = pageExcerpt(rendition?.getRange?.(pageRange.start), rendition?.getRange?.(pageRange.end));
    } catch { /* the words are only for the list */ }
    addBookmark.mutate({
      cfi: pageRange.start,
      chapter: place?.title ?? '',
      excerpt,
      percentage: locations?.length() ? locations.percentageFromCfi(pageRange.start) * 100 : null,
    }, {
      onSuccess: () => announce(t('Bookmark added')),
      onError: () => notSaved(t('Could not save the bookmark.')),
    });
  };

  // Like a highlight, a bookmark is a look: the reading place moves on the next
  // page turn, not on the jump. See previewingRef.
  const goToBookmark = (row: PageBookmark) => {
    setTocOpen(false);
    leaveFrom();
    setPreviewSource(null);
    previewingRef.current = true;
    previewTargetRef.current = row.cfi;
    const failed = () => {
      previewingRef.current = false;
      announce(t('Could not open that bookmark.'));
    };
    try {
      Promise.resolve(renditionRef.current?.display(row.cfi)).catch(failed);
    } catch {
      failed();
    }
  };

  // Letting go of the slider is a look too, with the way back on the page.
  const goToPart = (at: number) => {
    const cfi = bookRef.current?.locations?.cfiFromPercentage(at);
    if (!cfi) return;
    leaveFrom();
    setPreviewSource(null);
    previewingRef.current = true;
    previewTargetRef.current = cfi;
    Promise.resolve(renditionRef.current?.display(cfi)).catch(() => { previewingRef.current = false; });
  };
  const startsRef = useRef<Promise<ChapterStart[]> | null>(null);
  const chapters = () => (startsRef.current ??= chapterStarts(bookRef.current, tocEntries));
  const [starts, setStarts] = useState<ChapterStart[]>([]);
  useEffect(() => {
    if ((tocOpen || annOpen) && progressKnown && tocEntries.length) void chapters().then(setStarts);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tocOpen, annOpen, progressKnown, tocEntries]);
  /** The highlights in the order of the book, each with the chapter it is in; what has no place comes last. */
  const annRows = useMemo(() => {
    const locations = bookRef.current?.locations;
    const rows = annList.map((row) => {
      const at = starts.length && row.cfi_range ? locations.percentageFromCfi(row.cfi_range) : null;
      return { row, at: at as number | null, chapter: at === null ? '' : chapterAt(starts, at) };
    });
    // The rest have no place in the book. One the reader was sent here for goes on top.
    const order = ({ row, at }: (typeof rows)[number]) =>
      row.annotation_id === requestedHighlight && !row.cfi_range ? -1 : at ?? 2;
    return rows.sort((a, b) => order(a) - order(b));
  }, [annList, starts, requestedHighlight]);

  const toggleFullscreen = useCallback(() => {
    const d = document as FsDoc;
    if (fullscreenElement()) {
      (d.exitFullscreen ? d.exitFullscreen() : d.webkitExitFullscreen?.());
      return;
    }
    const el = shellRef.current as FsElement | null;
    if (!el) return;
    // Rejected promises are normal here (a user gesture requirement, or an
    // embedder policy); the button simply does nothing rather than throwing.
    try {
      const req = el.requestFullscreen?.bind(el) || el.webkitRequestFullscreen?.bind(el);
      const r = req?.();
      if (r && typeof (r as Promise<void>).catch === 'function') (r as Promise<void>).catch(() => {});
    } catch { /* unsupported or refused — leave the reader as it is */ }
  }, []);

  // The browser owns this state: Escape and the system chrome can leave
  // fullscreen without touching our button, so follow the event rather than
  // assuming our own toggle is the only way out.
  useEffect(() => {
    const sync = () => setIsFullscreen(!!fullscreenElement());
    document.addEventListener('fullscreenchange', sync);
    document.addEventListener('webkitfullscreenchange', sync);
    sync();
    return () => {
      document.removeEventListener('fullscreenchange', sync);
      document.removeEventListener('webkitfullscreenchange', sync);
    };
  }, []);

  const saveNote = useCallback(() => {
    if (composer) void commitNote(composer, composer.note);
  }, [composer, commitNote]);

  const removeNote = useCallback(() => {
    if (composer) void commitNote(composer, '');
  }, [composer, commitNote]);

  // Remove or recolour the tapped highlight (#782). The popover closes while
  // the request is out; a refusal reopens it on the same highlight and tells
  // the reader, so another tap retries the same request (#2779). The paint is
  // only changed once the server has the change, so it keeps matching the
  // server either way. A reader who has since opened another highlight keeps
  // that one: the failure is announced, but their popover is not replaced.
  const reopenRefusedHighlight = useCallback((hl: NonNullable<typeof activeHl>) => {
    setActiveHl((cur) => cur ?? hl);
    notSaved(t('Could not save that highlight.'));
  }, [notSaved, t]);

  const removeHighlight = useCallback(async () => {
    const hl = activeHl;
    if (!hl) return;
    setActiveHl(null);
    try {
      await apiDelete(`/annotations/${id}/${hl.id}`);
    } catch {
      reopenRefusedHighlight(hl);
      return;
    }
    notesRef.current.delete(hl.id);
    setAnnList((rows) => rows.filter((r) => r.annotation_id !== hl.id));
    try { renditionRef.current?.annotations?.remove(hl.cfiRange, 'highlight'); } catch { /* noop */ }
  }, [activeHl, id, reopenRefusedHighlight]);

  // PATCH supports highlight_color. epub.js keys an annotation by (cfiRange +
  // type), so a new colour is applied by removing the old paint and re-adding
  // it with the new fill.
  const recolorHighlight = useCallback(async (color: string) => {
    const hl = activeHl;
    if (!hl) return;
    setActiveHl(null);
    if (hl.color === color) return;
    try {
      await apiPatch(`/annotations/${id}/${hl.id}`, { highlight_color: color });
    } catch {
      reopenRefusedHighlight(hl);
      return;
    }
    setAnnList((rows) => rows.map((r) =>
      r.annotation_id === hl.id ? { ...r, highlight_color: color } : r));
    // Recolouring must not silently drop the note marker.
    repaintHighlight(hl.cfiRange, color, hl.id, !!notesRef.current.get(hl.id));
  }, [activeHl, id, repaintHighlight, reopenRefusedHighlight]);

  useEffect(() => {
    savedCfiRef.current = savedBookmark?.bookmark ?? savedCfiRef.current;
  }, [savedBookmark]);

  useEffect(() => {
    // Wait for the query to settle, not for it to succeed. A guest has no
    // server-side reader settings — /api/v1/reader/settings answers 401 for an
    // anonymous user by design — so gating hydration on a payload left the
    // guest's reader waiting forever behind the render guard below (#1074).
    // Settled-with-nothing is a real answer: boot on the defaults already in
    // state, which is what the guest reader is supposed to use.
    if (!isSettingsFetched) return;
    const settings = settingsData?.reader;
    if (settings) {
      setTheme(THEME_TO_READER[settings.theme]);
      setFontPct(settings.fontSize);
      setFontFamily(settings.font);
      setMargin(settings.margin);
      setLineHeight(settings.lineHeight);
      if (settings.spread) setSpread(settings.spread);
      if (settings.lineWidth) setLineWidth(settings.lineWidth);
      if (settings.flow) setFlow(settings.flow);
      if (settings.align) setAlign(settings.align);
    }
    // Start epub.js only on the next render, after this server snapshot has
    // become the state captured by the rendition callbacks.
    setSettingsHydrated(true);
  }, [settingsData, isSettingsFetched]);

  // The phone's own bars above and below the book.
  const showsBook = settingsHydrated && !!epubFormat;
  useEffect(() => {
    if (showsBook) setPageColor(pageColor(theme));
  }, [showsBook, theme]);
  useEffect(() => () => setPageColor(null), []);

  const persistSetting = useCallback(<K extends keyof ReaderSettings>(key: K, value: ReaderSettings[K]) => {
    settingsPendingRef.current = { ...settingsPendingRef.current, [key]: value };
    if (settingsSaveTimer.current) clearTimeout(settingsSaveTimer.current);
    settingsSaveTimer.current = setTimeout(() => {
      const patch = settingsPendingRef.current;
      settingsPendingRef.current = {};
      settingsSaveTimer.current = null;
      saveSettings.mutate(patch, {
        onSuccess: () => announce(t('Reader settings saved.')),
        onError: () => announce(t('Could not save reader settings.'), { assertive: true }),
      });
    }, 300);
  }, [saveSettings, announce, t]);

  // #1318: saving the position is SINGLE-FLIGHT, and every send reads the refs
  // at the moment it goes out.
  //
  // The route now reports a write that did not land, which makes re-sending
  // worthwhile — SQLite contention is exactly what a second attempt clears. But
  // this route is replace-on-write and its CFI has no ordering or compare-and-set
  // protection, so two saves in flight at once can land in the wrong order and
  // move the reader BACKWARDS. That is reachable without any retry (the 800ms
  // debounce only cancels a save that has not started yet) and a retry would
  // make it commonplace: under a lock held near SQLite's 30s busy timeout, a
  // reader turning pages would pile up dozens of waiting writes.
  //
  // So at most one request exists at a time. A relocation during a send does not
  // queue a second request; it just updates the refs, and the coalesced follow-up
  // that runs on settle picks up wherever the reader has got to by then. One
  // request, always carrying the newest position, is both correct and less work.
  const flushCfiSave = useCallback(() => {
    if (lookupModeRef.current) return;
    if (saveInFlight.current) { saveCoalesced.current = true; return; }
    const cfi = lastCfiRef.current;
    if (!cfi) return;
    const pct = lastPercentRef.current;
    saveInFlight.current = true;
    // mutateAsync, not mutate(…, {onError}): per-call callbacks only fire for the
    // latest observed mutation and are dropped entirely if the reader unmounts
    // first, so the retry bookkeeping would silently stop happening.
    saveBookmark.mutateAsync(
      readerBookmarkBody(cfi, pct, lastShareWithDevicesRef.current),
    ).then(() => {
      saveRetries.current = 0;
      saveFailureAnnounced.current = false;
    }).catch((error: unknown) => {
      if (isWorthResending(error) && saveRetries.current < MAX_SAVE_RETRIES) {
        saveRetries.current += 1;
        if (saveTimer.current) clearTimeout(saveTimer.current);
        saveTimer.current = setTimeout(
          flushCfiSave, Math.min(1000 * 2 ** saveRetries.current, 8000));
        return;
      }
      // Out of attempts, or a refusal re-sending cannot change. Tell the reader
      // — this is the only moment they would otherwise never find out — but only
      // on the transition into a bad state. Assertive announcements repeat even
      // when identical, so announcing per failed page turn would talk over a
      // screen-reader user continuously. The latch clears on the next success.
      saveRetries.current = 0;
      if (!saveFailureAnnounced.current) {
        saveFailureAnnounced.current = true;
        announce(t('Could not save your reading position.'), { assertive: true });
      }
    }).finally(() => {
      saveInFlight.current = false;
      if (saveCoalesced.current) {
        saveCoalesced.current = false;
        flushCfiSave();
      }
    });
  }, [saveBookmark, announce, t]);

  const persistCfi = useCallback(
    (cfi: string, percentage?: number) => {
      // Lookup is a session-long choice; page turns and transient preview
      // exits must never arm the debounce or the unmount keepalive save.
      if (lookupModeRef.current) return;
      lastCfiRef.current = cfi;
      // #324: the CFI is private to this reader; the percentage is what the
      // server can share with the user's Kobo and the book-detail row.
      //
      // The percentage belongs to THIS cfi, so it is never sticky: a relocation
      // that cannot produce one (locations not generated yet, or a genuine 0%)
      // CLEARS the ref rather than leaving the previous value behind. Carrying
      // it forward would post a position the user is not at — and, across a
      // book change, would post the previous book's percentage under this
      // book's id, which the server would accept as real cross-device progress.
      const valid = typeof percentage === 'number' && Number.isFinite(percentage) && percentage > 0
        ? percentage
        : null;
      lastPercentRef.current = valid;
      lastShareWithDevicesRef.current = sourceModeRef.current !== 'browser';
      // A fresh position supersedes any pending retry: the newest place is what
      // we want on the server, and it resets the attempt budget.
      saveRetries.current = 0;
      if (saveTimer.current) clearTimeout(saveTimer.current);
      saveTimer.current = setTimeout(() => {
        saveTimer.current = null;
        flushCfiSave();
      }, 800);
    },
    [flushCfiSave],
  );

  const applyTheme = useCallback((t: ReaderTheme) => {
    const rendition = renditionRef.current;
    if (!rendition) return;
    // Select the registered theme so future (page-turn) sections paint correctly…
    rendition.themes.select(t);
    // …and force it onto the currently-rendered iframe with inline styles, which
    // win unconditionally. epub.js can skip re-applying a theme it considers
    // already current (notably the initial 'dark'), leaving the prior background.
    // epub.js injects several equal-specificity `!important` body rules per theme;
    // the LAST one appended wins, so a previously-selected light/sepia rule beats
    // dark on re-select. An `!important` INLINE style sits above every stylesheet
    // rule in the cascade — set it with priority so the chosen theme always wins.
    try {
      (rendition.getContents?.() || []).forEach((c: any) => {
        if (!c?.document) return;
        applyDocumentTheme(c.document, t);
      });
    } catch { /* same-origin blob content; guard regardless */ }
  }, []);

  const applyTypography = useCallback(() => {
    const rendition = renditionRef.current;
    if (!rendition) return;
    const currentCfi = appearanceAnchorRef.current || captureReadingAnchor();
    // A sequence of slider changes is one appearance adjustment. Keep its
    // original anchor while cleared views load and page boundaries move.
    if (settingsOpenRef.current && currentCfi) appearanceAnchorRef.current = currentCfi;
    // WebKit can retain old multicolumn geometry and SVG positions when an
    // existing frame's gutter changes. Recreate the section through epub.js's
    // normal lifecycle, retaining the book, annotations and reading anchor.
    // Before the first page there is nothing to clear, and epub.js throws.
    const drawn = !!rendition.manager?.isRendered?.();
    if (drawn && currentCfi) rendition.clear();
    // The page may have become wider or narrower with these settings.
    if (drawn) rendition.manager.resize();
    const wanted = scrolls ? 'scrolled-doc' : 'paginated';
    if (drawn && rendition.settings.flow !== wanted) {
      // Without a place epub.js only changes the flow. The place is shown below, once.
      rendition.location = undefined;
      rendition.flow(wanted);
    }
    rendition.themes.fontSize(`${fontPct}%`);
    chooseFont(rendition, fontCssFamily);
    try {
      (rendition.getContents?.() || []).forEach((c: any) => {
        if (!c?.document?.body) return;
        applyDocumentTypography(c.document, { fontPct, fontCssFamily, margin, lineHeight, scrolls, align });
      });
    } catch { /* same-origin blob content; guard regardless */ }
    // Recalculate the paginator after all typography changes, then keep the
    // original reading location. Retaining a pixel offset across a changed
    // gutter can silently move the passage off-screen, especially on Safari.
    rendition.settings.gap = margin * 2;
    if (rendition.manager) rendition.manager.settings.gap = margin * 2;
    rendition.spread(spread === 'nonespread' ? 'none' : 'auto');
    if (drawn && currentCfi) {
      Promise.resolve(rendition.display(currentCfi)).catch(() => { /* disposed rendition */ });
    }
  }, [fontPct, fontCssFamily, margin, lineHeight, spread, scrolls, align, columnWidth, captureReadingAnchor]);

  // The chapter and what is left of it, for the line under the page.
  useEffect(() => {
    const epubBook = bookRef.current;
    const rendition = renditionRef.current;
    const at = rendition?.manager && rendition.currentLocation();
    if (!epubBook || !at?.start?.displayed || !at.end) return;
    let stale = false;
    const { pageWidth, height: pageHeight } = rendition.manager?.layout ?? {};
    const contents = (rendition.getContents?.() || []).find((c: any) => c.sectionIndex === at.start.index);
    // On a spread that runs into the next file, this file's own last page is showing.
    const end = at.end.index === at.start.index ? at.end.displayed.page : at.start.displayed.total;
    void chapterPlace(tocEntries, {
      file: at.start.index,
      start: at.start.displayed.page,
      end,
      total: at.start.displayed.total,
      lastFile: (epubBook.spine as any).last()?.index,
      fileOf: (href) => (epubBook.spine as any).get(href.split('#')[0])?.index ?? -1,
      pageOf: (fragment) => {
        const element = contents?.document?.getElementById(fragment);
        // Right-to-left files are laid out from the other end; don't guess there.
        if (element && scrolls && pageHeight) return Math.floor(element.getBoundingClientRect().top / pageHeight) + 1;
        if (!element || !pageWidth || rtl) return null;
        return Math.floor(element.getBoundingClientRect().left / pageWidth) + 1;
      },
      opensFile: async (file, fragment) => {
        const section = (epubBook.spine as any).get(file);
        return opensDocument(await (epubBook as any).load(section.url) as Document, fragment);
      },
    }).then((found) => { if (!stale) setPlace(found); }, () => { if (!stale) setPlace(null); });
    return () => { stale = true; };
  }, [relocations, tocEntries, rtl, scrolls]);

  // A page turn is the reader moving themselves, so it ends any preview: from
  // here on the relocations are theirs and the position saves again -- except
  // while an automatic resume is still pending (see autoResumePendingRef).
  const readOnFromHere = useCallback(() => {
    setRemoteResume(null);
    setPreviewSource(null);
    if (sourceModeRef.current === 'preview') sourceModeRef.current = 'browser';
    if (!autoResumePendingRef.current) previewingRef.current = false;
  }, []);
  const countTurn = () => { turnsRef.current += 1; if (turnsRef.current > 3) setBackTo(null); };
  const goPrev = useCallback(() => {
    readOnFromHere();
    countTurn();
    const box = scrolls && renditionRef.current?.manager?.container;
    if (box && box.scrollTop > 1) { scrollAPage(box, -1); return undefined; }
    const turned = renditionRef.current?.prev();
    // Going back a chapter goes on from its end.
    return box ? turned?.then(() => { box.scrollTop = box.scrollHeight; }) : turned;
  }, [readOnFromHere, scrolls]);
  const goNext = useCallback(() => {
    readOnFromHere();
    countTurn();
    const box = scrolls && renditionRef.current?.manager?.container;
    if (box && box.scrollTop + box.clientHeight < box.scrollHeight - 2) { scrollAPage(box, 1); return undefined; }
    return renditionRef.current?.next();
  }, [readOnFromHere, scrolls]);
  // Shown at its start, also the one before: epub.js's own prev() ends up at the bottom.
  const openChapterBefore = () => {
    const rendition = renditionRef.current;
    const target = rendition?.manager?.views.first()?.section.prev();
    if (!target) return;
    readOnFromHere();
    void rendition.display(target.href);
  };

  /*
   * Scrolling is reading on, like a page turn. epub.js scrolls by itself too, when it opens a
   * place, and that must not count: so only what follows a finger, a wheel or a key does, or
   * what comes well after the book last moved itself. (Safari keeps a wheel over the book's
   * frame to itself, so that one can't be seen.)
   */
  const handRef = useRef(0);
  const movedRef = useRef(0);
  useEffect(() => {
    const rendition = renditionRef.current;
    const stage = viewerRef.current;
    const box: HTMLElement | undefined = rendition?.manager?.container;
    if (!scrolls || !rendered || !rendition || !box || !stage) return;
    setScrollBox(box);
    const manager = rendition.manager;
    /* The next chapter goes under this one before its end is in sight. The one before isn't put
     * on top by itself: that moves the page under a finger that is still scrolling it. */
    let adding: unknown = null;
    const extend = () => {
      const last = manager.views.last();
      if (adding || !last?.displayed || box.scrollHeight - box.scrollTop > box.clientHeight * 2.5) return;
      const next = last.section.next();
      if (!next) return;
      adding = last;
      const added = () => {
        if (adding !== last) return;
        adding = null;
        manager.views.show();
        extend();
      };
      manager.append(next).then(added, added);
    };
    const byHand = () => { handRef.current = Date.now(); };
    const byReading = () => { byHand(); setChromeVisible(false); };
    const byItself = () => {
      movedRef.current = Date.now();
      if (adding && !manager.views.all().includes(adding)) adding = null;
      setChapterBefore(!!manager.views.first()?.section.prev());
      extend();
    };
    /* Opening a place scrolls to it before epub.js says it moved. A search result or a highlight
     * someone only looks up was then saved as where they are reading. */
    let opening = 0;
    rendition.display = async (target?: string) => {
      opening += 1;
      handRef.current = 0;
      try {
        return await Object.getPrototypeOf(rendition).display.call(rendition, target);
      } finally {
        opening -= 1;
        movedRef.current = Date.now();
      }
    };
    const scrolled = () => {
      extend();
      if (opening && !handRef.current) return;
      if (Date.now() - handRef.current > 3000 && Date.now() - movedRef.current < 700) return;
      readOnFromHere();
    };
    byItself();
    box.addEventListener('scroll', scrolled, { passive: true });
    stage.addEventListener('wheel', byReading, { passive: true });
    stage.addEventListener('touchmove', byReading, { passive: true });
    rendition.on('rendered', byItself);
    rendition.on('displayed', byItself);
    rendition.on('resized', byItself);
    rendition.on('relocated', byItself);
    return () => {
      delete rendition.display;
      setScrollBox(null);
      box.removeEventListener('scroll', scrolled);
      stage.removeEventListener('wheel', byReading);
      stage.removeEventListener('touchmove', byReading);
      rendition.off('rendered', byItself);
      rendition.off('displayed', byItself);
      rendition.off('resized', byItself);
      rendition.off('relocated', byItself);
    };
  }, [scrolls, rendered, readOnFromHere]);

  const [aloudProblem, setAloudProblem] = useState<ReadAloudProblem | null>(null);
  const aloud = useReadAloud({
    rendition: renditionRef,
    viewer: viewerRef,
    takeOver: readOnFromHere,
    onProblem: setAloudProblem,
  });

  // Which way the page physically turns. In an RTL book the left of the screen
  // is forward, so the left zone advances and the right zone goes back. Labels
  // travel with the action, not with the side, or a screen reader would
  // announce the opposite of what the button does.
  //
  // Memoized on purpose: these are dependencies of the arrow-key effect below,
  // and a fresh identity each render would re-run it on every render rather
  // than only when the direction changes.
  const goLeft = useCallback(() => (rtl ? goNext() : goPrev()), [rtl, goNext, goPrev]);
  const goRight = useCallback(() => (rtl ? goPrev() : goNext()), [rtl, goPrev, goNext]);
  const readAloud = () => { setAloudProblem(null); aloud.play(); };
  const leftLabel = rtl ? t('Next page') : t('Previous page');
  const rightLabel = rtl ? t('Previous page') : t('Next page');

  function clearTouchPopover(): boolean {
    if (!pendingSel && !activeHl && !liveSelection(renditionRef.current)) return false;
    clearReaderSelection(renditionRef.current);
    touchSelectionRef.current = null;
    setPendingSel(null);
    setActiveHl(null);
    return true;
  }

  // The first page turned says the reader is reading: the bar goes. A tap in the middle brings it back, or a
  // mouse at the top of the window. Someone who works the bar from the keyboard keeps it, and their place in it.
  function quiet() {
    const focused = document.activeElement as HTMLElement | null;
    if (tabbedRef.current && toolbarRef.current?.contains(focused)) return;
    if (toolbarRef.current?.contains(focused)) focused?.blur();
    setChromeVisible(false);
  }

  function turnFromTouch(side: PageSide) {
    if (pendingSel || activeHl || lookup || liveSelection(renditionRef.current)) return;
    quiet();
    if (side === 'left') goLeft();
    else goRight();
  }

  // On a touch screen the arrows leave with the bar, so whoever turns pages with one there keeps both.
  function turnFromArrow(turn: () => void) {
    if (coarsePointer) { if (!clearTouchPopover()) turn(); return; }
    quiet();
    turn();
  }

  function onTouchTap(zone: TapZone, x: number, y: number) {
    if (clearTouchPopover()) return;
    // The marks pane proxies taps from inside the frame. The coarse-pointer
    // layer intercepts those taps, so dispatch to the matching parent SVG mark.
    const marks = viewerRef.current?.querySelectorAll('g.cwng-hl, g.cwng-hl-noted');
    const mark = Array.from(marks ?? []).reverse().find((group) =>
      Array.from(group.children).some((child) => {
        const rect = child.getBoundingClientRect();
        return x >= rect.left && x < rect.right && y >= rect.top && y < rect.bottom;
      }),
    );
    if (mark) {
      mark.dispatchEvent(new MouseEvent('click'));
      return;
    }
    if (zone === 'middle') {
      const focused = document.activeElement as HTMLElement | null;
      if (toolbarRef.current?.contains(focused)) focused?.blur();
      setChromeVisible((visible) => !visible);
    } else {
      turnFromTouch(zone);
    }
  }

  /* ================= in-book links and footnote popups =================
   *
   * epub.js's own link handling cannot be used, and neither can any listener
   * placed inside the book frame. MEASURED 2026-09-12 against this container
   * with a fixture EPUB, WebKit and Chromium:
   *
   *   engine                 events delivered into the sandboxed frame   result
   *   Chromium (touch/mouse) pointerdown mousedown … click               handled
   *   WebKit desktop         NONE                                        frame
   *   WebKit touch (iPhone)  NONE                                        navigated
   *
   * A `sandbox="allow-same-origin"` frame has scripting disabled, and WebKit
   * dispatches no DOM events at all into such a document while still performing
   * the link's native activation. The frame then loaded `origin + /ch1.xhtml#…`,
   * a path this server does not serve, and the reader filled with the app's own
   * page — the reported "tapping a footnote shows the library" defect.
   *
   * So activation is taken in the PARENT document, over transparent hit targets
   * laid on top of the links of the visible page — the same place epub.js
   * already paints its highlight marks pane. Two further layers back that up:
   * every book anchor gets `target="_blank"`, which a sandbox without
   * allow-popups refuses outright (MEASURED: WebKit then stays put even with no
   * overlay), and a capture-phase listener still routes the click on engines
   * that deliver one.
   */
  const [note, setNote] = useState<ReaderNote | null>(null);
  const [linkHits, setLinkHits] = useState<LinkHit[]>([]);
  const linkAnchorsRef = useRef(new Map<string, { anchor: HTMLAnchorElement; contents: any }>());
  const noteSheetRef = useRef<HTMLDivElement>(null);
  const closeNote = useCallback(() => setNote(null), []);
  useFocusTrap(noteSheetRef, { onClose: closeNote, active: !!note });

  /*
   * Re-measure every link on the visible page(s) and republish the overlay.
   *
   * Idempotent by construction, because it is run repeatedly: a section is
   * rendered before its layout settles (and again when a late web font or image
   * reflows it), and a hit target measured too early is either missing or — far
   * worse — sitting over the wrong words.
   */
  const linkSyncTimers = useRef<ReturnType<typeof setTimeout>[]>([]);
  const linkSyncRetries = useRef(0);
  const syncLinkHitsRef = useRef<() => void>(() => {});
  const syncLinkHits = useCallback(() => {
    const rendition = renditionRef.current;
    if (!rendition) { setLinkHits([]); return; }
    const viewer = viewerRef.current?.getBoundingClientRect();
    if (!viewer) { setLinkHits([]); return; }
    // EPUB columns expand the iframe beyond the reader's visible page. Parent
    // targets must use the clipped viewer/viewport, not that expanded width.
    // When the book scrolls, the targets scroll with it: a screen more each way
    // is ready before the next measurement.
    const box = scrollBox && scrollBox.getBoundingClientRect();
    const ahead = box ? box.height : 0;
    const shift = box ? { x: -box.left, y: scrollBox!.scrollTop - box.top } : { x: 0, y: 0 };
    const visible = {
      left: Math.max(0, viewer.left), top: Math.max(0, viewer.top) - ahead,
      right: Math.min(window.innerWidth, viewer.right),
      bottom: Math.min(window.innerHeight, viewer.bottom) + ahead,
    };
    const anchors = new Map<string, { anchor: HTMLAnchorElement; contents: any }>();
    const hits: LinkHit[] = [];
    let sawAnchors = false;
    let sawRects = false;
    let views: any[] = [];
    try { views = rendition.getContents?.() || []; } catch { views = []; }
    views.forEach((contents: any, viewIndex: number) => {
      const doc: Document | undefined = contents?.document;
      const frame = contents?.window?.frameElement as HTMLIFrameElement | undefined;
      if (!doc || !frame) return;
      const frameRect = frame.getBoundingClientRect();
      Array.from(doc.querySelectorAll('a[href]')).forEach((node, anchorIndex) => {
        const anchor = node as HTMLAnchorElement;
        sawAnchors = true;
        // Layer 2: make the frame structurally unable to navigate itself.
        if (anchor.getAttribute('target') !== '_blank') anchor.setAttribute('target', '_blank');
        Array.from(anchor.getClientRects()).forEach((rect, rectIndex) => {
          if (rect.width > 0 && rect.height > 0) sawRects = true;
          // Paginated flow lays the whole section out in columns, so most links
          // are off-screen in some other column. Only what the reader can
          // actually see gets a hit target.
          if (rect.width <= 0 || rect.height <= 0) return;
          const bounds = {
            left: Math.max(visible.left, frameRect.left),
            top: Math.max(visible.top, frameRect.top),
            right: Math.min(visible.right, frameRect.right),
            bottom: Math.min(visible.bottom, frameRect.bottom),
          };
          const linkLeft = frameRect.left + rect.left;
          const linkTop = frameRect.top + rect.top;
          const linkRight = frameRect.left + rect.right;
          const linkBottom = frameRect.top + rect.bottom;
          // Test the original glyph before padding so adjacent hidden columns
          // cannot become keyboard stops or cover the page-turn controls.
          if (linkRight <= bounds.left || linkBottom <= bounds.top ||
              linkLeft >= bounds.right || linkTop >= bounds.bottom) return;
          const padX = Math.max(0, (MIN_LINK_HIT_PX - rect.width) / 2);
          const padY = Math.max(0, (MIN_LINK_HIT_PX - rect.height) / 2);
          const left = Math.max(bounds.left, linkLeft - padX);
          const top = Math.max(bounds.top, linkTop - padY);
          const width = Math.min(bounds.right, linkRight + padX) - left;
          const height = Math.min(bounds.bottom, linkBottom + padY) - top;
          if (width <= 0 || height <= 0) return;
          const key = `${viewIndex}:${anchorIndex}:${rectIndex}`;
          anchors.set(key, { anchor, contents });
          hits.push({
            key,
            href: anchor.getAttribute('href') || '',
            left: left + shift.x,
            top: top + shift.y,
            width,
            height,
            label: (anchor.textContent || '').replace(/\s+/g, ' ').trim() || t('Untitled link'),
          });
        });
      });
    });
    linkAnchorsRef.current = anchors;
    setLinkHits(hits);

    /*
     * A section whose anchors exist but have NO geometry yet has not finished
     * laying out — on a loaded container that can take much longer than the
     * measurement chain below. Keep asking, bounded, rather than leaving the
     * reader with links it cannot activate. (Anchors that are laid out but all
     * off-screen in another column are a legitimate empty result, not a retry.)
     */
    if (sawAnchors && !sawRects && linkSyncRetries.current < 12) {
      linkSyncRetries.current += 1;
      linkSyncTimers.current.push(setTimeout(
        () => requestAnimationFrame(() => syncLinkHitsRef.current()),
        250 * linkSyncRetries.current,
      ));
    }
  }, [t, scrollBox]);
  syncLinkHitsRef.current = syncLinkHits;

  /*
   * Layout settles a frame or two after a render, a relocation or a typography
   * change, so measuring once, synchronously, would place every target at its
   * old spot. Measure across the settling window instead: the passes are cheap
   * and each one replaces the previous answer.
   */
  const scheduleLinkSync = useCallback(() => {
    linkSyncTimers.current.forEach(clearTimeout);
    linkSyncTimers.current = [];
    linkSyncRetries.current = 0;
    [0, 60, 200, 500, 1200].forEach((delay) => {
      linkSyncTimers.current.push(setTimeout(
        () => requestAnimationFrame(() => syncLinkHitsRef.current()),
        delay,
      ));
    });
  }, []);

  /** Send the rendition to an in-book target, falling back to the document when
   *  its fragment cannot be placed. */
  const displayInBook = useCallback((target: string, documentOnly: string) => {
    const rendition = renditionRef.current;
    if (!rendition) return;
    leaveFrom();
    // Following a link is the reader moving themselves, exactly like a page
    // turn, so it ends any preview and the position saves again.
    setRemoteResume(null);
    setPreviewSource(null);
    if (sourceModeRef.current === 'preview') sourceModeRef.current = 'browser';
    previewingRef.current = false;
    const displayTarget = async () => {
      const section = bookRef.current?.spine.get(target);
      const fragmentIndex = target.indexOf('#');
      const fragment = fragmentIndex < 0 ? '' : target.slice(fragmentIndex);
      const applyFragment = () => {
        if (!section || target.startsWith('epubcfi(')) return false;
        let prepared = false;
        rendition.views().forEach((view: any) => {
          const contents = view.contents;
          if (!view.displayed || contents?.sectionIndex !== section.index || !contents.window) return;
          if (contents.window.location.hash !== fragment) {
            // epub.js scrolls to fragments without activating :target. Keep
            // the publisher's reveal rules active before measuring the note.
            contents.window.location.hash = fragment;
          }
          // Revealing a long note changes the paginated chapter's extent.
          // Expand before display measures its destination; a later resize
          // would otherwise reset the reader to an earlier column. This also
          // applies when the fragment is already active.
          view.expand();
          prepared = true;
        });
        return prepared;
      };
      const prepared = applyFragment();
      await rendition.display(target);
      // A cross-chapter link creates its frame during display. Reveal and
      // expand that new frame, then place its target in the final layout.
      if (!prepared && applyFragment()) await rendition.display(target);
    };
    displayTarget().catch(() => {
      Promise.resolve(rendition.display(documentOnly)).catch(() => {/* give up quietly */});
    });
  }, []);

  const openNoteFrom = useCallback((
    element: Element,
    markerId: string | null,
    label: string,
    target: string,
  ) => {
    const html = sanitizeNoteElement(element, markerId);
    if (!html.trim()) return false;
    setNote({ html, label, target });
    return true;
  }, []);

  /**
   * Route one activated book link.
   *
   * Shared by the overlay targets and by the capture-phase listener, so the two
   * entry points can never disagree about what a link does.
   */
  const activateLink = useCallback(async (
    anchor: HTMLAnchorElement,
    contents: any,
  ): Promise<void> => {
    const raw = anchor.getAttribute('href');
    const kind = classifyHref(raw);
    if (kind !== 'in-book') {
      // The book frame cannot open anything (no allow-popups), and it should not
      // be able to: the parent decides, and refuses javascript:/data: outright.
      if (raw && isOpenableHref(raw)) window.open(raw, '_blank', 'noopener,noreferrer');
      return;
    }
    const book = bookRef.current;
    const rendition = renditionRef.current;
    const doc: Document | undefined = contents?.document;
    if (!book || !rendition || !doc) return;
    const base = doc.querySelector('base')?.getAttribute('href') || doc.baseURI;
    const target = inBookTarget(anchor.href, base);
    if (!target) return;
    let relative = target.path;
    try { relative = book.path.relative(target.path); } catch { /* keep the path */ }
    const display = target.hash ? `${relative}#${target.hash}` : relative;
    const label = (anchor.textContent || '').replace(/\s+/g, ' ').trim();
    const noteref = isNoterefAnchor({
      epubType: epubTypeOf(anchor), role: anchor.getAttribute('role'),
    });
    // The marker's id is what the note's backlink points at; it usually sits on
    // the wrapping <sup class="noteref">, not on the anchor.
    const markerId = anchor.id || anchor.parentElement?.id || null;

    if (target.hash && target.sameDocument) {
      const element = doc.getElementById(target.hash);
      const isNote = !!element && (noteref || isNoteElement({
        epubType: epubTypeOf(element), role: element.getAttribute('role'), tagName: element.tagName,
      }));
      // A note in the same document needs no load and no navigation at all: the
      // reader keeps their page and the note comes to them.
      if (element && isNote && openNoteFrom(element, markerId, label, display)) return;
    } else if (target.hash && noteref) {
      // A note kept in a separate endnotes document is the same promise; it just
      // costs one section load. Navigation remains the fallback.
      try {
        const section = book.spine.get(relative) || book.spine.get(target.path);
        if (section) {
          await section.load(book.load.bind(book));
          const element = section.document?.getElementById(target.hash);
          const shown = !!element && openNoteFrom(element, markerId, label, display);
          try { section.unload(); } catch { /* best effort */ }
          if (shown) return;
        }
      } catch { /* fall through to navigation */ }
    }
    displayInBook(display, relative);
  }, [displayInBook, openNoteFrom]);

  const activateLinkByKey = useCallback((key: string) => {
    const entry = linkAnchorsRef.current.get(key);
    if (entry) void activateLink(entry.anchor, entry.contents);
  }, [activateLink]);

  // Build the rendition once the epub format + its download URL are known.
  useEffect(() => {
    if (!epubFormat || !epubContentUrl || !viewerRef.current || !isBookmarkFetched || !isSettingsFetched || !fontsReady || !settingsHydrated) return;
    let cancelled = false;
    let stopSelectionObserver: (() => void) | undefined;
    setRendered(false);
    setProgressKnown(false);
    setPlace(null);
    setFixedLayout(false);
    setRenderError(null);
    previewTargetRef.current = undefined;
    autoResumePendingRef.current = false;
    actedOnPlaceholderRef.current = false;
    appearanceAnchorRef.current = undefined;
    // Clear rather than carry: wouter reuses this component across an :id
    // change, so a stale RTL flag would invert the next book's page turns.
    setRtl(false);

    (async () => {
      try {
        // Fetch the .epub ourselves (same-origin cookie auth) and hand epub.js
        // an ArrayBuffer — reliable archive open regardless of the URL extension.
        const res = await fetch(resourceUrl(epubContentUrl), { credentials: 'include' });
        if (!res.ok) throw new Error(t('Could not load the book file ({status})', { status: res.status }));
        const buf = await res.arrayBuffer();
        if (cancelled) return;
        archiveRef.current = buf;

        const epubBook = ePub(buf as any);
        bookRef.current = epubBook;
        // Pages drawn to a fixed size are turned, whatever the reader likes for text.
        const metadata = await Promise.race([
          epubBook.loaded.metadata,
          // epub.js only says so here; whoever waits for the book waits for ever.
          new Promise((_, reject) => { epubBook.on('openFailed', reject); }),
        ]) as any;
        if (cancelled) return;
        const drawnPages = metadata?.layout === 'pre-paginated';
        if (drawnPages) setFixedLayout(true);
        // epub.js forwards gap to its manager, but omits it from RenditionOptions.
        const renditionOptions = {
          width: '100%',
          height: '100%',
          flow: appearanceRef.current.scrolls && !drawnPages ? 'scrolled-doc' : 'paginated',
          gap: appearanceRef.current.margin * 2,
          spread: appearanceRef.current.spread === 'nonespread' ? 'none' : 'auto',
        };
        const rendition = epubBook.renderTo(viewerRef.current!, renditionOptions);
        renditionRef.current = rendition;

        /*
         * Layer 3: capture-phase click routing inside the book frame.
         *
         * addEventListener, never `link.onclick` — epub.js's own interception is
         * an onclick and that is half of why this broke. Registered on the
         * document in the capture phase so a click on anything inside an anchor
         * (a <sup>, a <span> a publisher wrapped the digit in) still routes, and
         * so book markup cannot stop it first.
         */
        rendition.hooks.content.register((contents: any) => {
          const contentDocument: Document | undefined = contents?.document;
          if (!contentDocument) return;
          contentDocument.addEventListener('click', (event: Event) => {
            const origin = event.target as Element | null;
            const anchor = (origin?.closest?.('a[href]') ?? null) as HTMLAnchorElement | null;
            if (!anchor) return;
            event.preventDefault();
            event.stopPropagation();
            void activateLink(anchor, contents);
          }, true);
          scheduleLinkSync();

          /*
           * A section reflows after its images and web fonts arrive, which moves
           * every link on the page. Re-measure when they do, so a hit target
           * never lingers over the wrong words.
           */
          const contentWindow: Window | undefined = contents?.window;
          contentWindow?.addEventListener?.('load', scheduleLinkSync);
          const fonts = (contentDocument as Document & { fonts?: { ready?: Promise<unknown> } }).fonts;
          void fonts?.ready?.then(() => scheduleLinkSync()).catch(() => {});
        });

        rendition.hooks.content.register((contents: any) => {
          try {
            // An anchor written as <a id="x"/> stays open and holds the rest of the chapter,
            // which then took on the book's colour for a link under the mouse.
            contents.addStylesheetCss('a:not([href]):hover { color: inherit !important; }', 'cwng-anchors');
          } catch {
            // non-XHTML content may not support stylesheet injection
          }
        });

        chapterStyles.set = (contents) => {
          contents.addStylesheetCss(BUNDLED_FONT_FACE_CSS, 'bundled-font-faces');
          contents.addStylesheetCss(appearanceRef.current.fontFaceCss, 'cwng-reader-fonts');
          contents.addStylesheetCss(TEXT_CSS, 'cwng-text');
          // The browser splits words, and a screen reader speaks, by this. Books often say it
          // only in xml:lang, which counts for nothing in the page epub.js makes.
          const root = contents.document.documentElement;
          if (!root.lang) {
            root.lang = root.getAttribute('xml:lang') || contents.document.body?.getAttribute('xml:lang')
              || (metadata?.language ?? '');
          }
          applyDocumentTypography(contents.document, appearanceRef.current);
        };

        Object.entries(THEMES).forEach(([name, t]) => rendition.themes.register(name, t));
        const initialAppearance = appearanceRef.current;
        rendition.themes.select(initialAppearance.theme);
        rendition.themes.fontSize(`${initialAppearance.fontPct}%`);
        chooseFont(rendition, initialAppearance.fontCssFamily);

        // This synchronous hook runs before the manager measures a display()
        // target. Late `rendered` styling reflowed a newly loaded chapter after
        // that measurement, leaving first-click jumps on the previous spread.
        rendition.hooks.render.register((view: any) => {
          if (!view.contents?.document) return;
          // Restore publisher attribute selectors before expanding the chapter,
          // retaining HTML's established element structure and stored CFI paths.
          restoreBookAttributeNamespaces(view.contents.document.documentElement);
          const appearance = appearanceRef.current;
          applyDocumentTheme(view.contents.document, appearance.theme);
          applyDocumentTypography(view.contents.document, appearance);
          view.expand();
          // epub.js attaches annotations before this hook. Typography can
          // move their text without changing the iframe's outer dimensions.
          view.pane?.render();
        });

        // C10 (SC 4.1.2): epub.js renders each section into an <iframe> with no
        // title — screen readers announce "frame" with no name. Title them as
        // they render so the book content region is named.
        rendition.on('rendered', () => {
          viewerRef.current?.querySelectorAll('iframe').forEach((f) => {
            f.setAttribute('title', t('Book content'));
          });
        });

        setRemoteResume(null);
        // Only a book with no local CFI waits for locations before first display.
        // Cache the promise so automatic resume never generates the index twice.
        let readerMoved = false;
        let locationsReady: Promise<unknown> | undefined;
        const generateLocations = () => locationsReady ??= epubBook.ready
          .then(() => epubBook.locations.generate(1600));
        const resume = await resumeForArchive(savedBookmark?.resume, buf, async cfi => {
          await epubBook.ready;
          return epubBook.getRange(cfi);
        });
        if (cancelled) return;
        // Opening a book is not reading it. epub.js reports the first display
        // and its delayed layout settles as relocations, and saving those
        // stamps the browser's place with the current time, which then
        // outranks a Kobo or KOReader that really read further (#324). So
        // every open is a preview until the reader moves themselves (a page
        // turn, a link, a chapter); from then on relocations save again.
        previewingRef.current = true;
        let initialTarget = savedCfiRef.current || undefined;
        if (initialTarget && resume?.mode === 'automatic' && resume.cfi) {
          initialTarget = resume.cfi;
        }
        if (!initialTarget && resume?.mode === 'automatic') {
          // A validated exact target remains usable even if indexing stalls.
          initialTarget = resume.cfi;
          try {
            // epub.js can leave archive requests pending instead of rejecting.
            await withResumeTimeout(generateLocations);
            if (cancelled) return;
            initialTarget = resumeCfi(epubBook.locations, resume);
          } catch { /* Keep opening the book when its index cannot be generated. */ }
        }
        previewTargetRef.current = initialTarget;
        let hint: { percentage: number; cfi?: string } | undefined = resume?.mode === 'automatic' ? resume : undefined;
        autoResumePendingRef.current = !initialTarget && !!hint;
        // Another copy of the book may not have the saved place. epub.js then shows the start of the
        // chapter without a word, or fails when that is gone too, and the first page turned would be
        // saved over where they were. How far they had read still counts.
        let lost = false;
        try {
          await rendition.display(initialTarget);
          lost = initialTarget?.startsWith('epubcfi(') === true && !rendition.getRange(initialTarget);
        } catch (e) {
          if (!initialTarget || cancelled) throw e;
          lost = true;
          await rendition.display();
        }
        if (cancelled) return;
        if (lost) {
          previewTargetRef.current = undefined;
          const read = webProgressRef.current;
          hint = hint ? { percentage: hint.percentage } : read ? { percentage: read } : undefined;
          autoResumePendingRef.current = !!hint;
        }
        // display() resolves only after the package document is parsed, so the
        // spine's page-progression-direction is readable by here.
        setRtl(isRtlBook(epubBook));
        setRendered(true);

        epubBook.loaded.navigation.then((nav: any) => {
          if (!cancelled) {
            const packaging = (epubBook as any).packaging;
            setToc(tocFromNavigation(
              nav.toc,
              packaging?.navPath || packaging?.ncxPath,
              (epubBook as any).path?.directory,
            ));
          }
        });

        // Lazily generate locations for a progress percentage.
        generateLocations()
          .then(async () => {
            if (cancelled) return;
            // A slow index may finish after first display. Still apply the
            // percentage hint unless the reader has already chosen a position;
            // page turns from the placeholder start are not a choice. When they
            // did choose (a chapter, link, highlight or search hit, or they
            // selected text on the placeholder page), keep the
            // synced position as an offer rather than dropping it.
            const pending = autoResumePendingRef.current;
            autoResumePendingRef.current = false;
            if (pending && hint) {
              const cfi = resumeCfi(epubBook.locations, hint);
              // A selection still inside epub.js's 250ms debounce has not
              // reached the 'selected' handler yet, so read the live one too:
              // an index that lands mid-gesture must not re-render under it.
              if (liveSelection(rendition)) actedOnPlaceholderRef.current = true;
              if (cfi && !readerMoved && !actedOnPlaceholderRef.current
                  && previewingRef.current && previewTargetRef.current === undefined) {
                previewTargetRef.current = cfi;
                await rendition.display(cfi);
                if (cancelled) return;
              } else if (cfi) {
                setRemoteResume({ cfi, percentage: hint.percentage });
              }
            }
            if (!readerMoved && savedCfiRef.current && resume?.mode === 'offer') {
              const cfi = resumeCfi(epubBook.locations, resume);
              if (cfi) setRemoteResume({ cfi, percentage: resume.percentage });
            }
            const loc = rendition.currentLocation() as any;
            if (loc?.start?.cfi && epubBook.locations.length()) {
              setProgress(Math.round(epubBook.locations.percentageFromCfi(loc.start.cfi) * 100));
              setProgressKnown(true);
            }
            // #2783: a place the reader saved before the index existed went out
            // without a percentage, and the percentage is what the server shares
            // with their other devices. Save that same place again now that it
            // has one, or a reader who turned a page in the first seconds and
            // then stopped would never share where they are.
            const ownCfi = lastCfiRef.current;
            if (readerMoved && ownCfi && lastPercentRef.current == null
                && epubBook.locations.length()) {
              const pct = epubBook.locations.percentageFromCfi(ownCfi) * 100;
              if (Number.isFinite(pct) && pct > 0) persistCfi(ownCfi, pct);
            }
          })
          .catch(() => {
            // Locations are best-effort. Without them the jump cannot happen,
            // so page turns must start saving again.
            autoResumePendingRef.current = false;
          });

        let lastRelocatedCfi: string | undefined;
        rendition.on('relocated', (location: any) => {
          const cfi = location?.start?.cfi;
          /*
           * The page under the popup has changed, so an open note no longer
           * belongs to it — but ONLY when the page really changed. epub.js also
           * re-emits `relocated` for the position it is already on (a resize, a
           * late settle after the first display), and closing the note on those
           * dismissed the popup a heartbeat after the reader opened it.
           */
          if (cfi !== lastRelocatedCfi) {
            lastRelocatedCfi = cfi;
            setNote(null);
          }
          // The overlay is re-measured for whatever is now on screen.
          scheduleLinkSync();
          if (!cfi) return;
          // Locations must exist for percentageFromCfi to mean anything; without
          // them the position still saves, just without the shareable percentage.
          // Sync the UNROUNDED value: the server marks a book finished at >= 99%,
          // so rounding first would finish a book for a reader at 98.5%.
          // Rounding stays a display concern.
          const exact = epubBook.locations.length()
            ? epubBook.locations.percentageFromCfi(cfi) * 100
            : undefined;
          // A previewed jump still MOVED the book, so the progress readout
          // tracks it — that number describes where the reader is looking, and
          // showing the old one would be a lie about the page on screen. What
          // it must not do is SAVE: the bookmark, the synced percentage and the
          // finished-at-99% decision all hang off persistCfi.
          if (!previewingRef.current) {
            readerMoved = true;
            setRemoteResume(null);
            persistCfi(cfi, exact);
          }
          if (exact !== undefined) { setProgress(Math.round(exact)); setProgressKnown(true); }
          setRelocations((n) => n + 1);
          setPageRange({ start: cfi, end: location.end?.cfi ?? cfi });
        });

        // Render existing highlights (the CFI-anchored ones we can place). Each
        // row carries its server annotation_id; paintHighlight stashes it in the
        // epub.js data param so a later tap can target the right row (#782).
        //
        // A failed load (non-OK status, network error, unreadable body) is
        // recorded as failed rather than swallowed, so the drawer can say so and
        // offer a retry; the book itself keeps working either way (#2780). Each
        // call supersedes the one before it, so a slow first answer cannot land
        // on top of a retry's.
        let annLoadSeq = 0;
        const loadAnnotations = () => {
          const seq = ++annLoadSeq;
          const stale = () => cancelled || seq !== annLoadSeq;
          setAnnLoad('loading'); setAnnPlaced(false);
          fetch(apiUrl(`/annotations/${id}/data.json`), { credentials: 'include' })
          .then((r) => {
            if (!r.ok) throw new Error(`highlights load answered ${r.status}`);
            return r.json();
          })
          .then(async (d) => {
            if (stale()) return;
            if (!d || typeof d !== 'object') throw new Error('highlights load returned no data');
            notesRef.current.clear();
            /*
             * Take the rows and the device map from the SAME response, and take
             * every row regardless of whether its device resolves.
             *
             * This is an outer join on purpose. On a real library only a
             * minority of rows carry attribution at all — measured 3 of 14 on
             * the household instance, the rest predating the feature — so
             * filtering on resolution would empty most of the drawer to add a
             * label. An unresolved id renders as no label; it never removes a
             * highlight the reader made.
             */
            setDevices((d.devices || {}) as Record<string, { label?: string }>);
            const sourceRows = (d.annotations || []) as AnnRow[];
            // Never paint or jump using a CFI that belongs to another file.
            // These display copies are session-local; updates still identify
            // the original annotation and preserve its native source anchor.
            const displayRows = sourceRows.map((row) => needsPlacing(row)
              ? { ...row, cfi_range: null } : row);
            // Keep rows made in this session that the answer does not list yet:
            // a highlight saved while the load had failed, or one whose save is
            // still landing, must not vanish when a retry answers (#2780).
            const listed = new Set(displayRows.map((row) => row.annotation_id));
            const keep = createdSinceLoadRef.current;
            createdSinceLoadRef.current = new Set();
            setAnnList((current) => [
              ...displayRows,
              ...current.filter((row) => keep.has(row.annotation_id) && !listed.has(row.annotation_id)),
            ]);
            setAnnLoad('loaded');
            displayRows.forEach((a) => {
              const note = (a.note_text || '').trim();
              if (note && a.annotation_id) notesRef.current.set(a.annotation_id, note);
            });
            // Mapping KEPUB anchors is best-effort: the rows are already
            // listed, so a failure here is not a failed load.
            const mapped = await resolveNativeAnnotations(epubBook as any, sourceRows, stale)
              .catch(() => new Map<string, string>());
            if (stale()) return;
            setAnnList((current) => current.map((row) => {
              const cfi = mapped.get(row.annotation_id);
              if (!cfi) return row;
              return { ...row, cfi_range: cfi };
            }));
            setAnnPlaced(true);
          })
          .catch(() => {
            if (!stale()) setAnnLoad('failed');
          });
        };
        loadAnnotationsRef.current = loadAnnotations;
        loadAnnotations();

        stopSelectionObserver = observeReaderSelections(rendition);
        // Capture a text selection → offer a highlight-color popover.
        rendition.on('selected', (cfiRange: string, contents: any, origin?: 'touch-layer') => {
          let text = '';
          try {
            const selection: Selection | null = contents?.window?.getSelection?.();
            const touch = touchSelectionRef.current;
            if (origin !== 'touch-layer' && touch && touch.contents === contents) {
              const range = selection?.rangeCount ? selection.getRangeAt(0) : null;
              // epub.js or the parent poller can see the painted range during
              // a drag or after release. The layer commits it exactly once.
              if (range && range.compareBoundaryPoints(Range.START_TO_START, touch.range) === 0 &&
                  range.compareBoundaryPoints(Range.END_TO_END, touch.range) === 0) return;
              touchSelectionRef.current = null;
            }
            text = selection?.toString().trim() || '';
          } catch { /* disposed frame */ }
          if (cfiRange && text) {
            if (autoResumePendingRef.current) actedOnPlaceholderRef.current = true;
            setActiveHl(null);
            setPendingSel({ cfiRange, text, at: besideWords(contents) });
          }
        });
      } catch (e) {
        if (!cancelled) setRenderError(e instanceof Error ? e.message : t('Failed to open the book.'));
      }
    })();

    return () => {
      cancelled = true;
      loadAnnotationsRef.current = null;
      setAnnLoad('loading'); setAnnPlaced(false);
      stopSelectionObserver?.();
      touchSelectionRef.current = null;
      chapterStyles.set = null;
      archiveRef.current = null;
      linkSyncTimers.current.forEach(clearTimeout); linkSyncTimers.current = [];
      linkAnchorsRef.current = new Map();
      setLinkHits([]);
      setNote(null);
      if (saveTimer.current) {
        clearTimeout(saveTimer.current);
        saveTimer.current = null;
        const cfi = lastCfiRef.current;
        if (cfi && !lookupModeRef.current) {
          const pct = lastPercentRef.current;
          void savePlace(id, readerBookmarkBody(cfi, pct, lastShareWithDevicesRef.current), { keepalive: true })
            .catch(() => { /* the page is going away */ });
        }
      }
      try { renditionRef.current?.destroy(); } catch { /* noop */ }
      try { bookRef.current?.destroy(); } catch { /* noop */ }
      renditionRef.current = null;
      bookRef.current = null;
    };
    // Re-render only when the source changes; theme/font are applied imperatively.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [epubContentUrl, isBookmarkFetched, isSettingsFetched, fontsReady, settingsHydrated]);

  // Apply theme / font changes to a live rendition without rebuilding it, and
  // remember the preference across sessions.
  useEffect(() => {
    safeLocalStorageSet(LS_THEME, theme);
    applyTheme(theme);
  }, [theme, applyTheme]);
  useEffect(() => {
    safeLocalStorageSet(LS_FONT, String(fontPct));
    applyTypography();
  }, [fontPct, fontFamily, margin, lineHeight, applyTypography]);

  /*
   * Keep the link overlay on top of the links it belongs to.
   *
   * The targets are absolute geometry in the app's own document, so anything
   * that moves the text under them — a rotation, a window resize, entering
   * fullscreen, a font or margin change — has to re-measure or the reader ends
   * up tapping where a footnote marker used to be. Dependencies are the visible
   * typography rather than the applied callbacks, so a re-render cannot cost a
   * measurement.
   */
  useEffect(() => {
    if (!rendered) return;
    scheduleLinkSync();
    window.addEventListener('resize', scheduleLinkSync);
    window.addEventListener('orientationchange', scheduleLinkSync);
    return () => {
      window.removeEventListener('resize', scheduleLinkSync);
      window.removeEventListener('orientationchange', scheduleLinkSync);
    };
  }, [rendered, theme, fontPct, fontFamily, margin, lineHeight, spread, scrollBox, columnWidth, scheduleLinkSync]);

  // Arrow-key navigation (the iframe also forwards keys via rendition).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      // Controls own their arrow keys (including a range input's keyup).
      // Use closest rather than instanceof: book events come from an iframe.
      const target = e.target as Element | null;
      if (e.defaultPrevented || target?.closest?.(
        'input, select, textarea, [contenteditable]:not([contenteditable="false"]), [role="dialog"]',
      )) return;
      // Arrow keys follow the same physical convention as the zones: left is
      // forward in an RTL book.
      if (!coarsePointer && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) quiet();
      if (e.key === 'ArrowLeft') goLeft();
      if (e.key === 'ArrowRight') goRight();
    };
    // Up, down and space scroll whatever has the focus, which here is seldom the book.
    const onScrollKey = (e: KeyboardEvent) => {
      const target = e.target as Element | null;
      const box = renditionRef.current?.manager?.container as HTMLElement | undefined;
      if (!box || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || target?.closest?.(
        'input, select, textarea, button, a, nav, [contenteditable]:not([contenteditable="false"]), [role="dialog"]',
      )) return;
      const way = { ArrowDown: 1, PageDown: 1, ' ': e.shiftKey ? -1 : 1, ArrowUp: -1, PageUp: -1 }[e.key] as 1 | -1 | undefined;
      if (!way) return;
      e.preventDefault();
      if (!coarsePointer) quiet();
      handRef.current = Date.now();
      if (e.key.startsWith('Arrow')) box.scrollBy({ top: way * 60 });
      else scrollAPage(box, way);
    };
    const rendition = renditionRef.current;
    if (scrolls) {
      document.addEventListener('keydown', onScrollKey);
      rendition?.on('keydown', onScrollKey);
    }
    document.addEventListener('keyup', onKey);
    rendition?.on('keyup', onKey);
    return () => {
      document.removeEventListener('keydown', onScrollKey);
      rendition?.off('keydown', onScrollKey);
      document.removeEventListener('keyup', onKey);
      // The rendition registration was previously never undone, so each re-run
      // left another handler attached to it. Harmless while this effect ran
      // once or twice; balancing it keeps that true as the deps change.
      rendition?.off('keyup', onKey);
    };
  }, [goLeft, goRight, rendered, scrolls, coarsePointer]);

  const linkTargets = linkHits.length > 0 && (
    <div className={scrollBox ? `${styles.linkLayer} ${styles.linkLayerScrolls}` : styles.linkLayer}>
      {linkHits.map((hit) => (
        <button
          key={hit.key}
          type="button"
          className={styles.linkHit}
          style={{ left: hit.left, top: hit.top, width: hit.width, height: hit.height }}
          data-testid="reader-link-hit"
          data-href={hit.href}
          aria-label={t('Follow link: {label}', { label: hit.label })}
          onClick={() => { if (!coarsePointer || !clearTouchPopover()) activateLinkByKey(hit.key); }}
        />
      ))}
    </div>
  );

  const goToc = (href: string) => {
    // Choosing a chapter is an explicit reading move, like a page turn.
    previewingRef.current = false;
    setRemoteResume(null);
    setPreviewSource(null);
    if (sourceModeRef.current === 'preview') sourceModeRef.current = 'browser';
    const rendition = renditionRef.current;
    const epubBook = bookRef.current;
    setTocOpen(false);
    if (!rendition) return;
    // Resolve the TOC href to a spine section first: epub.js's display(href) can
    // throw "No Section Found" when the toc href and spine href bases differ
    // (common when opening from an ArrayBuffer). spine.get() matches by href/id/
    // index and is robust; fall back to the raw href (sans fragment) if needed.
    //
    // A nested entry usually names a place inside its chapter (ch1.xhtml#s2),
    // and the index alone opens the chapter's first page. So an href with a
    // fragment is displayed as itself once the spine resolves it (epub.js runs
    // the same lookup, then pages to the element), with the index as fallback.
    // The render hook styles a new section before epub.js measures the
    // fragment, so one display lands on it.
    let index: number | null = null;
    try {
      const section = epubBook?.spine?.get(href);
      if (section && typeof section.index === 'number') index = section.index;
    } catch { /* fall through to href */ }
    const target = index !== null && !href.includes('#') ? index : href;
    Promise.resolve(rendition.display(target)).catch(() => {
      Promise.resolve(rendition.display(index ?? href.split('#')[0])).catch(() => {/* give up quietly */});
    });
  };

  if (isLoading) {
    return (
      <div className={styles.fullCenter}>
        <span className={styles.spin}><Loader2 size={36} /></span>
      </div>
    );
  }

  if (error || !book) {
    return (
      <div className={styles.fullCenter}>
        <EmptyState message={error instanceof Error ? error.message : t('Book not found.')} />
        <Link href="/" className={styles.exitLink}>{t('← Library')}</Link>
      </div>
    );
  }

  if (!epubFormat) {
    // No epub format — fall back to the legacy reader for other formats.
    const other = book.formats[0];
    return (
      <div className={styles.fullCenter}>
        <EmptyState message={t('In-browser reading currently supports EPUB. Use download or the classic reader for other formats.')} />
        <div className={styles.fallbackRow}>
          {other && <a className={styles.exitLink} href={resourceUrl(withLookupMode(other.read_url, lookupMode))}>{t('Open classic reader')}</a>}
          <Link href={`/book/${id}`} className={styles.exitLink}>{t('← Back to book')}</Link>
        </div>
      </div>
    );
  }

  return (
    <div ref={shellRef} className={`${styles.reader} ${styles[`bg_${theme}`]}`} data-palette={panelPalette(theme)} style={{ '--page': pageColor(theme) } as CSSProperties}>
      {/* Safari on an iPhone looks for the colour of its bars again only when something new sits fixed at the edge. */}
      {settingsHydrated && (['top', 'bottom'] as const).map((side) => (
        <div key={`${side} ${theme}`} className={styles.edge} style={{ [side]: 0, background: pageColor(theme) }} aria-hidden="true" />
      ))}
      {/* Top bar */}
      <header ref={toolbarRef}
        className={[styles.bar, !chromeVisible && aloud.state === 'off' && styles.barHidden,
          aloud.state !== 'off' && styles.barAloud].filter(Boolean).join(' ')}
        onKeyUp={(event) => { if (event.key === 'Tab') tabbedRef.current = true; }}
        onPointerDown={() => { tabbedRef.current = false; }}
        onFocus={() => setChromeVisible(true)}>
        {/* Page heading for the reader view (SC 1.3.1), visually the bar title. */}
        <VisuallyHidden as="h1">{book.title}</VisuallyHidden>
        <Link href={`/book/${id}`} className={styles.iconBtn} title={t('Close reader')} aria-label={t('Close reader')}>
          <X size={20} aria-hidden="true" focusable={false} />
        </Link>
        <span className={styles.bookTitle} aria-hidden="true">{book.title}</span>
        {aloud.state !== 'off' && <ReadAloudPlayer aloud={aloud} />}
        <div className={styles.barControls}>
          {canReadAloud && rendered && aloud.state === 'off' && (
            <button className={`${styles.iconBtn} ${styles.aloudBtn}`} onClick={readAloud}
              aria-label={t('Read aloud')} title={t('Read aloud')}>
              <Headphones size={19} aria-hidden="true" focusable={false} />
            </button>
          )}
          <button className={styles.iconBtn} onClick={() => { closeSearch(); setTocOpen((o) => !o); }}
            aria-label={t('Table of contents')} aria-expanded={tocOpen} title={t('Contents')}>
            <List size={19} aria-hidden="true" focusable={false} />
          </button>
          {canBookmark && (
            <button className={styles.iconBtn} onClick={toggleBookmark}
              aria-pressed={bookmarksHere.length > 0} aria-label={t('Bookmark this page')}
              title={bookmarksHere.length > 0 ? t('Remove bookmark') : t('Bookmark this page')}>
              {bookmarksHere.length > 0
                ? <BookmarkCheck size={19} className={styles.bookmarked} aria-hidden="true" focusable={false} />
                : <Bookmark size={19} aria-hidden="true" focusable={false} />}
            </button>
          )}
          <button className={styles.iconBtn} onClick={() => {
            setTocOpen(false); closeSearch(); setAnnOpen((o) => !o);
          }}
            ref={annTriggerRef} aria-label={t('Highlights and notes')} aria-expanded={annOpen} title={t('Highlights and notes')}>
            <Highlighter size={19} aria-hidden="true" focusable={false} />
            {annList.length > 0 && (
              <span className={styles.annCount} aria-hidden="true">{annList.length}</span>
            )}
          </button>
          <button ref={placesTriggerRef} className={styles.iconBtn} onClick={() => {
            setTocOpen(false); setAnnOpen(false); setSettingsOpen(false); closeSearch();
            setPlacesOpen((open) => !open);
          }} aria-label={t('Reading places')} aria-expanded={placesOpen}
            aria-controls="reading-places-panel" title={t('Reading places')}>
            <MapPin size={19} aria-hidden="true" focusable={false} />
          </button>
          <button className={styles.iconBtn} onClick={() => {
            setTocOpen(false); setAnnOpen(false); setSettingsOpen(false); setPlacesOpen(false); setSearchOpen(true);
          }} aria-label={t('Search inside book')} aria-expanded={searchOpen} title={t('Search inside book')}>
            <Search size={19} aria-hidden="true" focusable={false} />
          </button>
          {canFullscreen && (
            <button className={`${styles.iconBtn} ${styles.fullscreenBtn}`} onClick={toggleFullscreen}
              aria-label={isFullscreen ? t('Exit full screen') : t('Full screen')}
              aria-pressed={isFullscreen}
              title={isFullscreen ? t('Exit full screen') : t('Full screen')}>
              {isFullscreen
                ? <Minimize size={19} aria-hidden="true" focusable={false} />
                : <Maximize size={19} aria-hidden="true" focusable={false} />}
            </button>
          )}
          <button className={styles.iconBtn} onClick={() => {
            closeSearch();
            setPlacesOpen(false);
            if (!settingsOpen) appearanceAnchorRef.current = captureReadingAnchor();
            setSettingsOpen((o) => !o);
          }}
            aria-label={t('Reading appearance')} aria-expanded={settingsOpen} title={t('Reading appearance')}>
            <SlidersHorizontal size={19} aria-hidden="true" focusable={false} />
          </button>
        </div>
      </header>

      {/* TOC drawer */}
      {tocOpen && (
        <>
          <div className={styles.tocScrim} onClick={() => setTocOpen(false)} aria-hidden="true" />
          <nav ref={tocRef} className={styles.toc} aria-label={t('Table of contents')} tabIndex={-1}>
            <div className={styles.panelHeading}>
              <p className={styles.tocHeading}>{t('Contents')}</p>
              <button className={styles.iconBtn} onClick={() => setTocOpen(false)} aria-label={t('Close')}>
                <X size={18} aria-hidden="true" focusable={false} />
              </button>
            </div>
            {canBookmark && (
              <div className={styles.contentsTabs} role="group" aria-label={t('Contents')}>
                {(['contents', 'bookmarks'] as const).map((tab) => (
                  <button key={tab} aria-pressed={contentsTab === tab} onClick={() => setContentsTab(tab)}
                    className={contentsTab === tab ? styles.choiceActive : styles.choice}>
                    {tab === 'contents' ? t('Chapters') : t('Bookmarks')}
                  </button>
                ))}
              </div>
            )}
            {canBookmark && contentsTab === 'bookmarks' ? (
              bookmarksFailed ? (
                <p className={styles.tocEmpty} role="alert">{t('Could not load your bookmarks.')}</p>
              ) : pageBookmarks.length === 0 ? (
                <p className={styles.tocEmpty}>{t('No bookmarks yet. Mark a page with the bookmark button at the top.')}</p>
              ) : (
                <ul className={styles.searchResults} role="list">
                  {pageBookmarks.map((row) => (
                    <li key={row.id} className={styles.bookmarkRow}>
                      <button className={styles.searchResult} onClick={() => goToBookmark(row)}>
                        <span className={styles.searchChapter}>
                          {[row.chapter, row.percentage === null ? '' : `${Math.round(row.percentage)}%`]
                            .filter(Boolean).join(' · ')}
                        </span>
                        <span className={styles.searchExcerpt}>{row.excerpt || t('A page without text')}</span>
                      </button>
                      <button className={styles.bookmarkRemove} disabled={bookmarkBusy}
                        onClick={() => removeBookmarkRows([row])} title={t('Remove bookmark')}
                        aria-label={t('Remove bookmark: {place}', { place: row.excerpt || row.chapter })}>
                        <Trash2 size={16} aria-hidden="true" focusable={false} />
                      </button>
                    </li>
                  ))}
                </ul>
              )
            ) : toc.length === 0 ? (
              <p className={styles.tocEmpty}>{t('No contents found.')}</p>
            ) : (
              <TocList items={toc} onPick={goToc} untitled={t('Untitled')} current={place?.href} starts={starts} />
            )}
          </nav>
        </>
      )}

      {placesOpen && (
        <>
          <div className={styles.tocScrim} onClick={closePlaces} aria-hidden="true" />
          <section ref={placesRef} id="reading-places-panel" className={styles.placesPanel}
            role="dialog" aria-modal="true" aria-labelledby="reading-places-heading" tabIndex={-1}>
            <div className={styles.panelHeading}>
              <div>
                <h2 id="reading-places-heading" className={styles.tocHeading}>{t('Reading places')}</h2>
                <p className={styles.placesIntro}>
                  {t('Go to where you are on another device. Nothing changes on that device.')}
                </p>
              </div>
              <button className={styles.iconBtn} onClick={closePlaces} aria-label={t('Close')}>
                <X size={18} aria-hidden="true" focusable={false} />
              </button>
            </div>
            {readingSources.isLoading ? (
              <p className={styles.tocEmpty} role="status">{t('Loading reading places…')}</p>
            ) : readingSources.error ? (
              <p className={styles.placesError} role="alert">{t('Could not load reading places.')}</p>
            ) : readingSources.data?.sources.length ? (
              <ul className={styles.placesList} role="list">
                {readingSources.data.sources.map((source) => {
                  const sourceTime = readingSourceTime(source.observed_at);
                  const selected = requestedSource === source.id;
                  return (
                    <li key={source.id} className={selected ? styles.placeSelected : styles.place}>
                      <div className={styles.placeHeading}>
                        <strong>{source.observation === 'resolved'
                          ? t('Other saved position') : source.label}</strong>
                        <span>{source.progress_percent == null
                          ? t('Place saved')
                          : t('{percent}% read', {
                            percent: readingSourcePercent(source.progress_percent),
                          })}</span>
                      </div>
                      <div className={styles.placeTags}>
                        {!source.resume.exact && <span>{t('Approximate')}</span>}
                        {source.provenance === 'unknown' && <span>{t('Source not recorded')}</span>}
                        {source.edition?.match === 'different' && <span>{t('Different edition')}</span>}
                      </div>
                      {sourceTime && <small>{source.observation === 'resolved'
                        ? t('Saved {time}', { time: sourceTime })
                        : t('Last reported {time}', { time: sourceTime })}</small>}
                      <button type="button" className={styles.placeOpen}
                        disabled={openingSource !== null}
                        onClick={() => void openReadingSource(source)}>
                        {openingSource === source.id ? t('Opening…') : t('Go to this place')}
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className={styles.tocEmpty}>{t('No saved reading places yet.')}</p>
            )}
            {readingSources.data?.integrations.storyteller.configured
              && readingSources.data.integrations.storyteller.reachable === false && (
                <p className={styles.placesError} role="status">
                  {t('Storyteller is configured but could not be reached.')}
                </p>
              )}
          </section>
        </>
      )}

      {previewSource && !lookupMode && (
        <div className={styles.resumeNotice} role="status">
          <span>{t('Previewing {source}. Its saved position will not change.', {
            source: previewSource.label,
          })}</span>
          <button onClick={() => {
            const rendition = renditionRef.current;
            const epubBook = bookRef.current;
            const location = rendition?.currentLocation() as any;
            const cfi = location?.start?.cfi;
            const exact = cfi && epubBook?.locations.length()
              ? epubBook.locations.percentageFromCfi(cfi) * 100
              : undefined;
            sourceModeRef.current = 'browser';
            previewingRef.current = false;
            setPreviewSource(null);
            if (cfi) persistCfi(cfi, exact);
            announce(t('Reading from here. This is now your Browser position.'));
          }}>{t('Read from here')}</button>
          <button onClick={() => setPlacesOpen(true)}>{t('Choose another place')}</button>
        </div>
      )}

      {remoteResume && !lookupMode && !requestedSource && !previewSource && (
        <div className={styles.resumeNotice} role="status">
          <button onClick={() => {
            previewingRef.current = true;
            const target = remoteResume.cfi;
            previewTargetRef.current = target;
            setRemoteResume(null);
            Promise.resolve(renditionRef.current?.display(target)).catch(() => {
              previewingRef.current = false;
              announce(t('Could not open the synced position.'));
            });
          }}>{t('Resume at {percent} from another device', { percent: `${Math.round(remoteResume.percentage)}%` })}</button>
          <button onClick={() => setRemoteResume(null)} aria-label={t('Dismiss')}>
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* It lies over the last line, so it comes and goes with the bar. */}
      {backTo && chromeVisible && !pendingSel && !activeHl && !remoteResume && !previewSource && (
        <div className={`${styles.resumeNotice} ${styles.backNotice}`}>
          <button onClick={() => {
            // Where they were reading, so from here the place counts again.
            previewingRef.current = false;
            void renditionRef.current?.display(backTo);
            setBackTo(null);
          }}><Undo2 size={17} aria-hidden="true" focusable={false} /> {t('Back to where you were')}</button>
          <button onClick={() => setBackTo(null)} aria-label={t('Dismiss')}>
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      )}

      {aloudProblem && (
        <div className={styles.resumeNotice} role="alert">
          <span>{aloudProblem === 'no-voice'
            ? t('This browser has no voice to read with.')
            : t('The voice stopped. Try another one.')}</span>
          <button onClick={() => setAloudProblem(null)} aria-label={t('Dismiss')}>
            <X size={18} aria-hidden="true" />
          </button>
        </div>
      )}

      {/* Full-book search drawer. The result excerpts are book-controlled text,
          so matching is rendered as React text + <mark>, never injected HTML. */}
      {searchOpen && (
        <>
          <div className={styles.tocScrim} onClick={closeSearch} aria-hidden="true" />
          <nav ref={searchRef} className={styles.toc} aria-label={t('Search this book')} tabIndex={-1}>
            <div className={styles.panelHeading}>
              <p className={styles.tocHeading}>{t('Search this book')}</p>
              <button className={styles.iconBtn} onClick={closeSearch} aria-label={t('Close')}>
                <X size={18} aria-hidden="true" focusable={false} />
              </button>
            </div>
            <label className={styles.searchField} htmlFor="reader-book-search">
              <span>{t('Search term')}</span>
              <input ref={searchFieldRef} id="reader-book-search" type="search"
                value={searchQuery} placeholder={t('Enter at least 2 characters')}
                onChange={(event) => setSearchQuery(event.target.value)} />
            </label>
            <p className={styles.searchStatus} role="status">
              {searching ? (
                <><span className={styles.spin}><Loader2 size={16} aria-hidden="true" focusable={false} /></span>
                  {t('Searching this book…')}</>
              ) : searchError ? searchError
                : searchComplete && searchTruncated
                  ? t('Showing the first {count} matches.', { count: Math.min(DEFAULT_HIT_CAP, searchHits.length) })
                  : searchComplete ? t('{count} matches', { count: searchHits.length }) : ''}
            </p>
            {searchComplete && searchHits.length === 0 && !searchError ? (
              <p className={styles.tocEmpty}>{t('No matches found in this book.')}</p>
            ) : searchHits.length > 0 ? (
              <ul className={styles.searchResults} role="list">
                {searchHits.map((hit, index) => (
                  <li key={`${hit.cfi}-${index}`}>
                    <button className={styles.searchResult} onClick={() => goToSearchResult(hit.cfi)}>
                      <span className={styles.searchChapter}>
                        {hit.chapter || chapterLabelForHref(hit.href, tocEntries)}
                      </span>
                      <span className={styles.searchExcerpt}>
                        {splitSearchExcerpt(hit.excerpt, searchQuery).map((part, partIndex) =>
                          part.matched
                            ? <mark key={partIndex}>{part.text}</mark>
                            : <span key={partIndex}>{part.text}</span>)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </nav>
        </>
      )}

      {/* Highlights & notes drawer (#325). Mirrors the TOC drawer's shape so the
          two read as siblings; jumping closes it, as picking a chapter does. */}
      {annOpen && (
        <>
          <div className={styles.tocScrim} onClick={() => setAnnOpen(false)} aria-hidden="true" />
          <nav ref={annRef} className={styles.toc} aria-label={t('Highlights and notes')} tabIndex={-1}>
            <div className={styles.panelHeading}>
              <p className={styles.tocHeading}>{t('Highlights and notes')}</p>
              <button className={styles.iconBtn} onClick={() => setAnnOpen(false)} aria-label={t('Close')}>
                <X size={18} aria-hidden="true" focusable={false} />
              </button>
            </div>
            {/* A note about the book needs no selection, so the way in belongs
                here rather than behind a text selection the reader has not made. */}
            <button className={styles.annNewNote} onClick={startStandaloneNote}>
              <StickyNote size={14} aria-hidden="true" focusable={false} />
              {t('Write a note')}
            </button>
            {/* A failed load is not an empty book (#2780): say it failed and
                offer the load again, instead of "No highlights yet". */}
            {annLoad === 'failed' && (
              <div className={styles.annLoadError} role="alert">
                <p>{t('Could not load highlights and notes.')}</p>
                <button
                  type="button"
                  className={styles.annRetry}
                  onClick={() => {
                    // The button unmounts as the retry starts; keep keyboard
                    // focus inside the open drawer rather than on <body>.
                    annRef.current?.focus();
                    loadAnnotationsRef.current?.();
                  }}
                >
                  {t('Try again')}
                </button>
              </div>
            )}
            {annList.length === 0 ? (
              annLoad === 'loaded' && (
                <p className={styles.tocEmpty}>
                  {t('No highlights yet. Select text in the book to make one.')}
                </p>
              )
            ) : (
              <ul role="list">
                {annRows.map(({ row, chapter }, index) => {
                  const colour = HILITE_FILL[row.highlight_color ?? ''] ?? UNKNOWN_FILL;
                  /*
                   * A standalone note is a note ABOUT the book, with no passage
                   * attached — a deliberate state, not a broken highlight.
                   * Without this it renders as a defective one: the jump greyed
                   * out with "This highlight has no saved position", and
                   * "(no text captured)" where the quote goes. Both sentences
                   * are true of a highlight whose anchor was destroyed and
                   * false of a note that never had one, and the reader cannot
                   * tell the difference from the row.
                   */
                  const unanchored = row.position_type === 'unanchored';
                  const jumpable = !unanchored && !!row.cfi_range;
                  return (
                    <li key={row.annotation_id} className={styles.annItem}>
                      {chapter && chapter !== annRows[index - 1]?.chapter && <p className={styles.annChapter}>{chapter}</p>}
                      <button
                        className={styles.annJump}
                        onClick={() => goToAnnotation(row)}
                        disabled={!jumpable}
                        title={jumpable ? t('Go to this highlight')
                          : unanchored ? t('A note about the book, not tied to a passage')
                          : needsPlacing(row) ? t('Location unavailable')
                          : t('This highlight has no saved position')}
                      >
                        {/* No colour bar on an unanchored note: there is no
                            highlighted passage for a colour to refer to. */}
                        {!unanchored && (
                          <span className={styles.annBar} style={{ background: colour }} aria-hidden="true" />
                        )}
                        <span className={styles.annBody} id={`${annotationDescriptionId}-${index}`}>
                          {!unanchored && (
                            <span className={styles.annQuote}>
                              {row.highlighted_text || t('(no text captured)')}
                            </span>
                          )}
                          {row.note_text && (
                            <span className={styles.annNote}>
                              <StickyNote size={12} aria-hidden="true" focusable={false} />
                              {row.note_text}
                            </span>
                          )}
                          {/*
                            * Which device made it. Matters to a reader who syncs
                            * one, because it explains why some rows cannot be
                            * jumped to.
                            *
                            * Prefer the device's own label over the raw `source`
                            * slug — "Kobo Clara" is what the reader named it;
                            * "kobo" is what our schema calls it. Falls back to
                            * the kind of source when the id does not resolve.
                            */}
                          {(() => {
                            const shown = madeOn(row);
                            return shown ? <span className={styles.annSource}>{shown}</span> : null;
                          })()}
                          {annPlaced && !row.cfi_range && needsPlacing(row) && (
                            <span className={styles.annNote}>{t('Location unavailable')}</span>
                          )}
                        </span>
                      </button>
                      <button type="button" className={styles.annEdit}
                        aria-describedby={`${annotationDescriptionId}-${index}`}
                        onClick={() => editAnnotation(row)} title={t('Edit')} aria-label={t('Edit')}>
                        <Pencil size={16} aria-hidden="true" focusable={false} />
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </nav>
        </>
      )}

      {settingsOpen && (
        <>
          <div className={`${styles.tocScrim} ${styles.settingsScrim}`} onClick={() => setSettingsOpen(false)} aria-hidden="true" />
          <div ref={settingsRef} className={styles.settingsPanel} role="dialog" aria-modal="true"
            aria-labelledby="reader-appearance-title" tabIndex={-1}>
            <div className={styles.panelHeading}>
              <h2 id="reader-appearance-title">{t('Reading appearance')}</h2>
              <button className={styles.iconBtn} onClick={() => setSettingsOpen(false)} aria-label={t('Close')}>
                <X size={18} aria-hidden="true" focusable={false} />
              </button>
            </div>
            {/* A phone's bar has no room for its button. */}
            {canReadAloud && rendered && (
              <button className={`${styles.choice} ${styles.aloudChoice}`} onClick={() => {
                setSettingsOpen(false); readAloud();
              }}>
                <Headphones size={17} aria-hidden="true" focusable={false} /> {t('Read aloud')}
              </button>
            )}
            <fieldset className={styles.settingGroup}>
              <legend>{t('Page theme')}</legend>
              <div className={`${styles.themeChoices} ${styles.pageThemes}`}>
                {([
                  ['light', Sun, t('Light')], ['sepia', Coffee, t('Sepia')],
                  ['dark', Moon, t('Dark')], ['black', MoonStar, t('Black')],
                ] as const).map(([value, Icon, label]) => (
                  <button key={value} className={theme === value ? styles.choiceActive : styles.choice}
                    aria-pressed={theme === value} onClick={() => {
                      setTheme(value); persistSetting('theme', READER_TO_THEME[value]);
                    }}>
                    <Icon size={17} aria-hidden="true" focusable={false} /> {label}
                  </button>
                ))}
              </div>
            </fieldset>
            {([
              ['font-size', t('Font size'), fontPct, FONT_MIN, FONT_MAX, '%', setFontPct, 'fontSize'],
              ['page-margin', t('Page margins'), margin, 0, 80, '', setMargin, 'margin'],
              ['line-height', t('Line height'), lineHeight, 100, 220, '%', setLineHeight, 'lineHeight'],
            ] as const).map(([key, label, value, min, max, unit, setter, settingKey]) => (
              <label key={key} className={styles.settingField} htmlFor={`reader-${key}`}>
                <span>{label} <output>{value}{unit}</output></span>
                <input id={`reader-${key}`} type="range" min={min} max={max}
                  step={key === 'page-margin' ? 4 : key === 'font-size' ? 5 : 10}
                  value={value} onChange={(e) => {
                    const next = Number(e.target.value);
                    setter(next);
                    persistSetting(settingKey, next as never);
                  }} />
              </label>
            ))}
            <label className={styles.settingField}>
              <span>{t('Font family')}</span>
              {fontsError && <span role="status">{t('Could not load reader fonts.')}</span>}
              <select value={fontFamily} onChange={(e) => {
                const value = e.target.value as ReaderSettings['font'];
                setFontFamily(value); persistSetting('font', value);
              }}>
                {fontChoices.map(font => <option key={font.id} value={font.id}>
                  {font.builtin ? t(font.label) : font.label}
                </option>)}
              </select>
            </label>
            {!fixedLayout && (
              <fieldset className={styles.settingGroup}>
                <legend>{t('Moving through the book')}</legend>
                <div className={styles.themeChoices}>
                  {([
                    ['pages', t('Turn pages')],
                    ['scroll', t('Scroll')],
                  ] as const).map(([value, label]) => (
                    <button key={value} className={flow === value ? styles.choiceActive : styles.choice}
                      aria-pressed={flow === value}
                      onClick={() => {
                        setFlow(value);
                        persistSetting('flow', value);
                      }}>
                      {label}
                    </button>
                  ))}
                </div>
              </fieldset>
            )}
            {!scrolls && <fieldset className={`${styles.settingGroup} ${styles.needsTwoPages}`}>
              <legend>{t('Columns')}</legend>
              <div className={styles.themeChoices}>
                {([
                  ['nonespread', t('One column')],
                  ['spread', t('Two columns')],
                ] as const).map(([value, label]) => (
                  <button key={value}
                    className={spread === value ? styles.choiceActive : styles.choice}
                    aria-pressed={spread === value}
                    onClick={() => {
                      setSpread(value);
                      persistSetting('spread', value);
                    }}>
                    {label}
                  </button>
                ))}
              </div>
            </fieldset>}
            {!fixedLayout && (
              <fieldset className={`${styles.settingGroup} ${styles.lineWidthChoice}`}>
                <legend>{t('Line width')}</legend>
                <div className={styles.themeChoices}>
                  {([
                    ['comfortable', t('Comfortable')],
                    ['full', t('Full width')],
                  ] as const).map(([value, label]) => (
                    <button key={value}
                      className={lineWidth === value ? styles.choiceActive : styles.choice}
                      aria-pressed={lineWidth === value}
                      onClick={() => {
                        setLineWidth(value);
                        persistSetting('lineWidth', value);
                      }}>
                      {label}
                    </button>
                  ))}
                </div>
              </fieldset>
            )}
            {!fixedLayout && (
              <fieldset className={styles.settingGroup}>
                <legend>{t('Text alignment')}</legend>
                <div className={styles.themeChoices}>
                  {([
                    ['book', t('As in the book')],
                    ['left', t('Left')],
                    ['justify', t('Justified')],
                  ] as const).map(([value, label]) => (
                    <button key={value} className={align === value ? styles.choiceActive : styles.choice}
                      aria-pressed={align === value}
                      onClick={() => {
                        setAlign(value);
                        persistSetting('align', value);
                      }}>
                      {label}
                    </button>
                  ))}
                </div>
              </fieldset>
            )}
          </div>
        </>
      )}

      {/* Viewer + page-turn zones */}
      <div className={[styles.stage, columnWidth && styles.stageNarrow, scrolls && styles.stageScrolls,
        coarsePointer && !chromeVisible && styles.stageQuiet].filter(Boolean).join(' ')}
        onWheel={(event) => {
          // Beside a narrow page the wheel would otherwise do nothing.
          if (scrollBox && !viewerRef.current?.contains(event.target as Node)) scrollBox.scrollBy({ top: event.deltaY });
        }}>
        <button className={`${styles.navZone} ${styles.navLeft}`}
          onClick={() => turnFromArrow(goLeft)} aria-label={leftLabel}>
          <ChevronLeft size={28} aria-hidden="true" focusable={false} />
        </button>
        <div ref={viewerRef} className={styles.viewer}
          style={columnWidth ? { flexBasis: columnWidth } : undefined} />
        <button className={`${styles.navZone} ${styles.navRight}`}
          onClick={() => turnFromArrow(goRight)} aria-label={rightLabel}>
          <ChevronRight size={28} aria-hidden="true" focusable={false} />
        </button>
        {coarsePointer && rendered && !renderError && !scrolls && (
          <ReaderTouchLayer renditionRef={renditionRef} selectionRef={touchSelectionRef}
            onTap={onTouchTap} onTurn={turnFromTouch} />
        )}
        {/* Inside the box that scrolls, so that a finger on any of it moves the page. */}
        {scrollBox && !renderError && createPortal(
          <>
            {coarsePointer && (
              <div className={styles.touchRide}>
                <ReaderTouchLayer renditionRef={renditionRef} selectionRef={touchSelectionRef} scrolls
                  onTap={onTouchTap} onTurn={turnFromTouch} />
              </div>
            )}
            {linkTargets}
            {chapterBefore && (
              <div className={styles.chapterBefore}>
                <button className={styles.choice} onClick={openChapterBefore}>
                  <ChevronLeft size={17} aria-hidden="true" focusable={false} /> {t('Previous chapter')}
                </button>
              </div>
            )}
          </>, scrollBox)}

        {!rendered && !renderError && (
          <div className={styles.viewerOverlay}>
            <span className={styles.spin}><Loader2 size={32} /></span>
          </div>
        )}
        {renderError && (
          <div className={styles.viewerOverlay}>
            <EmptyState message={renderError} />
          </div>
        )}
      </div>

      {/*
        * Hit targets for the links on the visible page, in the APP's document.
        * They exist because nothing inside the book frame can intercept a link
        * activation in WebKit (see the measurement table above). Sitting on top
        * of the frame, they also mean the activation never reaches it at all.
        */}
      {!scrollBox && linkTargets}

      {/* Footnote / endnote sheet. Bottom-anchored so a thumb can reach it. */}
      {note && (
        <>
          <div className={styles.tocScrim} onClick={closeNote} aria-hidden="true" />
          <div ref={noteSheetRef} className={styles.noteSheet} role="dialog" aria-modal="true"
            aria-label={t('Note')} tabIndex={-1} data-testid="reader-note-sheet">
            <div className={styles.noteSheetHead}>
              <span className={styles.noteSheetTitle}>
                {note.label ? t('Note {label}', { label: note.label }) : t('Note')}
              </span>
              <button className={styles.iconBtn} onClick={closeNote} aria-label={t('Close')}>
                <X size={20} aria-hidden="true" focusable={false} />
              </button>
            </div>
            <div className={styles.noteSheetBody} role="region" aria-label={t('Note')} tabIndex={0}
              dangerouslySetInnerHTML={{ __html: note.html }} />
            <div className={styles.noteSheetActions}>
              <Button variant="primary" onClick={() => {
                const target = note.target;
                closeNote();
                displayInBook(target, target.split('#')[0]);
              }}>{t('Go to note')}</Button>
            </div>
          </div>
        </>
      )}

      {/* Highlight color popover for the current selection */}
      {pendingSel && (
        <div ref={popRef} className={coarsePointer ? `${styles.hilitePop} ${styles.hilitePopTouch}` : styles.hilitePop}
          style={coarsePointer ? undefined : pendingSel.at}
          role="dialog" aria-modal="true"
          aria-label={t('Highlight color')} tabIndex={-1}>
          <span className={styles.hiliteLabel}>{t('Highlight')}</span>
          {HILITE_ORDER.map((c) => (
            <button key={c} className={styles.hiliteSwatch} style={{ background: HILITE_FILL[c] }}
              onClick={() => { void createHighlight(c); }} aria-label={colorLabel(c)} title={colorLabel(c)} />
          ))}
          <button className={styles.hiliteNote} onClick={startNoteForSelection} title={t('Add note')}>
            <StickyNote size={15} aria-hidden="true" focusable={false} />
            <span>{t('Add note')}</span>
          </button>
          {isLookupText(pendingSel.text) && (
            <button className={styles.hiliteNote} onClick={lookUpSelection}>
              <BookA size={15} aria-hidden="true" focusable={false} />
              <span>{t('Look up')}</span>
            </button>
          )}
          {coarsePointer && pendingSel.text && <SelectionCopy key={pendingSel.cfiRange} text={pendingSel.text} />}
          <button className={styles.hiliteCancel} onClick={closePendingSel} aria-label={t('Cancel')}>
            <X size={16} aria-hidden="true" focusable={false} />
          </button>
        </div>
      )}

      {lookup && <WordLookup {...lookup} onClose={closeLookup} />}

      {/* Edit/remove popover for a tapped existing highlight (#782).
          Swatches recolor (PATCH); the Remove button deletes (DELETE) + unpaints. */}
      {activeHl && (
        <div ref={hlPopRef}
          className={`${styles.hilitePop} ${coarsePointer ? styles.hilitePopTouch : ''} ${activeHl.note || activeMadeOn ? styles.hilitePopStack : ''}`}
          role="dialog" aria-modal="true" aria-label={t('Highlight color')} tabIndex={-1}>
          <span className={styles.hiliteLabel}>{t('Highlight')}</span>
          {HILITE_ORDER.map((c) => (
            <button key={c} className={styles.hiliteSwatch} style={{ background: HILITE_FILL[c] }}
              onClick={() => recolorHighlight(c)}
              aria-pressed={activeHl.color === c} aria-label={colorLabel(c)} title={colorLabel(c)} />
          ))}
          <button className={styles.hiliteNote} onClick={startNoteForHighlight}
            title={activeHl.note ? t('Edit note') : t('Add note')}>
            <StickyNote size={15} aria-hidden="true" focusable={false} />
            <span>{activeHl.note ? t('Edit note') : t('Add note')}</span>
          </button>
          <button className={styles.hiliteRemove} onClick={removeHighlight} title={t('Remove highlight')} aria-label={t('Remove highlight')}>
            <Trash2 size={15} aria-hidden="true" focusable={false} />
            <span>{t('Remove highlight')}</span>
          </button>
          <button className={styles.hiliteCancel} onClick={() => setActiveHl(null)} aria-label={t('Cancel')}>
            <X size={16} aria-hidden="true" focusable={false} />
          </button>
          {/* Reveal the note on tap, so reading one costs nothing (#325). */}
          {activeHl.note && <p className={styles.hiliteNoteText}>{activeHl.note}</p>}
          {activeMadeOn && <p className={`${styles.hiliteNoteText} ${styles.hiliteMadeOn}`}>{t('From {device}', { device: activeMadeOn })}</p>}
        </div>
      )}

      {/* Note composer — create (highlight + note in one write) or edit (#325). */}
      {composer && (
        <div ref={notePopRef} className={styles.notePop} role="dialog" aria-modal="true"
          aria-label={composer.mode === 'standalone' ? t('Write a note')
            : composer.mode === 'create' ? t('Add note') : t('Edit note')} tabIndex={-1}>
          <div className={styles.noteHead}>
            <span className={styles.hiliteLabel}>
              {composer.mode === 'standalone' ? t('Write a note')
                : composer.mode === 'create' ? t('Add note') : t('Edit note')}
            </span>
            <button className={styles.hiliteCancel} onClick={() => setComposer(null)} aria-label={t('Cancel')}>
              <X size={16} aria-hidden="true" focusable={false} />
            </button>
          </div>
          {composer.mode === 'create' && composer.text && (
            <p className={styles.noteQuote}>{composer.text}</p>
          )}
          {composer.mode === 'create' && (
            <div className={styles.noteColors} role="group" aria-label={t('Highlight color')}>
              {HILITE_ORDER.map((c) => (
                <button key={c} className={styles.hiliteSwatch} style={{ background: HILITE_FILL[c] }}
                  disabled={composerSaving}
                  onClick={() => setComposer((s) => (s ? { ...s, color: c } : s))}
                  aria-pressed={composer.color === c} aria-label={colorLabel(c)} title={colorLabel(c)} />
              ))}
            </div>
          )}
          <textarea ref={noteFieldRef} className={styles.noteInput} rows={3}
            value={composer.note} aria-label={t('Note')} placeholder={t('Write a note…')}
            readOnly={composerSaving}
            onChange={(e) => setComposer((s) => (s ? { ...s, note: e.target.value } : s))}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); saveNote(); }
            }} />
          <div className={styles.noteActions}>
            {composer.mode === 'edit' && (composer.unanchored || composer.note.trim() !== '') && (
              <button className={styles.hiliteRemove} onClick={removeNote} title={t('Remove note')}>
                <Trash2 size={15} aria-hidden="true" focusable={false} />
                <span>{t('Remove note')}</span>
              </button>
            )}
            <Button variant="primary" className={styles.noteSave} onClick={saveNote}
              aria-disabled={composerSaving || undefined} aria-busy={composerSaving || undefined}>
              {t('Save note')}
            </Button>
          </div>
        </div>
      )}

      {/* The line keeps its height while empty, so the page never re-flows when it fills. */}
      <div className={`${styles.placeLine} ${chromeVisible && progressKnown ? styles.placeLineSlides : ''}`}>
        <span className={styles.placeTitle}>{place?.title}</span>
        {progressKnown && (
          <ReaderSlider progress={progress} shown={chromeVisible} chapters={chapters} onJump={goToPart} />
        )}
        <span className={styles.placeCount}>
          <span className={styles.placeLeft}>
            {place?.left == null ? '' : place.left === 0 ? t('Last page of chapter')
              : place.left === 1 ? t('1 page left in chapter')
                : t('{count} pages left in chapter', { count: place.left })}
            {place?.left != null && progressKnown && ' · '}
          </span>
          {progressKnown && `${progress}%`}
        </span>
      </div>

      {/* Progress (SC 4.1.2: a named progressbar, not an aria-hidden bar). */}
      <div className={styles.progressBar} role="progressbar"
        aria-label={t('Reading progress')}
        aria-valuenow={Math.round(progress)} aria-valuemin={0} aria-valuemax={100}
        aria-valuetext={t('{pct}% read', { pct: Math.round(progress) })}>
        <div className={styles.progressFill} style={{ transform: `scaleX(${progress / 100})` }} />
      </div>
    </div>
  );
}
