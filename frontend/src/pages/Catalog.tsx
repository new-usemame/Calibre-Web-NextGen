import { useShelfDragSelection } from '../components/ShelfDrag';
import { readGuestCustomFields, readGuestCustomLabels, customFieldsForSave, GUEST_CUSTOM_FIELDS_KEY, GUEST_CUSTOM_LABELS_KEY } from '../lib/customColumnDisplay';
import { useState, useEffect, useLayoutEffect, useRef, useCallback } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Link, useSearch, useLocation } from 'wouter';
import {
  SlidersHorizontal, ListChecks, CircleCheck, CircleAlert, RefreshCw, UploadCloud, LayoutGrid,
  List, Pencil, Check, X, Trash2, Merge,
} from 'lucide-react';
import { useIntersectionObserver } from '../lib/useIntersectionObserver';
import { BookCard } from '../components/BookCard';
import { BookListRow } from '../components/BookListRow';
import { useBookListView } from '../lib/useBookListView';
import type { BookExportSource } from '../components/BookListExport';
import { CardDisplayToggles, DensityChoice, PagingChoice, ViewSettingsMenu } from '../components/ViewSettingsMenu';
import { BulkBar } from '../components/BulkBar';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { DiscoverSource } from '../components/DiscoverSource';
import { DiscoverSection } from '../components/DiscoverSection';
import { VirtualizedGridRows } from '../components/VirtualizedGridRows';
import { usePersistentBool } from '../lib/usePersistentBool';
import { refreshLibraryViews, useGlobalLibrary, useUpdateCatalogCustomFields, useDiscoverSource, useBooks, useAdvancedSearch, useEntityList, ENTITY_PLURAL, useMe, useRenameTag, useDeleteTag, tagConflictOf, useMyLibraryRemovalImpact, useRemoveFromMyLibrary } from '../lib/queries';
import type { TagConflict } from '../lib/queries';
import type { EntityKind, ReadFilter, DiscoveryView } from '../lib/queries';
import { apiPost, apiGet, ApiError, type Book, type AdvancedSearchParams } from '../lib/api';
import { saveCatalog, loadCatalog, useCatalogCoverSnapshot, booksAfterState, onReaderStateChange, type StateFilter } from '../lib/scrollCache';
import { completeImportFromCatalog } from '../lib/uploadImportStore';
import { advanceLibraryRevision, useLibraryRevision } from '../lib/libraryRevision';
import { useNamedPreference } from '../lib/useNamedPreference';
import { useCatalogDensity } from '../lib/catalogDensity';
import { useCatalogRowsPerLoad } from '../lib/catalogRowsPerLoad';
import { pageCount, useCatalogPaging, useUrlPage } from '../lib/catalogPaging';
import { Pager } from '../components/Pager';
import { useCardDisplay } from '../lib/useCardDisplay';
import { useStickyToolbar } from '../lib/useStickyToolbar';
import { useMediaQuery } from '../lib/useMediaQuery';
import { useT } from '../lib/i18n';
import { useRangeSelection } from '../lib/useRangeSelection';
import { useAnnouncer } from '../lib/a11y/announcer';
import { measureCatalogColumnCount } from '../lib/catalogGridMeasurement';
import { MissingByAuthor } from '../components/MissingByAuthor';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Catalog.module.css';
import { advancedSearchHref } from '../lib/advancedSearchUrl';
import { canUploadBooks } from '../lib/permissions';
import {
  LIBRARY_SORT_KEY, LIBRARY_SORT_KEY_LEGACY, SERIES_SORT_OPTIONS, SORT_OPTIONS,
  READ_DATE_SORT_VALUES, defaultCatalogSort, readListSortOptions, resolveLibrarySort,
} from '../lib/bookSortOptions';

const VIEW_OPTIONS: Record<DiscoveryView, { label: string }> = {
  hot: { label: 'Hot — Most Downloaded' },
  discover: { label: 'Discover — Random Picks' },
  rated: { label: 'Top Rated' },
  favorites: { label: 'Favorites' },
  archived: { label: 'Archived' },
};

// Scroll only the filter row so restoring a choice preserves the page position.
function revealFilter(button: HTMLButtonElement) {
  const bar = button.parentElement;
  if (!bar || bar.scrollWidth <= bar.clientWidth) return;
  const start = bar.getBoundingClientRect().left + bar.clientLeft;
  const { left, right } = button.getBoundingClientRect();
  if (left < start || right > start + bar.clientWidth) {
    bar.scrollLeft += (left + right - bar.clientWidth) / 2 - start;
  }
}

const READ_FILTERS: { label: string; value: ReadFilter }[] = [
  { label: 'All', value: 'all' },
  { label: 'Unread', value: 'unread' },
  { label: 'Read', value: 'read' },
  { label: 'Currently reading', value: 'in_progress' },
  { label: 'Did not finish', value: 'did_not_finish' },
  { label: 'On hold', value: 'on_hold' },
];

// Fork #640 — the plain Library view remembers its sort order and read filter
// across full page reloads (localStorage, per browser). The in-memory scrollCache
// only survives client-side back/forward, so an F5 previously reset sort → "Newest"
// and the read filter → "All". Entity/series/discovery views keep their contextual
// defaults (#573 series-order, #498 saved view) and are intentionally excluded — a
// remembered whole-library sort must not leak into a series or author listing.
const LIBRARY_READ_FILTER_KEY = 'cwng:library-readfilter-v1';
const LIBRARY_SORT_VALUES = [...SORT_OPTIONS.map((o) => o.value), ...READ_DATE_SORT_VALUES];
const LIBRARY_READ_FILTER_VALUES: ReadFilter[] = READ_FILTERS.map((f) => f.value);

// A stored choice is honoured only if it is still a valid option; anything else
// (a stale value, a foreign key, disabled storage) safely falls back to undefined
// so the caller uses the contextual default.
function readStoredChoice<T extends string>(key: string, allowed: readonly T[]): T | undefined {
  try {
    const stored = localStorage.getItem(key) as T | null;
    return stored && allowed.includes(stored) ? stored : undefined;
  } catch { return undefined; }
}

// The sort has two keys: this build's, and the one v1 left behind. v1 was
// written on every mount rather than only when the reader used the menu, so it
// cannot vouch for the value it seeded itself with — see resolveLibrarySort.
function readStoredSort(): string | undefined {
  try {
    return resolveLibrarySort(localStorage.getItem(LIBRARY_SORT_KEY),
      localStorage.getItem(LIBRARY_SORT_KEY_LEGACY), LIBRARY_SORT_VALUES);
  } catch { return undefined; }
}

const KIND_OPTIONS: Record<EntityKind, { label: string }> = {
  author: { label: 'Author' },
  series: { label: 'Series' },
  tag: { label: 'Tag' },
  publisher: { label: 'Publisher' },
  language: { label: 'Language' },
  rating: { label: 'Rating' },
  format: { label: 'Format' },
};

// Human-facing plural labels are deliberately separate from ENTITY_PLURAL:
// route segments such as "authors" are identifiers, not gettext msgids.
const KIND_PLURAL_OPTIONS: Record<EntityKind, { label: string }> = {
  author: { label: 'Authors' },
  series: { label: 'Series' },
  tag: { label: 'Tags' },
  publisher: { label: 'Publishers' },
  language: { label: 'Languages' },
  rating: { label: 'Ratings' },
  format: { label: 'Formats' },
};

interface CatalogProps {
  /** A configured synthetic built-in tag group; never an editable tag ID. */
  tagPath?: string;
  /** When set, the catalog is scoped to books linked to this entity. */
  entityKind?: EntityKind;
  entityId?: string | number;
  /** When set, render a fixed discovery view (hot/discover/rated/favorites/archived). */
  view?: DiscoveryView;
  /** The user's saved default library view (#498): an advanced-search filter that
   *  becomes the standing contents of Your Library. It scopes the LIBRARY LISTING
   *  only — this is still the library page, with its heading, actions and Discover
   *  strip (#928). Ignored for entity/discovery views and while a search is active,
   *  which are explicit navigations away from the default view. */
  defaultFilter?: AdvancedSearchParams;
}

// Merge a freshly-fetched page into the accumulator: UPSERT existing books by id
// (a re-fetch — e.g. after restoring a scroll snapshot then react-query
// revalidates — brings updated fields, which must replace the stale copy, #578)
// and append genuinely-new ones. Add-only append would leave edited books showing
// their old title/cover after edit → Back.
function dedupAppend(prev: Book[], next: Book[]): Book[] {
  if (!next.length) return prev;
  const byId = new Map(next.map((b) => [b.id, b]));
  let changed = false;
  const merged = prev.map((b) => {
    const upd = byId.get(b.id);
    if (upd && upd !== b) { changed = true; return upd; }
    return b;
  });
  const seen = new Set(prev.map((b) => b.id));
  const fresh = next.filter((b) => !seen.has(b.id));
  if (!fresh.length && !changed) return prev;
  return [...merged, ...fresh];
}

// Manual library scan (fork #780 / #665). The new UI had no equivalent of the
// classic header's "Refresh Library" button, so users who drop new files into
// the ingest folder had no way to trigger a re-scan from the SPA. POST
// /cwa-library-refresh starts a background ingest scan (csrf-exempt, session-
// authed — note these routes are NOT under /api/v1, so apiPost/apiGet only add
// the reverse-proxy mount prefix + credentials). We then poll
// /cwa-library-refresh/messages roughly once a second until the scan posts a
// result (or the ~2min cap elapses), then invalidate the catalog/discover/about
// queries so newly-ingested books + counts surface without a manual reload.
const LIBRARY_REFRESH_POLL_MS = 1000;
const LIBRARY_REFRESH_MAX_MS = 120000;

