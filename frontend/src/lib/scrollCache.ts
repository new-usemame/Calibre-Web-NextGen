/* In-memory catalog scroll/state cache.
 *
 * The library/browse grid is an accumulating "Load more" list scrolled on the
 * window. When you open a book and press Back, wouter remounts the catalog fresh
 * — losing the loaded pages and the scroll position (#578). Browsers can't
 * restore scroll here because the content is fetched client-side and isn't in the
 * DOM at restore time.
 *
 * So we stash the catalog's render-relevant state (loaded pages + filters +
 * scrollY) in a module-level Map keyed by route, and rehydrate it on remount.
 * It's in-memory (not sessionStorage): it survives client-side back/forward
 * within the SPA session — the exact case that broke — without serialization
 * cost or storage limits, and is intentionally dropped on a full page reload
 * (where a top-of-page start is expected). Bounded so a long session can't grow
 * it without limit.
 */
import type { Book, ReadingStatus } from './api';
import { useSyncExternalStore } from 'react';

export interface CatalogSnapshot {
  resetKey: string;      // filter/sort signature the pages were loaded under
  page: number;          // highest page loaded
  total?: number;        // server count when these pages were accumulated (#2353)
  books: Book[];         // the accumulated grid
  scrollY: number;       // window scroll offset when the user left
  search: string;
  searchInput: string;
  sort: string;
  readFilter: string;
  /** True when only the server can decide what belongs in this listing — a
   *  search, an entity page, a discovery view, or the saved default filter.
   *  An edit can change membership there, so the snapshot is dropped rather
   *  than patched (see applyBookEditToCache). */
  membershipFiltered: boolean;
  /** What this listing asks of a reader's own state (see booksAfterState). */
  stateFilter?: StateFilter;
  /** The page size the pages were loaded at, and the density|rows choice it came
   *  from. Restoring at this size keeps resetKey matching even when the restored
   *  grid measures a column fewer or more (#2903). */
  perPage?: number;
  layoutChoice?: string;
  /** Saved in pages mode: `books` is one page, not everything up to `page` (#1625). */
  paged?: boolean;
}

const _cache = new Map<string, CatalogSnapshot>();
const _MAX = 12;         // keep the dozen most-recent catalog views
let accountGeneration = 0;
const coverReads = new Map<number, symbol>();
const coverListeners = new Set<() => void>();
const subscribeCover = (listener: () => void) => {
  coverListeners.add(listener);
  return () => { coverListeners.delete(listener); };
};
const notifyCover = () => coverListeners.forEach((listener) => listener());

/** Subscribe as well as reading at mount: Back can happen while the fresh
 * viewer-specific cover is still being fetched. React checks the snapshot
 * again on subscription, so it also catches a read completed during mount. */
export function useCatalogCoverSnapshot(key: string): Book[] | undefined {
  const read = () => _cache.get(key)?.books;
  return useSyncExternalStore(subscribeCover, read, read);
}

/** Fetch only when an accumulated page actually holds this book. The callback
 * must return a fresh viewer URL, not the shared-cover mutation response (which
 * cannot account for a personal override). Failure drops only affected views.
 * A committed mutation remains successful even when this follow-up read fails. */
export async function refreshCatalogCover(id: number, read: () => Promise<string | null>): Promise<void> {
  if (![..._cache.values()].some((snap) => snap.books.some((book) => book.id === id))) return;
  const generation = accountGeneration;
  const request = Symbol();
  coverReads.set(id, request);
  const current = () => generation === accountGeneration && coverReads.get(id) === request;
  try {
    const coverUrl = await read();
    if (!current()) return;
    for (const snap of _cache.values()) {
      if (snap.books.some((book) => book.id === id)) {
        snap.books = snap.books.map((book) => book.id === id ? { ...book, cover_url: coverUrl } : book);
      }
    }
  } catch {
    if (!current()) return;
    for (const [key, snap] of _cache) {
      if (snap.books.some((book) => book.id === id)) _cache.delete(key);
    }
  } finally {
    if (current()) {
      coverReads.delete(id);
      notifyCover();
    }
  }
}

export function saveCatalog(key: string, snap: CatalogSnapshot): void {
  // Refresh recency (Map preserves insertion order → re-insert to move to end).
  _cache.delete(key);
  _cache.set(key, snap);
  while (_cache.size > _MAX) {
    const oldest = _cache.keys().next().value as string | undefined;
    if (oldest === undefined) break;
    _cache.delete(oldest);
  }
}

export function loadCatalog(key: string): CatalogSnapshot | undefined {
  return _cache.get(key);
}

/** Drop every route snapshot at an account boundary. Catalogue keys are route-
 * scoped, not user-scoped, so retaining them across an in-place login could
 * render the previous account's accumulated My Library cards before a refetch. */
export function clearCatalogCache(): void {
  accountGeneration += 1;
  coverReads.clear();
  _cache.clear();
  notifyCover();
}

/** Drop a book from every cached snapshot — call when a book is deleted so a
 *  later scroll-restore can't resurrect it as a ghost card that 404s on click
 *  (#578). A re-fetch would still contain it on pages we don't re-request, so we
 *  evict it from the snapshots directly. */
export function removeBookFromCache(id: number): void {
  for (const snap of _cache.values()) {
    const filtered = snap.books.filter((b) => b.id !== id);
    if (filtered.length !== snap.books.length) snap.books = filtered;
  }
}