function useLibraryRefresh() {
  const qc = useQueryClient();
  const [state, setState] = useState<'idle' | 'pending' | 'success' | 'busy' | 'error' | 'timeout'>('idle');
  const refresh = () => setState('pending');

  useEffect(() => {
    if (state === 'idle') return;
    if (state !== 'pending') {
      const timer = setTimeout(() => setState('idle'), 3000);
      return () => clearTimeout(timer);
    }

    const controller = new AbortController();
    const { signal } = controller;
    let pollTimer: ReturnType<typeof setTimeout>;
    const deadline = setTimeout(() => setState('timeout'), LIBRARY_REFRESH_MAX_MS);

    async function poll() {
      try {
        const res = await apiGet<{ messages: string[]; status?: 'success' | 'busy' | 'error' }>(
          '/cwa-library-refresh/messages', { signal },
        );
        if (signal.aborted) return;
        if (res.messages.length) {
          setState(res.status ?? 'success');
          // New arrivals can shift every page, even after a partial scan.
          void refreshLibraryViews(qc);
          return;
        }
      } catch {
        // Retry transient poll errors until the deadline.
      }
      if (!signal.aborted) pollTimer = setTimeout(poll, LIBRARY_REFRESH_POLL_MS);
    }

    void apiPost('/cwa-library-refresh', undefined, { signal }).then(() => {
      if (!signal.aborted) pollTimer = setTimeout(poll, LIBRARY_REFRESH_POLL_MS);
    }).catch(() => {
      if (!signal.aborted) setState('error');
    });
    return () => {
      controller.abort();
      clearTimeout(deadline);
      clearTimeout(pollTimer);
    };
  }, [state, qc]);

  const t = useT();
  const message = state === 'success' ? t('Library refreshed')
    : state === 'busy' ? t('Library refresh already in progress')
    : state === 'timeout' ? t('Library refresh timed out')
    : state === 'error' ? t('Library refresh failed') : '';
  return { isRefreshing: state === 'pending', success: state === 'success', message, refresh };
}

export function Catalog({ entityKind, entityId, view, defaultFilter, tagPath }: CatalogProps) {
  const me = useMe().data;
  const discoverSource = useDiscoverSource(view === 'discover');
  const discoverIdentity = view === 'discover' ? `${discoverSource.data?.source ?? ''}:${discoverSource.data?.available ?? ''}` : '';
  const revision = useLibraryRevision();
  const libraryScope = `${me?.id ?? 'guest'}:${me?.library_mode ?? 'monolibrary'}:${revision}`;
  const t = useT();
  const announce = useAnnouncer();
  const libraryRefresh = useLibraryRefresh();
  const qc = useQueryClient();
  const filtered = !!entityKind;
  const isView = !!view;
  // "Show all books" — a per-visit escape from the saved default view. A standing
  // filter that hides books with no way out is a trap; clearing it for good stays
  // on the Advanced-search page that set it.
  const [showingAll, setShowingAll] = useState(false);
  const isSeries = entityKind === 'series';
  const renameTag = useRenameTag(entityId ?? '');
  const deleteTag = useDeleteTag(entityId ?? '');
  const [, navigate] = useLocation();
  const [renamingTag, setRenamingTag] = useState(false);
  const [tagNameDraft, setTagNameDraft] = useState('');
  const [tagRenameError, setTagRenameError] = useState('');
  // The tag a rename collided with. Set means "offer to merge", not "failed".
  const [tagMergeTarget, setTagMergeTarget] = useState<TagConflict | null>(null);
  const [deletingTag, setDeletingTag] = useState(false);
  const [tagDeleteError, setTagDeleteError] = useState('');
  // Series views expose two extra series-order options and default to ascending
  // series order so the list reads 1, 2, 3… instead of newest-first (#573).
  const readerSorts = SORT_OPTIONS.filter(option => !option.value.startsWith('rating') || (me && !me.role.anonymous));
  // Inside one series every book shares its name, so sorting by it says nothing.
  const sortOptions = isSeries
    ? [...SERIES_SORT_OPTIONS, ...readerSorts.filter((option) => !['seriesaz', 'seriesza'].includes(option.value))]
    : readerSorts;
  // Library-only controls (search box, advanced link, read-status filter) are
  // hidden for both entity-scoped and discovery views.
  const hideLibraryControls = filtered || isView || tagPath !== undefined;
  // The plain Library tab — the only view whose sort/read-filter is persisted (#640),
  // and therefore the only one that opens on Recent (bookSortOptions).
  const isPlainLibrary = !filtered && !isView && tagPath === undefined;
  const defaultSort = defaultCatalogSort({ isSeries, isPlainLibrary });

  // Scroll/state restoration (#578): identity of THIS catalog instance (library
  // vs a specific entity vs a discovery view) — stable across a book → Back trip.
  const restoreKey = `catalog:${libraryScope}:${entityKind ?? ''}:${entityId ?? ''}:${view ?? ''}:${encodeURIComponent(tagPath ?? '')}`;
  // Only restore a snapshot when it's consistent with the current URL query. A
  // fresh top-bar search navigates to /?q=… on the SAME library route; a stale
  // snapshot must not be rehydrated there or it would ignore the new search
  // (Greptile #593). Entity/discovery views carry no ?q, so any snapshot applies.
  const urlQAtMount = new URLSearchParams(
    typeof window !== 'undefined' ? window.location.search : '').get('q') || '';
  // Pages instead of endless scrolling (#1625). Discover is one random sample.
  const [paging, setPaging] = useCatalogPaging();
  const paged = paging === 'pages' && view !== 'discover';
  const [urlPage, setUrlPage] = useUrlPage();
  const rawSnap = loadCatalog(restoreKey);
  const snapRef = useRef(
    (filtered || tagPath !== undefined || isView || (rawSnap?.search ?? '') === urlQAtMount)
    // The books of one page can't stand in for another, nor for a scrolled list.
    && !!rawSnap?.paged === paged && (!paged || rawSnap?.page === urlPage) ? rawSnap : undefined);
  const snap = snapRef.current;
  // True only for this first restored mount — used to stop the reset/urlQ effects
  // from clobbering the rehydrated page/filters before the user does anything.
  const restoringRef = useRef(!!snap);

  const [scrolledPage, setScrolledPage] = useState(() => (paged ? 1 : snap?.page ?? 1));
  // In pages mode the address is the only record of the page.
  const page = paged ? urlPage : scrolledPage;
  const firstPage = useCallback(() => {
    setScrolledPage(1);
    setUrlPage(1, { replace: true });
  }, [setUrlPage]);
  const [allBooks, setAllBooks] = useState<Book[]>(() => snap?.books ?? []);
  const [coverResetRevision, setCoverResetRevision] = useState(0);
  const coverSnapshot = useCatalogCoverSnapshot(restoreKey);
  const previousCoverSnapshot = useRef(coverSnapshot);
  useEffect(() => {
    const previous = previousCoverSnapshot.current;
    previousCoverSnapshot.current = coverSnapshot;
    if (previous === coverSnapshot) return;
    if (!coverSnapshot) {
      // The follow-up cover read failed. Rebuild this affected view rather
      // than restoring a cover we know was changed but cannot reconcile.
      setAllBooks([]);
      setScrolledPage(1);
      setCoverResetRevision((revision) => revision + 1);
      return;
    }
    const covers = new Map(coverSnapshot.map((book) => [book.id, book.cover_url]));
    setAllBooks((books) => books.map((book) => covers.has(book.id)
      ? { ...book, cover_url: covers.get(book.id)! } : book));
  }, [coverSnapshot]);
  const [searchInput, setSearchInput] = useState(() => snap?.searchInput ?? '');
  const [search, setSearch] = useState(() => snap?.search ?? '');
  const [sort, setSort] = useState(() =>
    snap?.sort
    ?? (isPlainLibrary ? readStoredSort() : undefined)
    ?? defaultSort);
  const [readFilter, setReadFilter] = useState<ReadFilter>(() =>
    (snap?.readFilter as ReadFilter)
    ?? (isPlainLibrary ? readStoredChoice(LIBRARY_READ_FILTER_KEY, LIBRARY_READ_FILTER_VALUES) : undefined)
    ?? 'all');

  // Recheck the active choice after translation or rotation.
  const activeFilterRef = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    const button = activeFilterRef.current;
    const bar = button?.parentElement;
    if (!button || !bar) return;
    // A keyboard user can be exploring a different choice during a resize.
    const reveal = () => revealFilter(bar.querySelector<HTMLButtonElement>('button:focus-visible') ?? button);
    reveal();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', reveal);
      return () => window.removeEventListener('resize', reveal);
    }
    const observer = new ResizeObserver(reveal);
    observer.observe(bar);
    return () => observer.disconnect();
  }, [readFilter, isView, t]);

  // Persist the Library view's sort + read filter so a full reload restores them (#640).
  // Scoped to the plain library — entity/discovery views must not overwrite the key.
  // The sort is written where the reader picks it, not from an effect on mount:
  // a key seeded by merely rendering the page records no preference, but is
  // indistinguishable from one, which is why v1 had to be superseded rather than
  // reused (LIBRARY_SORT_KEY_LEGACY).
  const chooseSort = useCallback((next: string) => {
    setSort(next);
    if (!isPlainLibrary) return;
    try { localStorage.setItem(LIBRARY_SORT_KEY, next); } catch { /* storage can be disabled */ }
  }, [isPlainLibrary]);
  useEffect(() => {
    if (!isPlainLibrary) return;
    try { localStorage.setItem(LIBRARY_READ_FILTER_KEY, readFilter); } catch { /* storage can be disabled */ }
  }, [isPlainLibrary, readFilter]);

  // Is the saved default view (#498) driving this listing? It scopes the plain
  // library only — an entity or discovery view, or a search, is an explicit
  // navigation out of it, and the saved filter carries no free-text field to
  // intersect a search with anyway. Declared here because resetKey below is part
  // of the filter identity.
  const filterActive = !!defaultFilter && !filtered && tagPath === undefined && !isView && !search && !showingAll;

  // Multi-select / bulk mode
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [selectAllBusy, setSelectAllBusy] = useState(false);
  const [bulkBusy, setBulkBusy] = useState(false);
  const [selectAllError, setSelectAllError] = useState('');
  const selectAllRequest = useRef(0);
  const toggleSelect = useRangeSelection(setSelected, allBooks.map((book) => book.id), selecting);
  useShelfDragSelection({ ids: [...selected], busy: bulkBusy || selectAllBusy, onFailed: (ids) => {
    setSelected(new Set(ids)); setSelecting(true);
  } }, `${me?.id ?? 'guest'}:${me?.library_mode ?? 'monolibrary'}:${discoverIdentity}`);

  // Quick-edit pencil on cards (fork #572) — only for users who can edit, and
  // never while multi-selecting (the whole card toggles selection then).
  const canEdit = !!me?.role?.edit;
  const canRenameTag = entityKind === 'tag' && canEdit;
  // #1288: the role is only half the gate — classic also requires the admin's
  // "Enable Uploads" switch. See lib/permissions.ts.
  const canUpload = canUploadBooks(me);
  const personalLibrary = me?.library_mode === 'personal_library';
  const removalImpact = useMyLibraryRemovalImpact();
  const removeFromLibrary = useRemoveFromMyLibrary();
  const updateCatalogCustomFields = useUpdateCatalogCustomFields();

  // Catalog-wide choices follow a signed-in account. Guests stay local-only;
  // an existing local value is adopted once when the account has no value yet.
  const catalogPreferenceError = useCallback(
    () => announce(t('Could not save.'), { assertive: true }), [announce, t]);
  const [discoverHidden, setDiscoverHidden, discoverPreferenceSaving] = useNamedPreference(
    'discover_hidden', 'cwng_discover_hidden_v1', false,
    { onError: catalogPreferenceError },
  );
  const [showHidden, setShowHidden, showHiddenPreferenceSaving] = useNamedPreference(
    'show_hidden_books', 'cwng_show_hidden_books_v1', false,
    { onError: catalogPreferenceError },
  );
  // Read/edit row (#1054), reading tags and shelf tags (#1254) on the cards.
  const cardDisplay = useCardDisplay();
  const isPhone = useMediaQuery('(max-width: 600px)');
  const { markerRef: toolbarMarkerRef, toolbarRef, listRef: listStartRef, scrollToListStart, keepPlace } = useStickyToolbar();
  // `null` means show every administrator-enabled field. Signed-in readers
  // follow their account; guest choices remain local to this browser.
  const customFieldOwner = me && !me.role?.anonymous ? me.id : 'guest';
  const customFieldPreviousOwner = useRef(customFieldOwner);
  const [visibleCustomColumnIds, setVisibleCustomColumnIds] = useState<number[] | null>(
    () => customFieldOwner === 'guest' ? readGuestCustomFields() : me?.catalog?.custom_field_ids ?? null);
  const [customFieldLabels, setCustomFieldLabels] = useState<Record<string, string>>(
    () => customFieldOwner === 'guest' ? readGuestCustomLabels() : me?.catalog?.custom_field_labels ?? {});
  useEffect(() => {
    const ownerChanged = customFieldPreviousOwner.current !== customFieldOwner;
    customFieldPreviousOwner.current = customFieldOwner;
    // Ignore intermediate save snapshots, but always clear the previous
    // reader's state when the account changes, even during an in-flight save.
    if (ownerChanged || !updateCatalogCustomFields.isPending) {
      setVisibleCustomColumnIds(customFieldOwner === 'guest'
        ? readGuestCustomFields() : me?.catalog?.custom_field_ids ?? null);
      setCustomFieldLabels(customFieldOwner === 'guest'
        ? readGuestCustomLabels() : me?.catalog?.custom_field_labels ?? {});
    }
  }, [customFieldOwner, me?.catalog?.custom_field_ids, me?.catalog?.custom_field_labels,
      updateCatalogCustomFields.isPending]);
  const { view: listView, setView: setListView, defaultView, setDefaultView } = useBookListView(
    entityKind ?? (tagPath !== undefined ? 'tag' : view ?? 'library'));
  const usesGrid = listView === 'grid';
  const [density, setDensity] = useCatalogDensity();
  const [rowsChoice, setRowsChoice] = useCatalogRowsPerLoad();
  const rowsPerLoad = Number(rowsChoice);
  const [catalogNode, setCatalogNode] = useState<HTMLElement | null>(null);
  const [gridNode, setGridNode] = useState<HTMLDivElement | null>(null);
  const [gridTop, setGridTop] = useState(0);
  const fallbackPerPage = me?.display?.books_per_page && me.display.books_per_page > 0
    ? me.display.books_per_page : 24;
  // columnCount starts as a GUESS derived from books_per_page; the real value is
  // measured off the rendered grid below. The guess and the measurement rarely
  // agree, so page 1 used to be fetched twice — once at the guessed size, then
  // again once the measurement landed, with the first response thrown away
  // (#1144). gridMeasured gates the query so only the measured size is ever
  // requested; the guess survives only as the fail-open fallback.
  const [columnCount, setColumnCount] = useState(() => Math.max(1, Math.ceil(fallbackPerPage / rowsPerLoad)));
  const [gridMeasured, setGridMeasured] = useState(false);
  // The request size is rows x the columns measured off the grid, and it is part
  // of the list's identity (resetKey), so a column count that changes while pages
  // are still loading throws the loaded list away and starts again. With 1 row
  // per load that is a loop: the page is short enough to have no vertical
  // scrollbar, loading the next row makes it overflow, the scrollbar narrows the
  // grid by a column, the size changes, the list resets to one row, the scrollbar
  // goes, the column returns, and so on (#2903). So follow the live measurement
  // while on page 1 (and until the first measurement has landed, which is what a
  // restored view needs), then hold the size page 1 used. Choosing a different
  // Rows per load or density releases it. A view restored on Back keeps the size
  // its pages were loaded at, so its resetKey still matches and the list survives
  // even when the scrollbar now costs a column.
  // A list row is short and shows one book, so a list loads a full page at least.
  const livePerPage = usesGrid
    ? rowsPerLoad * columnCount : Math.max(rowsPerLoad * columnCount, fallbackPerPage);
  const layoutChoice = `${density}|${rowsChoice}`;
  const restoredPerPage = snap?.perPage && snap.layoutChoice === layoutChoice && snap.page > 1
    ? snap.perPage : null;
  const perPageRef = useRef(restoredPerPage ?? livePerPage);
  const perPageSettledRef = useRef(restoredPerPage !== null);
  const layoutChoiceRef = useRef(layoutChoice);
  if (layoutChoiceRef.current !== layoutChoice) {
    layoutChoiceRef.current = layoutChoice;
    perPageSettledRef.current = false;
  }
  // The grid loads its second page before anyone scrolls, and that must not leave
  // the list loading in grid-sized steps. Further down, switching keeps the size,
  // because a new one would send the reader back to the top.
  const gridShown = useRef(usesGrid);
  if (gridShown.current !== usesGrid) {
    gridShown.current = usesGrid;
    if (window.scrollY < window.innerHeight / 2) perPageSettledRef.current = false;
  }
  // A library-scope or Discover-source change requests page 1 in this same render
  // (requestPage below), before setPage(1) lands, so it takes the live size now
  // rather than fetching page 1 at the held size and again at the live one.
  const previousLibraryScope = useRef(libraryScope);
  const changedLibrary = previousLibraryScope.current !== libraryScope;
  const previousDiscoverIdentity = useRef(discoverIdentity);
  const changedDiscover = previousDiscoverIdentity.current !== discoverIdentity;
  if (page === 1 || changedLibrary || changedDiscover || !perPageSettledRef.current) {
    perPageRef.current = livePerPage;
  }
  if (gridMeasured) perPageSettledRef.current = true;
  const perPage = paged ? fallbackPerPage : perPageRef.current;
  const measureGridRef = useRef<() => void>(() => {});

  useEffect(() => {
    if (!gridNode) return;
    let frame = 0;
    let cancelled = false;

    const measure = () => {
      const style = getComputedStyle(gridNode);
      const bounds = gridNode.getBoundingClientRect();
      setGridTop(bounds.top + window.scrollY);
      // A list has no columns to count, only a place on the page.
      if (!usesGrid) return;
      const nextColumnCount = measureCatalogColumnCount({
        gridTemplateColumns: style.gridTemplateColumns,
        gridWidth: bounds.width,
        minColumnWidth: Number.parseFloat(style.getPropertyValue('--catalog-grid-min')),
        columnGap: Number.parseFloat(style.columnGap),
      });
      // Zero width or an absent track list is no measurement. Keep the query
      // gate closed (until its fail-open timer) and retain the last known count;
      // a later observer/rAF/font sample can still correct it without user input.
      if (nextColumnCount !== null) {
        setColumnCount(nextColumnCount);
        setGridMeasured(true);
      }
    };
    measureGridRef.current = measure;
    const scheduleMeasure = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        measure();
      });
    };

    // ResizeObserver remains the owner of live border-box measurement. Its first
    // delivery can race Safari's resolved grid-track serialization, so every
    // delivery gets one coalesced next-frame self-heal rather than trusting that
    // delivery to be the only sample until the window changes again.
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => {
      measure();
      scheduleMeasure();
    });
    observer?.observe(gridNode);
    // Content above the grid (notably Discover and the settings disclosure) can
    // change its document offset without changing the grid's own border box.
    // Observing the stable page container keeps that cached offset current;
    // scroll handling itself remains layout-read-free.
    if (catalogNode) observer?.observe(catalogNode);

    // The first post-paint sample also keeps the fail-open path useful when
    // ResizeObserver is unavailable. Web-font completion can change usable card
    // geometry without guaranteeing another grid border-box notification.
    scheduleMeasure();
    void document.fonts?.ready.then(() => {
      if (!cancelled) scheduleMeasure();
    });

    return () => {
      cancelled = true;
      observer?.disconnect();
      cancelAnimationFrame(frame);
      if (measureGridRef.current === measure) measureGridRef.current = () => {};
    };
  }, [catalogNode, gridNode, density, usesGrid]);

  // Fail-open. The measurement needs the grid element to exist, and a first
  // attempt at this gate deadlocked: no data -> no grid -> no observer -> no
  // measurement -> query stays disabled -> no data. Rendering the loading state
  // inside the grid container (below) is what breaks that cycle, but the gate
  // must not be the only thing standing between a user and their library, so
  // any path that fails to measure within a short grace window falls back to the
  // guess and queries anyway. Recheck immediately before opening the gate so a
  // first-layout race heals even if no second observer delivery arrives. Worst
  // case is the old redundant fetch; never an empty page.
  useEffect(() => {
    if (gridMeasured) return;
    const timer = setTimeout(() => {
      measureGridRef.current();
      setGridMeasured(true);
    }, 150);
    return () => clearTimeout(timer);
  }, [gridMeasured]);

  const accTotalRef = useRef(snap?.total);
  const accKeyRef = useRef<string>(snap?.resetKey ?? '');

  // Resolve the entity's display name (for the heading) from its browse list —
  // cached when the user arrives from the browse page, a cheap fetch otherwise.
  const entityListQuery = useEntityList(filtered ? ENTITY_PLURAL[entityKind!] : '');
  const entityName = filtered
    ? entityListQuery.data?.items.find((e) => String(e.id) === String(entityId))?.name
    : undefined;
  const entityFailed = filtered && !!entityListQuery.error;
  // How many more books by this author, or in this series, are in the global library (#3442).
  const [moreHidden, setMoreHidden] = usePersistentBool('cwng:hide-more-in-global', false);
  const globalKind = entityKind === 'author' || entityKind === 'series' ? entityKind : null;
  const elsewhere = useGlobalLibrary({ page: 1, perPage: 1, filter: 'not_in_my_library',
    of: globalKind ? { kind: globalKind, id: String(entityId) } : null,
    enabled: !!globalKind && personalLibrary && !!me?.role?.browse_global });
  const more = globalKind ? elsewhere.data?.total ?? 0 : 0;
  const globalHref = `/global?${globalKind}=${encodeURIComponent(String(entityId))}`;
  const entityMissing = filtered && !entityListQuery.isPending && !!entityListQuery.data && !entityName;

  // Seed the search box from a ?q= query param (the persistent top-bar search
  // navigates here as /?q=<term>). Library view only.
  const rawSearch = useSearch();
  const urlQ = new URLSearchParams(rawSearch).get('q') || '';
  useEffect(() => {
    if (filtered || tagPath !== undefined || isView) return;
    // On the first restored mount, keep the rehydrated search rather than letting
    // the (empty) URL query clobber it (#578).
    if (restoringRef.current) return;
    setSearchInput(urlQ);
    setSearch(urlQ);
  }, [urlQ, filtered, isView, tagPath]);


  // The saved default view is part of the filter identity: turning it on/off (or
  // saving a different one) changes which books belong here, so the accumulator
  // must reset rather than append the new set onto the old (#928).
  const resetKey = [search, sort, readFilter, entityKind ?? '', entityId ?? '', view ?? '', encodeURIComponent(tagPath ?? ''), perPage, showHidden,
    filterActive ? JSON.stringify(defaultFilter) : '', libraryScope, discoverIdentity, paged].join('|');
  // What a page number counts in. An import or an edit refreshes a numbered page
  // where it is; a scrolled list has to start over, because its pages shift.
  const listKey = paged ? resetKey.replace(libraryScope, '') : resetKey;
  const [pagingKey, setPagingKey] = useState(listKey);

  useLayoutEffect(() => {
    if (!changedDiscover) return;
    previousDiscoverIdentity.current = discoverIdentity;
    // A different source is a new bulk-action scope, even while selection mode stays on.
    setSelected(new Set());
    setScrolledPage(1); setAllBooks([]); accKeyRef.current = '';
  }, [changedDiscover, discoverIdentity]);
  // Reset the request in this render. A later page cached under the new sort
  // or filter could otherwise reach the accumulator ahead of page 1.
  const requestPage = (changedLibrary && !paged) || changedDiscover || pagingKey !== listKey ? 1 : page;
  useEffect(() => {
    if (!changedLibrary) return;
    previousLibraryScope.current = libraryScope;
    if (paged) return;
    setScrolledPage(1);
    setAllBooks([]);
    accKeyRef.current = '';
  }, [changedLibrary, libraryScope, paged]);

  // Any filter change resets paging to the first page — except on the first
  // restored mount, where the rehydrated page must survive (#578).
  useEffect(() => {
    if (pagingKey === listKey) return;
    setPagingKey(listKey);
    firstPage();
  }, [pagingKey, listKey, firstPage]);

  // Clear the restoring flag after the initial URL sync effect.
  useEffect(() => {
    restoringRef.current = false;
  }, []);

  // Persist this catalog's state on unmount (e.g. navigating into a book) so a
  // later Back rehydrates the loaded pages, filters and scroll position (#578).
  // Whether this listing's contents are the server's call — a search, an entity
  // page, a discovery view or the saved default filter. Recorded on the snapshot
  // so an edit elsewhere in the app knows whether it may patch a book in place
  // or has to let the view rebuild (#1169). Computed here because this is where
  // the knowledge lives.
  const membershipFiltered = !!search || !!entityKind || tagPath !== undefined || !!view || filterActive;
  // What this listing asks of the reader's own state, so a click on one card can be settled in place.
  const stateFilter: StateFilter = {
    read: readFilter !== 'all' ? readFilter : filterActive ? defaultFilter?.read_status : undefined,
    favorites: view === 'favorites',
    rating: view === 'rated' || entityKind === 'rating' || sort.startsWith('rating'),
  };
  const persistRef = useRef({ page, books: allBooks, resetKey: accKeyRef.current, search, searchInput, sort, readFilter, membershipFiltered, stateFilter, perPage, layoutChoice, paged });
  persistRef.current = { page, books: allBooks, resetKey: accKeyRef.current, search, searchInput, sort, readFilter, membershipFiltered, stateFilter, perPage, layoutChoice, paged };
  useEffect(() => onReaderStateChange((id, state) => {
    const { books, stateFilter: filter } = persistRef.current;
    if (!booksAfterState(books, id, state, filter)) advanceLibraryRevision();
    else setAllBooks((current) => booksAfterState(current, id, state, filter) ?? current);
  }), []);

  // Track the live scroll offset in a ref. Reading window.scrollY in the unmount
  // cleanup is too late: by then the catalog has been swapped for the (shorter)
  // book page and the browser has already clamped window.scrollY down to that
  // page's max scroll — so a first-page position (nothing tall enough to survive
  // the clamp) was saved as ~0 and Back landed back at the top (#578 first-page
  // regression, reported by @KucharczykL). We record every scroll here and save
  // the tracked value; the click that triggers navigation is a discrete event,
  // so React flushes this unmount cleanup before the clamp's async scroll event,
  // and the real offset is preserved.
  const lastScrollYRef = useRef(snap?.scrollY ?? 0);
  useEffect(() => {
    const onScroll = () => { lastScrollYRef.current = window.scrollY; };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    return () => {
      const s = persistRef.current;
      saveCatalog(restoreKey, { ...s, total: accTotalRef.current, scrollY: lastScrollYRef.current });
    };
  }, [restoreKey]);

  // Restore the saved scroll position on the first mount, once the rehydrated
  // grid has painted (its height comes from the restored books, so the offset is
  // reachable). Retry briefly to cover late layout (fonts/cover boxes).
  useEffect(() => {
    const y = snap?.scrollY ?? 0;
    if (!y) return;
    let tries = 0;
    let raf = 0;
    let cancelled = false;
    const tick = () => {
      if (cancelled) return;
      window.scrollTo(0, y);
      if (++tries < 6 && Math.abs(window.scrollY - y) > 2) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    // Cancel on unmount: without this, a quick book-open right after Back keeps
    // the retry alive and scrolls the NEXT page to this offset / fights the user (#578).
    return () => { cancelled = true; cancelAnimationFrame(raf); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // A list has no columns to measure, so it doesn't wait for them.
  const gridReady = gridMeasured || !usesGrid || paged;

  // Both hooks are always called (hook order is fixed); exactly one is enabled.
  const booksQuery = useBooks({
    page: requestPage,
    perPage,
    search,
    sort,
    readFilter,
    entityKind,
    entityId,
    tagPath,
    view,
    showHidden: !hideLibraryControls && showHidden,
    enabled: !filterActive && gridReady,
  });
  // The read/unread control is an explicit user action, so it overrides the
  // read_status baked into the saved filter; sort is the library's own.
  const advParams: AdvancedSearchParams | null = filterActive && gridReady
    ? { ...defaultFilter, sort, ...(readFilter !== 'all' ? { read_status: readFilter } : {}) }
    : null;
  const advQuery = useAdvancedSearch(advParams, requestPage, perPage);
  const { data, dataUpdatedAt, isLoading, isFetching, isPlaceholderData, error } =
    filterActive ? advQuery : booksQuery;
  const customSortOptions = view === 'hot' || view === 'discover'
    ? [] : (data?.custom_sort_options ?? []);
  const onReadList = readFilter === 'read';
  const activeSortOptions = [...(onReadList ? readListSortOptions(sortOptions) : sortOptions), ...customSortOptions];
  // "Date read" exists only on the Read list; leaving it must not strand the menu
  // on a value it no longer offers (#2800).
  useEffect(() => {
    if (!onReadList && READ_DATE_SORT_VALUES.includes(sort)) setSort(defaultSort);
  }, [onReadList, sort, defaultSort]);
  const customColumnDefinitions = (data?.custom_column_definitions ?? []).map((column) => ({
    ...column,
    name: customFieldLabels[String(column.id)]?.trim() || column.name,
  }));
  const visibleCustomColumns = visibleCustomColumnIds === null
    ? customColumnDefinitions
    : customColumnDefinitions.filter((column) => visibleCustomColumnIds.includes(column.id));
  const saveCustomFields = (ids: number[], labels = customFieldLabels) => {
    if (me && !me.role?.anonymous) updateCatalogCustomFields.mutate(
      { ...customFieldsForSave(data?.custom_column_definitions ?? [], ids, labels), expected_user_id: me.id, known_custom_column_ids: (data?.custom_column_definitions ?? []).map((column) => column.id) }, { onError: () => announce(t('Could not save.'), { assertive: true }) });
  };
  const toggleCustomColumn = (id: number) => {
    const selected = new Set(visibleCustomColumnIds ?? customColumnDefinitions.map((column) => column.id));
    if (selected.has(id)) selected.delete(id); else selected.add(id);
    const next = [...selected];
    setVisibleCustomColumnIds(next);
    if (customFieldOwner === 'guest') {
      try { localStorage.setItem(GUEST_CUSTOM_FIELDS_KEY, JSON.stringify(next)); } catch { /* unavailable */ }
    }
    saveCustomFields(next);
  };
  const saveCustomFieldLabel = (id: number, value: string) => {
    value = value.trim();
    if (value === (customFieldLabels[String(id)] ?? '').trim()) return;
    const next = { ...customFieldLabels, [String(id)]: value };
    if (!value.trim()) delete next[String(id)];
    setCustomFieldLabels(next);
    if (customFieldOwner === 'guest') {
      try { localStorage.setItem(GUEST_CUSTOM_LABELS_KEY, JSON.stringify(next)); } catch { /* unavailable */ }
    }
    const ids = visibleCustomColumnIds ?? customColumnDefinitions.map((column) => column.id);
    saveCustomFields(ids, next);
  };

  // Discover draws a new random sample when a layout change requests a
  // different page size. Bulk actions must only target the current sample.
  useLayoutEffect(() => {
    if (view !== 'discover' || !selected.size) return;
    if (error) {
      setSelected(new Set());
      return;
    }
    const visibleIds = new Set(allBooks.map(book => book.id));
    const remaining = [...selected].filter(id => visibleIds.has(id));
    if (remaining.length !== selected.size) setSelected(new Set(remaining));
  }, [view, allBooks, selected, error]);

  // A saved custom sort can be removed by an administrator. Trust the server's
  // effective value so the controlled select never retains an absent option.
  useEffect(() => {
    if (!data || isPlaceholderData || data.sort_persistable === false || !data.sort || data.sort === sort) return;
    setSort(data.sort);
  }, [data, isPlaceholderData, sort]);

  // Accumulate pages; replace the accumulator whenever the filter set changes.
  // Skip placeholder data: on a filter change react-query briefly returns the
  // PREVIOUS result (placeholderData) under the new resetKey — acting on it
  // would mark the key seen and push the real filtered data onto the append
  // path, leaving stale cards behind a corrected count.
  useEffect(() => {
    if (!data || isPlaceholderData) return;
    const previousTotal = accTotalRef.current;
    // Only a fresh, unfiltered library count is equivalent to the upload
    // probe. Finish the watch here if Back saw the whole batch first (#2353),
    // or its next poll would discard the newly loaded pages a second time.
    if (resetKey === accKeyRef.current && previousTotal !== undefined && data.total > previousTotal
        && !membershipFiltered && readFilter === 'all' && !showHidden
        && booksQuery.isFetchedAfterMount && completeImportFromCatalog(data.total)) {
      void refreshLibraryViews(qc);
      return;
    }
    if (paged || resetKey !== accKeyRef.current) {
      setAllBooks(data.items);
      accKeyRef.current = resetKey;
    } else if (isPlainLibrary && requestPage === 1) {
      // A revalidated first page already contains the complete sorted prefix.
      setAllBooks(data.items);
    } else if (isPlainLibrary && previousTotal !== undefined && data.total > previousTotal) {
      // A restored page can see an import before the upload watcher (#2353).
      // Even if every ID on this page is familiar, earlier boundaries can
      // have shifted. Restart without reusing cached pages from the old list.
      advanceLibraryRevision();
      return;
    } else {
      setAllBooks((prev) => dedupAppend(prev, data.items));
    }
    accTotalRef.current = data.total;
  // A successful idempotent bulk action can refetch byte-identical data.
  // React Query keeps that object identity, but the cleared accumulator still
  // needs to consume the newly confirmed result.
  }, [data, dataUpdatedAt, isPlaceholderData, resetKey, coverResetRevision, isPlainLibrary, requestPage, paged,
    membershipFiltered, readFilter, showHidden, booksQuery.isFetchedAfterMount, qc]);

  const total = data?.total ?? 0;
  const pages = pageCount(total, perPage);
  // The books that made up the last page are gone, or the bookmark is old.
  useEffect(() => {
    if (paged && data && !isPlaceholderData && total > 0 && page > pages) setUrlPage(pages, { replace: true });
  }, [paged, data, isPlaceholderData, total, page, pages, setUrlPage]);
  const turnPage = (next: number) => {
    setUrlPage(next);
    scrollToListStart();
    announce(t('Page {page} of {pages}', { page: next, pages }));
  };

  useLayoutEffect(() => {
    selectAllRequest.current += 1;
    setSelectAllBusy(false);
    setSelectAllError('');
  }, [resetKey]);

  const selectAllBooks = async () => {
    const requestId = ++selectAllRequest.current;
    setSelectAllBusy(true);
    setSelectAllError('');
    announce(t('Selecting all books in this view…'));
    try {
      let ids: number[];
      // Discover is intentionally a random, one-page pick list. Its current
      // rendered cards are the entire view, so preserve that exact sample.
      if (view === 'discover') {
        ids = allBooks.map((book) => book.id);
      } else if (filterActive && advParams) {
        const result = await apiPost<{ ids: number[] }>('/api/v1/search/advanced', {
          ...advParams, select_all: true,
        });
        ids = result.ids;
      } else {
        const params = new URLSearchParams({ select_all: '1', sort });
        if (tagPath !== undefined) params.set('tag_path', tagPath);
        if (search && !entityKind && !view) params.set('search', search);
        if (view) params.set('filter', view);
        else if (readFilter !== 'all') params.set('filter', readFilter);
        if (showHidden && !entityKind && !view) params.set('show_hidden', '1');
        if (entityKind && entityId !== undefined && entityId !== '') {
          params.set(entityKind === 'rating' && me && !me.role.anonymous ? 'personal_rating' : entityKind, String(entityId));
        }
        const result = await apiGet<{ ids: number[] }>(`/api/v1/books?${params.toString()}`);
        ids = result.ids;
      }
      if (requestId !== selectAllRequest.current) return;
      setSelected(new Set(ids));
      announce(t('Selected all {count} books in this view.', { count: ids.length }));
    } catch (error) {
      if (requestId !== selectAllRequest.current) return;
      const apiError = error instanceof ApiError ? error : undefined;
      const limit = apiError?.detail?.code === 'selection_too_large'
        ? t('Select all is limited to {max} books. Narrow the current view and try again.', {
          max: typeof apiError.detail.max_items === 'number' ? apiError.detail.max_items : 100000,
        })
        : t('Could not select all books. Try again.');
      setSelectAllError(limit);
      announce(limit, { assertive: true });
    } finally {
      if (requestId === selectAllRequest.current) setSelectAllBusy(false);
    }
  };
  const hasMore = !paged && allBooks.length < total;
  // A disabled query is not "loading" as far as react-query is concerned, so the
  // pre-measurement render has to be treated as first load explicitly. Without
  // this it falls through to the empty state and flashes "No books here" before
  // the first request is even made.
  const isFirstLoad = (isLoading || !gridReady) && allBooks.length === 0;

  // The observer is a convenience, not the only way to reach another page:
  // this same guarded action also backs the keyboard/AT-visible Load more button.
  const loadMore = useCallback(() => {
    if (hasMore && !isFetching) setScrolledPage((p) => p + 1);
  }, [hasMore, isFetching]);

  const sentinelRef = useIntersectionObserver({
    onIntersect: loadMore,
    enabled: hasMore && !isFetching,
  });

  const heading = tagPath !== undefined ? tagPath : isView
    ? t(VIEW_OPTIONS[view!].label)
    : filtered
      ? entityFailed
        ? t('Could not load this page')
        : entityMissing
          ? (elsewhere.data?.of?.name ?? (elsewhere.isLoading ? '…' : t('Page not found')))
          : (entityName ?? '…')
      : t('Your Library');
  const renameTriggerRef = useRef<HTMLButtonElement>(null);
  const closeTagRename = () => {
    setRenamingTag(false);
    setTagMergeTarget(null);
    requestAnimationFrame(() => renameTriggerRef.current?.focus());
  };
  const beginTagRename = () => {
    setTagNameDraft(entityName ?? '');
    setTagRenameError('');
    setTagMergeTarget(null);
    setRenamingTag(true);
  };
  const closeTagDelete = () => {
    setDeletingTag(false);
    setTagDeleteError('');
    requestAnimationFrame(() => renameTriggerRef.current?.focus());
  };
  const tagWriteError = (error: unknown, fallback: string) => {
    if (error instanceof ApiError) {
      const messages: Record<number, string> = {
        400: t('Enter a valid tag name'),
        401: t('You must be signed in'),
        403: t('You are not allowed to edit metadata'),
        404: t('Tag not found'),
      };
      return messages[error.status] ?? fallback;
    }
    return fallback;
  };

  const runTagRename = (next: string, merge?: boolean) => {
    renameTag.mutate({ name: next, merge }, {
      onSuccess: (result) => {
        closeTagRename();
        if (result.merged) {
          announce(t('Merged into {name}', { name: result.name }));
          // The tag this page was scoped to no longer exists — land on the
          // survivor rather than a 404 of our own making.
          navigate(`/tags/${result.id}`);
        } else {
          announce(t('Tag renamed to {name}', { name: result.name }));
        }
      },
      onError: (error) => {
        // A 409 that names the colliding tag is the de-dup case (#973), not a
        // dead end: offer to merge instead of just restating the error.
        const conflict = tagConflictOf(error);
        if (conflict && !merge) { setTagMergeTarget(conflict); setTagRenameError(''); return; }
        setTagMergeTarget(null);
        setTagRenameError(tagWriteError(error, t('Could not rename tag')));
      },
    });
  };

  const submitTagRename = (event: React.FormEvent) => {
    event.preventDefault();
    const next = tagNameDraft.trim();
    setTagMergeTarget(null);
    if (!next) { setTagRenameError(t('Tag name cannot be empty')); return; }
    runTagRename(next);
  };

  const confirmTagDelete = () => {
    deleteTag.mutate(undefined, {
      onSuccess: (result) => {
        setDeletingTag(false);
        announce(t('Deleted tag {name}', { name: result.name }));
        navigate('/tags');
      },
      onError: (error) => setTagDeleteError(tagWriteError(error, t('Could not delete tag'))),
    });
  };
  const countLabel = total > 0
    ? search && !filtered
      ? t('{count} results for "{query}"', { count: total, query: search })
      : total === 1 ? t('{count} book', { count: total }) : t('{count} books', { count: total })
    : '';

  const removeBook = (book: Book) => {
    if (removalImpact.isPending || removeFromLibrary.isPending) return;
    removalImpact.mutate(book.id, {
      onSuccess: (impact) => {
        const lines = [
          t('Remove "{title}" from your library?', { title: book.title }), '',
          t('It leaves your library and your OPDS feed.'),
          t("If you use Kobo's built-in sync, it also leaves your Kobo at its next sync. Other e-readers keep downloaded copies, and KOReader progress sync keeps working."),
        ];
        if (impact.affected_shelves.length) {
          lines.push(t('It also leaves these shelves: {shelves}.', { shelves: impact.affected_shelves.join(', ') }));
        }
        lines.push(t('Nothing is deleted: the book stays in the global library, and your highlights, notes and reading progress are kept.'));
        lines.push(me?.role?.browse_global
          ? t('You can add it back any time from the global library.')
          : t('Only an administrator can add it back.'));
        if (!window.confirm(lines.join('\n'))) return;
        removeFromLibrary.mutate(book.id, {
          onSuccess: () => {
            setAllBooks((current) => current.filter((item) => item.id !== book.id));
            announce(t('Removed from your library'));
          },
          onError: () => announce(t('Could not remove the book. Please try again.'), { assertive: true }),
        });
      },
      onError: () => announce(t('Could not remove the book. Please try again.'), { assertive: true }),
    });
  };

  const fixedOrder = view === 'discover' || view === 'hot';
  const showExport = !fixedOrder;
  // A server with no books yet: say how to add the first one, and leave out the
  // random picks there is nothing to pick from. Go by the server's count: the list
  // itself is empty for a moment after every first answer, and dropping Discover then
  // would load its picks twice.
  const nothingYet = isPlainLibrary && !personalLibrary && !search && !filterActive && readFilter === 'all'
    && !error && !isPlaceholderData && data?.total === 0;
  const showDiscover = !hideLibraryControls && !search && !discoverHidden && !nothingYet
    && !(paged && page > 1);
  // Random picks, library landing only (not while searching).
  const discoverSection = (
    <DiscoverSection
      density={density}
      actionsDisabled={bulkBusy || selectAllBusy}
      onClose={() => setDiscoverHidden(true)}
      closeDisabled={discoverPreferenceSaving}
      hideActions={cardDisplay.actionsHidden}
      hideReadingTags={cardDisplay.readingTagsHidden}
      hideShelfTags={cardDisplay.shelfTagsHidden}
    />
  );
  const exportDisabled = isLoading || isPlaceholderData || !!error;
  const exportSource: BookExportSource = filterActive
          ? { source: 'advanced', params: { ...advParams } }
          : { source: 'catalog', params: {
              sort,
              ...(tagPath !== undefined ? { tag_path: tagPath } : {}),
              ...(search && !entityKind && !view ? { search } : {}),
              ...(view ? { filter: view } : readFilter !== 'all' ? { filter: readFilter } : {}),
              ...(!hideLibraryControls && showHidden ? { show_hidden: '1' } : {}),
              ...(entityKind && entityId !== undefined && entityId !== '' ? {
                [entityKind === 'rating' && me && !me.role.anonymous ? 'personal_rating' : entityKind]: String(entityId),
              } : {}),
            } };
  return (
    <PageLayout ref={setCatalogNode} data-testid="catalog-page" bulkBarOpen={selecting && selected.size > 0}
      title={heading} titleTestId="catalog-heading" titleFocusable titleHidden={renamingTag}
      icon={PAGE_ICONS[tagPath !== undefined ? 'tags' : view ?? (entityKind && filtered ? ENTITY_PLURAL[entityKind] : 'library')]}
      back={tagPath !== undefined ? { href: '/tags', label: t('Tags') } : filtered ? {
        href: `/${ENTITY_PLURAL[entityKind!]}`,
        label: t('Show all {items}', { items: t(KIND_PLURAL_OPTIONS[entityKind!].label) }),
      } : undefined}
      count={<>
        {filtered && <span className={styles.kindLabel}>{t(KIND_OPTIONS[entityKind!].label)}</span>}
        {renamingTag ? (
          <form className={styles.renameForm} onSubmit={submitTagRename}>
            <label className="sr-only" htmlFor="tag-name-input">{t('Tag name')}</label>
            <input id="tag-name-input" className={styles.renameInput} value={tagNameDraft} autoFocus
              aria-invalid={!!tagRenameError} aria-describedby={tagRenameError ? 'tag-rename-error' : undefined}
              onKeyDown={(event) => { if (event.key === 'Escape') closeTagRename(); }}
              onChange={(event) => setTagNameDraft(event.target.value)} />
            <button type="submit" className={styles.renameButton} disabled={renameTag.isPending}
              aria-label={t('Save tag name')}><Check size={18} aria-hidden="true" focusable={false} /></button>
            <button type="button" className={styles.renameButton} onClick={closeTagRename}
              aria-label={t('Cancel')}><X size={18} aria-hidden="true" focusable={false} /></button>
            {tagRenameError && <span id="tag-rename-error" className={styles.renameError} role="alert">{tagRenameError}</span>}
            {/* #973: renaming a tag onto its near-duplicate IS the de-dup the
                reporter wants. A bare "already exists" error is a dead end, so
                offer the merge the server will accept. */}
            {tagMergeTarget && (
              <div className={styles.mergePrompt} role="alert">
                <span>{tagMergeTarget.count === 1
                  ? t('“{name}” already exists on {count} book. Merge this tag into it?',
                    { name: tagMergeTarget.name, count: tagMergeTarget.count })
                  : t('“{name}” already exists on {count} books. Merge this tag into it?',
                    { name: tagMergeTarget.name, count: tagMergeTarget.count })}</span>
                <button type="button" className={styles.renameButton} disabled={renameTag.isPending}
                  onClick={() => runTagRename(tagMergeTarget.name, true)}
                  aria-label={t('Merge into {name}', { name: tagMergeTarget.name })}>
                  <Merge size={16} aria-hidden="true" focusable={false} />
                  <span className={styles.confirmLabel}>{t('Merge')}</span>
                </button>
                <button type="button" className={styles.renameButton} onClick={() => setTagMergeTarget(null)}
                  aria-label={t('Cancel')}><X size={16} aria-hidden="true" focusable={false} /></button>
              </div>
            )}
          </form>
        ) : deletingTag ? (
          <div className={styles.mergePrompt} role="alert">
            <span>{total === 1
              ? t('Delete “{name}”? It is removed from {count} book, which is kept.', { name: entityName ?? '', count: total })
              : t('Delete “{name}”? It is removed from {count} books, which are kept.', { name: entityName ?? '', count: total })}</span>
            <button type="button" className={styles.dangerButton} disabled={deleteTag.isPending}
              onClick={confirmTagDelete} aria-label={t('Confirm delete tag {name}', { name: entityName ?? '' })}>
              <Trash2 size={16} aria-hidden="true" focusable={false} />
              <span className={styles.confirmLabel}>{t('Delete')}</span>
            </button>
            <button type="button" className={styles.renameButton} onClick={closeTagDelete}
              aria-label={t('Cancel')}><X size={16} aria-hidden="true" focusable={false} /></button>
            {tagDeleteError && <span className={styles.renameError} role="alert">{tagDeleteError}</span>}
          </div>
        ) : (
          canRenameTag && entityName ? (
            <>
              <button ref={renameTriggerRef} type="button" className={styles.renameButton} onClick={beginTagRename}
                aria-label={t('Rename tag {name}', { name: entityName })}>
                <Pencil size={16} aria-hidden="true" focusable={false} />
              </button>
              {/* Two-step: this button only opens the confirm above (#973). */}
              <button type="button" className={styles.renameButton} onClick={() => { setTagDeleteError(''); setDeletingTag(true); }}
                aria-label={t('Delete tag {name}', { name: entityName })}>
                <Trash2 size={16} aria-hidden="true" focusable={false} />
              </button>
            </>
          ) : null
        )}
        {!search && countLabel && <span className={styles.count} role="status" data-testid="catalog-count">{countLabel}</span>}
      </>}
      // Upload is also available on entity and discovery pages (#1288).
      actions={canUpload && (
        <Link href="/upload" className={styles.uploadLink} aria-label={t('Upload books')}>
          <UploadCloud size={16} aria-hidden="true" focusable={false} />
          <span>{isPhone ? t('Upload') : t('Upload books')}</span>
        </Link>
      )}>
      {/* Say why the library is a subset, and offer the way out. Without this a
          saved filter is indistinguishable from missing books (#928). */}
      {filterActive && (
        <div className={styles.defaultFilterNotice} data-testid="default-filter-notice">
          <SlidersHorizontal size={15} aria-hidden="true" focusable={false} />
          <span>{t('Showing your default library view.')}</span>
          <button type="button" className={styles.defaultFilterShowAll}
            data-testid="default-filter-show-all"
            onClick={() => { setShowingAll(true); firstPage(); }}>
            {t('Show all books')}
          </button>
          {/* Open the form ON the saved criteria: a bare /search showed an
              empty form, so "editing" the view meant rebuilding it from memory. */}
          <Link href={advancedSearchHref(defaultFilter)} className={styles.defaultFilterEdit}>
            {t('Edit default view')}
          </Link>
        </div>
      )}

      {/* Toolbar: stays in reach while the list scrolls (#1486). */}
      <div ref={toolbarMarkerRef} aria-hidden="true" />
      <div ref={toolbarRef} className={styles.toolbar} data-testid="catalog-toolbar">
        {/* Read status composes with text search and entity filters. Fixed
            discovery views own their server-side filter. */}
        {!isView && (
        <div className={styles.segmented} role="group" aria-label={t('Read status filter')}>
          {READ_FILTERS.map((rf) => (
            <button
              key={rf.value}
              ref={readFilter === rf.value ? activeFilterRef : undefined}
              type="button"
              className={readFilter === rf.value ? styles.segActive : styles.seg}
              aria-pressed={readFilter === rf.value}
              onFocus={e => {
                if (e.currentTarget.matches(':focus-visible')) revealFilter(e.currentTarget);
              }}
              onClick={() => { setReadFilter(rf.value); scrollToListStart(); }}
            >
              {t(rf.label)}
            </button>
          ))}
        </div>
        )}

        {/* Hot is ordered by downloads and Discover is a random sample; the
            server ignores a sort there, so a sort box would do nothing. */}
        <div className={styles.viewControls} data-sticky-from>
          {!fixedOrder && (
            <select
              className={styles.sortSelect}
              value={sort}
              onChange={(e) => { chooseSort(e.target.value); scrollToListStart(); }}
              aria-label={t('Sort order')}
            >
              {activeSortOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {t(opt.label)}
                </option>
              ))}
            </select>
          )}
          <div className={styles.viewToggle} role="group" aria-label={t('Show books as')}>
            <button type="button" onClick={() => setListView('grid')}
              aria-pressed={listView === 'grid'} aria-label={t('Grid view')}>
              <LayoutGrid size={17} aria-hidden="true" focusable={false} />
            </button>
            <button type="button" onClick={() => setListView('list')}
              aria-pressed={listView === 'list'} aria-label={t('List view')}>
              <List size={17} aria-hidden="true" focusable={false} />
            </button>
          </div>
        </div>

        <div className={styles.selection}>
          {selecting && (
            <button type="button" className={styles.selectAllBtn}
              onClick={() => { void selectAllBooks(); }}
              // The complete-ID query does not depend on the next card page.
              // Keep new-view loading guarded, but let a settled view select
              // all while its background pagination is slow.
              disabled={selectAllBusy || bulkBusy || total === 0
                || (isFetching && (requestPage === 1 || resetKey !== accKeyRef.current))}
              aria-busy={selectAllBusy}>
              <ListChecks size={15} aria-hidden="true" focusable={false} />
              {selectAllBusy ? t('Selecting…') : t('Select all {count} books', { count: total })}
            </button>
          )}
          <button
            type="button"
            className={selecting ? styles.selectBtnActive : styles.selectBtn}
            disabled={bulkBusy}
            onClick={() => {
              keepPlace();
              selectAllRequest.current += 1;
              setSelectAllBusy(false);
              setSelecting((s) => !s);
              setSelected(new Set());
              setSelectAllError('');
            }}
            aria-pressed={selecting}
            title={t('Select multiple')}
          >
            {!selecting && <ListChecks size={15} aria-hidden="true" focusable={false} />}
            <span className={selecting ? undefined : styles.selectLabel}>{selecting ? t('Done') : t('Select')}</span>
          </button>
        </div>

        {/* Manual library scan (fork #780 / #665) — the SPA equivalent of the
            classic header's "Refresh Library" button. Spins while the background
            ingest scan runs. */}
        <button
          type="button"
          className={styles.refreshBtn}
          onClick={() => { void libraryRefresh.refresh(); }}
          aria-busy={libraryRefresh.isRefreshing}
          disabled={libraryRefresh.isRefreshing}
          title={t('Refresh library')}
          aria-label={t('Refresh library')}
        >
          {libraryRefresh.success ? <Check className={styles.refreshSuccess} size={18} aria-hidden="true" focusable={false} /> : (
            <span className={libraryRefresh.isRefreshing ? styles.refreshIconSpin : undefined}>
              <RefreshCw size={15} aria-hidden="true" focusable={false} />
            </span>
          )}
        </button>

        <ViewSettingsMenu exportSource={showExport ? exportSource : undefined} exportDisabled={exportDisabled}
          toggles={<>
            {/* Discover and hidden books belong to the library itself. */}
            {!hideLibraryControls && <>
              <label className={styles.settingsItem}>
                <input
                  type="checkbox"
                  data-testid="show-discover-section"
                  className={styles.settingsCheck}
                  checked={!discoverHidden}
                  disabled={discoverPreferenceSaving}
                  onChange={(e) => setDiscoverHidden(!e.target.checked)}
                />
                <span>{t('Show Discover section')}</span>
              </label>
              {!me?.role?.anonymous && (
                <label className={styles.settingsItem}>
                  <input
                    type="checkbox"
                    data-testid="show-hidden-books"
                    className={styles.settingsCheck}
                    checked={showHidden}
                    disabled={showHiddenPreferenceSaving}
                    onChange={(e) => setShowHidden(e.target.checked)}
                  />
                  <span>{t('Show hidden books')}</span>
                </label>
              )}
            </>}
            <CardDisplayToggles display={cardDisplay} />
          </>}>
          {customColumnDefinitions.length > 0 && (
            <fieldset className={styles.densityField}>
              <legend>{t('Custom fields on book cards')}</legend>
              {customColumnDefinitions.map((column) => (
                <div key={column.id} className={styles.customFieldSetting}>
                  <label className={styles.settingsItem}>
                    <input type="checkbox" checked={visibleCustomColumns.some((item) => item.id === column.id)}
                      onChange={() => toggleCustomColumn(column.id)} />
                    <span>{column.name}</span>
                  </label>
                  <input
                    type="text"
                    className={styles.customFieldLabel}
                    defaultValue={customFieldLabels[String(column.id)] ?? ''}
                    key={`${column.id}:${customFieldLabels[String(column.id)] ?? ''}`}
                    maxLength={80}
                    placeholder={t('Custom display name')}
                    aria-label={t('Display name for {name}', { name: column.name })}
                    onBlur={(event) => saveCustomFieldLabel(column.id, event.target.value)}
                  />
                </div>
              ))}
            </fieldset>
          )}
          <fieldset className={styles.densityField}>
            <legend>{t('Show books as')}</legend>
            {([['grid', 'Grid view'], ['list', 'List view']] as const).map(([value, label]) => (
              <label key={value} className={styles.settingsItem}>
                <input type="radio" name="book-list-view-default" value={value}
                  className={styles.settingsCheck}
                  checked={defaultView === value} onChange={() => setDefaultView(value)} />
                <span>{t(label)}</span>
              </label>
            ))}
            <p className={styles.settingsNote}>
              {t('Used on every page where you have not picked one yourself.')}
            </p>
          </fieldset>
          <DensityChoice density={density} onChange={(next) => {
            // Gate the new page size until ResizeObserver reports the tracks
            // for this density; never query on stale columns and then
            // immediately refetch.
            setGridMeasured(false);
            setDensity(next);
          }} />
          {view !== 'discover' && <PagingChoice paging={paging} onChange={setPaging} booksPerPage={fallbackPerPage} />}
          {!paged && <fieldset className={styles.densityField}>
            <legend>{t('Rows per load')}</legend>
            {(['1', '2', '3', '4', '5', '6'] as const).map((choice) => (
              <label key={choice} className={styles.settingsItem}>
                <input type="radio" name="catalog-rows" value={choice}
                  className={styles.settingsCheck}
                  checked={rowsChoice === choice} onChange={() => setRowsChoice(choice)} />
                <span>{choice}</span>
              </label>
            ))}
          </fieldset>}
        </ViewSettingsMenu>
      </div>
      {selectAllError && <p className={styles.refreshStatusError}>{selectAllError}</p>}

      {view === 'discover' && <DiscoverSource />}

      <div className={styles.refreshToast} role="status">
        {libraryRefresh.message && (libraryRefresh.success
          ? <CircleCheck className={styles.refreshSuccess} size={20} aria-hidden="true" focusable={false} />
          : <CircleAlert className={styles.refreshAlert} size={20} aria-hidden="true" focusable={false} />)}
        {libraryRefresh.message}
      </div>

      {search && countLabel && (
        <p className={styles.count} role="status" data-testid="catalog-count">{countLabel}</p>
      )}

      {/* A phone shows its first rows of books before Discover. */}
      {showDiscover && !(isPhone && (isFirstLoad || (usesGrid && !error && allBooks.length > 0))) && discoverSection}

      {/* One stable grid node spans first-load, loaded, empty, and error states.
          ResizeObserver is therefore the only owner of column measurement and
          never has to follow a loading -> loaded ref replacement (#1813 item 8). */}
      <div ref={listStartRef} aria-hidden="true" />
        <div
          ref={setGridNode}
          data-testid="catalog-grid"
          data-catalog-column-count={usesGrid ? columnCount : undefined}
          data-virtualized-grid={usesGrid ? 'true' : undefined}
          role={!usesGrid && allBooks.length > 0 ? 'list' : undefined}
          className={usesGrid ? `${styles.grid} ${styles[`density_${density}`]}` : undefined}
        >
          {isFirstLoad && (
            <div className={styles.gridLoading}>
              <SpinnerCentered size={36} />
            </div>
          )}
          {usesGrid && !isFirstLoad && !error && allBooks.length > 0 && (
            <VirtualizedGridRows
              items={allBooks}
              columnCount={columnCount}
              gridNode={gridNode}
              gridTop={gridTop}
              itemKey={(book) => book.id}
              rowClassName={styles.virtualRow}
              spacerClassName={styles.virtualSpacer}
              // Never past the first load, so more books arriving doesn't move it.
              insert={isPhone && showDiscover ? { row: Math.min(rowsPerLoad, 3) - 1, node: discoverSection } : undefined}
              layoutKey={[density, cardDisplay.actionsHidden, selecting, isSeries, canEdit, !!me?.role?.viewer].join('|')}
              renderItem={(book, i) => (
                <BookCard
                  book={book}
                  showSeriesIndex={isSeries}
                  style={{
                    animationDelay: i < 24 ? `${i * 35}ms` : '0ms',
                    // Appended/window-remounted cards must be immediately usable;
                    // replaying fadeRise while scrolling would hide them again.
                    animation: i < 24 ? undefined : 'none',
                  }}
                  quickEdit={canEdit && !selecting}
                  canRead={!!me?.role?.viewer}
                  hideActions={cardDisplay.actionsHidden}
                  hideReadingTags={cardDisplay.readingTagsHidden}
                  hideShelfTags={cardDisplay.shelfTagsHidden}
                  customColumnDefinitions={visibleCustomColumns}
                  selectable={selecting}
                  selected={selected.has(book.id)}
                  onToggleSelect={toggleSelect}
                  selectionDisabled={selectAllBusy || bulkBusy}
                  onRemove={personalLibrary && isPlainLibrary && !search && !filterActive && !selecting ? removeBook : undefined}
                  removeLabel={t('Remove {title} from my library', { title: book.title })}
                />
              )}
            />
          )}
          {!usesGrid && !isFirstLoad && !error && allBooks.length > 0 && (
            <VirtualizedGridRows
              items={allBooks}
              columnCount={1}
              gridNode={gridNode}
              gridTop={gridTop}
              itemKey={(book) => book.id}
              rowClassName={styles.virtualListRow}
              spacerClassName={styles.virtualSpacer}
              layoutKey={['list', selecting].join('|')}
              estimatedRowHeight={84}
              renderItem={(book) => (
                <BookListRow
                  book={book}
                  inSeries={isSeries}
                  quickEdit={canEdit}
                  canRead={!!me?.role?.viewer}
                  hideActions={cardDisplay.actionsHidden}
                  hideReadingTags={cardDisplay.readingTagsHidden}
                  hideShelfTags={cardDisplay.shelfTagsHidden}
                  customColumnDefinitions={visibleCustomColumns}
                  selectable={selecting}
                  selected={selected.has(book.id)}
                  selectionDisabled={selectAllBusy || bulkBusy}
                  onToggleSelect={toggleSelect}
                  onRemove={personalLibrary && isPlainLibrary && !search && !filterActive ? removeBook : undefined}
                  removeLabel={t('Remove {title} from my library', { title: book.title })}
                />
              )}
            />
          )}
        </div>

      {!isFirstLoad && (error ? (
        <EmptyState message={error instanceof Error ? error.message : t('Failed to load books.')} />
      ) : allBooks.length === 0 && !isFetching ? (
        <>{personalLibrary && isPlainLibrary && !search && !filterActive && readFilter === 'all' ? (
          <EmptyState title={t('Your library is empty')}
            message={me?.role?.browse_global
              ? t('Nothing is missing — the global library is still on the server. What you see here is your selection in My Library. Add books from the global library; they appear here and on your e-reader.')
              : t('Your administrator chooses which books are in your library. Ask them to add books, or to let you browse the global library.')}>
            {me?.role?.browse_global && <Link href="/global" className={styles.uploadLink}>{t('Browse the global library')}</Link>}
          </EmptyState>
        ) : nothingYet && canUpload ? (
          <EmptyState title={t('Your library is empty')}
            message={me?.role?.admin
              ? t('Upload your first books, or copy them into the ingest folder and they are added for you.')
              : t('Upload your first books to get started.')}>
            <Link href="/upload" className={styles.uploadLink}>{t('Upload books')}</Link>
          </EmptyState>
        ) : <EmptyState
          message={
            search && !filtered
              ? t('No results for "{q}".', { q: search })
              : readFilter !== 'all'
                ? t('No {filter} books here.', { filter: t(READ_FILTERS.find(rf => rf.value === readFilter)!.label) })
                : view === 'discover' ? t('No unread books in this Discover source.') : t('No books here.')
          }>
          {more > 0 && !search && readFilter === 'all' && (
            <Link href={globalHref} className={styles.uploadLink}>
              {more === 1 ? t('See 1 book in the global library') : t('See {n} books in the global library', { n: more })}
            </Link>
          )}
          {search && !filtered && personalLibrary && me?.role?.browse_global && (
            <Link href={`/global?q=${encodeURIComponent(search)}`} className={styles.uploadLink}>
              {t('Search the global library for "{query}" instead', { query: search })}
            </Link>
          )}
        </EmptyState>
        }</>
      ) : null)}

      {!isFirstLoad && !error && allBooks.length > 0 && !hasMore && more > 0 && !moreHidden && (
        <p className={styles.moreGlobal}>
          <Link href={globalHref}>
            {more === 1 ? t('1 more in the global library') : t('{n} more in the global library', { n: more })}
          </Link>
          <button type="button" onClick={() => setMoreHidden(true)} aria-label={t('Don’t show this again')} title={t('Don’t show this again')}>
            <X size={14} aria-hidden="true" focusable={false} />
          </button>
        </p>
      )}

      {!isFirstLoad && !error && allBooks.length > 0 && hasMore && (
            <div ref={sentinelRef} className={styles.loadMore}>
              <button
                type="button"
                className={styles.loadMoreButton}
                onClick={loadMore}
                disabled={isFetching}
              >
                {t('Load more')}
              </button>
              {isFetching && (
                <span className={styles.loadMoreStatus} role="status">
                  <Spinner size={16} />
                  {t('Loading…')}
                </span>
              )}
            </div>
      )}

      {paged && !isFirstLoad && !error && allBooks.length > 0 && (
        <Pager page={page} pages={pages} busy={isPlaceholderData} onPage={turnPage} />
      )}

      {entityKind === 'author' && me?.acquisition_access && !selecting && !isFirstLoad && !error && (paged || !hasMore) && (
        <MissingByAuthor key={entityId} authorId={String(entityId)} />
      )}

      {selecting && selected.size > 0 && (
        <BulkBar
          ids={[...selected]} books={allBooks}
          personalLibrary={personalLibrary}
          onClear={() => {
            selectAllRequest.current += 1;
            setSelectAllBusy(false);
            setSelected(new Set());
            setSelecting(false);
          }}
          onRetryable={(failedIds) => {
            selectAllRequest.current += 1;
            setSelectAllBusy(false);
            setSelected(new Set(failedIds));
          }}
          onBusyChange={setBulkBusy}
          actionsDisabled={selectAllBusy}
          currentTag={entityKind === 'tag' ? entityName : undefined}
          onChanged={() => {
            // A bulk action changed read state / membership / removed books.
            // Reset the accumulated grid so the refetched first page replaces it
            // (the load-more accumulator otherwise keeps stale/deleted cards).
            setAllBooks([]);
            setScrolledPage(1);
            accKeyRef.current = '';
          }}
        />
      )}
    </PageLayout>
  );
}