/** Apply a metadata EDIT to the cached snapshots. An edit is not a delete: the
 *  book still exists, so removeBookFromCache is the wrong tool for it (#1169).
 *  Evicting an edited book leaves it to the refetch to reappear, and the grid's
 *  merge only upserts or appends — so a book that was first in the listing came
 *  back as the last card of everything loaded, which from the top of the grid
 *  reads as "it disappeared".
 *
 *  Where membership is fixed (the plain library), patch the book in place: the
 *  card shows the edit immediately and keeps its position, including on pages
 *  the catalog won't re-request. Where only the server can decide membership
 *  (search / entity / discovery / saved filter), the edit may genuinely have
 *  moved the book out of the listing and no client-side merge can tell — drop
 *  that snapshot so the view rebuilds from page 1 on the next visit. */
export function applyBookEditToCache(id: number, patch: Partial<Book>): void {
  for (const [key, snap] of [..._cache]) {
    if (snap.membershipFiltered) {
      _cache.delete(key);
      continue;
    }
    const current = snap.books.find((b) => b.id === id);
    if (!current) continue;
    // Patching in place keeps the card where the user left it, which is right
    // only while the edit can't have moved it. Sorting by a field the edit
    // changed does move it, and an upsert can't relocate a row — so drop the
    // snapshot and let the next visit rebuild in the server's order.
    if (reordersUnder(snap.sort, current, patch)) {
      _cache.delete(key);
      continue;
    }
    snap.books = snap.books.map((b) => (b.id === id ? { ...b, ...patch } : b));
  }
}

/** The part of a card that is this reader's own: a click changes it, and nothing else about the book. */
export type ReaderState = Partial<Pick<Book, 'read' | 'read_status' | 'in_progress' | 'favorited' | 'personal_rating'>>;

export interface StateFilter {
  /** The read/unread control, or the saved default view's own read status. */
  read?: string;
  favorites?: boolean;
  /** Filtered or sorted by the reader's rating, where a new score moves the book. */
  rating?: boolean;
}

function readFits(filter: string | undefined, status: ReadingStatus | undefined): boolean {
  if (!filter || filter === 'all' || !status) return true;
  if (filter === 'read' || filter === 'finished') return status === 'finished';
  // As the server counts it: a book being read is still unread.
  if (filter === 'unread') return status === 'unread' || status === 'in_progress';
  return status === filter;
}

/** The loaded list after one book was marked, starred or rated: patched where it stands, or taken out when
 *  it no longer fits. Null when the book may now belong somewhere in this list that only the server knows. */
export function booksAfterState(books: Book[], id: number, state: ReaderState, filter: StateFilter = {}): Book[] | null {
  if (filter.rating && 'personal_rating' in state) return null;
  const fits = readFits(filter.read, state.read_status) && !(filter.favorites && state.favorited === false);
  if (books.some((book) => book.id === id)) {
    return fits ? books.map((book) => (book.id === id ? { ...book, ...state } : book)) : books.filter((book) => book.id !== id);
  }
  const asked = (filter.read && filter.read !== 'all' && state.read_status) || (filter.favorites && state.favorited);
  return asked && fits ? null : books;
}

const stateListeners = new Set<(id: number, state: ReaderState) => void>();

/** The catalog on screen; the ones left behind are patched in their snapshots. */
export function onReaderStateChange(listener: (id: number, state: ReaderState) => void): () => void {
  stateListeners.add(listener);
  return () => { stateListeners.delete(listener); };
}

export function applyReaderState(id: number, state: ReaderState): void {
  for (const [key, snap] of [..._cache]) {
    const books = booksAfterState(snap.books, id, state, snap.stateFilter);
    if (books) snap.books = books; else _cache.delete(key);
  }
  stateListeners.forEach((listener) => listener(id, state));
}

/** Which list-item field each sort is keyed on. Sorts that are absent here —
 *  date added (the default), and anything not derived from editable metadata —
 *  can't be perturbed by a metadata edit. */
const SORT_KEY_FIELDS: Record<string, readonly (keyof Book)[]> = {
  abc: ['title'], zyx: ['title'],
  authaz: ['authors'], authza: ['authors'],
  seriesaz: ['series', 'series_index', 'title'], seriesza: ['series', 'series_index', 'title'],
  seriesasc: ['series', 'series_index'], seriesdesc: ['series', 'series_index'],
};

/** Sorts keyed on a field the list item doesn't carry, so "did it change?" is
 *  unanswerable here. Publication date is editable, so assume it moved. */
const OPAQUE_SORT_KEYS = new Set(['pubnew', 'pubold']);

function reordersUnder(sort: string, current: Book, patch: Partial<Book>): boolean {
  if (OPAQUE_SORT_KEYS.has(sort)) return true;
  return (SORT_KEY_FIELDS[sort] ?? []).some((field) => {
    if (!(field in patch)) return false;
    const before = current[field];
    const after = patch[field];
    if (Array.isArray(before) || Array.isArray(after)) {
      const a = Array.isArray(before) ? before : [];
      const b = Array.isArray(after) ? after : [];
      return a.length !== b.length || a.some((v, i) => v !== b[i]);
    }
    return before !== after;
  });
}
