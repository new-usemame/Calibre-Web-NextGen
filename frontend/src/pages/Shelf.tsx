import { CardDisplayToggles, DensityChoice, PagingChoice, ViewSettingsMenu } from '../components/ViewSettingsMenu';
import { useShelfDragSelection } from '../components/ShelfDrag';
import { useState, useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useLocation } from 'wouter';
import { useIntersectionObserver } from '../lib/useIntersectionObserver';
import {
  Globe, Lock, Pencil, Trash2, Check, X, ArrowUpDown, ArrowUp, ArrowDown, Smartphone,
  Info, ListChecks, Plus,
} from 'lucide-react';
import {
  useShelf, useUpdateShelf, useDeleteShelf, useShelfMembership, useReorderShelfBooks, useMe,
  useUpdateProfile, useShelves,
} from '../lib/queries';
import { BulkBar } from '../components/BulkBar';
import { ShelfAddBooks } from '../components/ShelfAddBooks';
import { BookCard } from '../components/BookCard';
import { useAddBookToLibrary } from '../lib/useAddBookToLibrary';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import type { Book } from '../lib/api';
import { apiGet, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { useRangeSelection } from '../lib/useRangeSelection';
import { useCatalogDensity } from '../lib/catalogDensity';
import { useCatalogRowsPerLoad } from '../lib/catalogRowsPerLoad';
import { pageCount, useCatalogPaging, useUrlPage } from '../lib/catalogPaging';
import { Pager } from '../components/Pager';
import { useMeasuredGridColumns } from '../lib/useMeasuredGridColumns';
import { useAnnouncer } from '../lib/a11y/announcer';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Shelf.module.css';
import { useCardDisplay } from '../lib/useCardDisplay';
import { selectedCustomColumns } from '../lib/customColumnDisplay';
import { getShelfVisibilityAction } from '../lib/shelfVisibility';
import { shelfMarkAudience, shelfMarksReachDevices } from '../lib/ereaderWording';
import { SERIES_SORT_OPTIONS, SORT_OPTIONS } from '../lib/bookSortOptions';

const SHELF_SORT_OPTIONS = [
  { label: 'Manual order', value: 'stored' },
  ...SERIES_SORT_OPTIONS,
  ...SORT_OPTIONS,
] as const;
const SHELF_SORT_VALUES = new Set<string>(SHELF_SORT_OPTIONS.map((option) => option.value));
const SHELF_SORT_KEY_PREFIX = 'cwng:shelf-sort-v1:';
/** Books per request before the grid has been measured (the old fixed size). */
const SHELF_FALLBACK_PER_PAGE = 24;
/** Books per request while a paged shelf is loaded in full for reordering. */
const REORDER_PER_PAGE = 200;

function readShelfSort(shelfId: string): string {
  try {
    const stored = localStorage.getItem(`${SHELF_SORT_KEY_PREFIX}${shelfId}`);
    return stored && SHELF_SORT_VALUES.has(stored) ? stored : 'stored';
  } catch {
    return 'stored';
  }
}

function dedupAppend(prev: Book[], next: Book[]): Book[] {
  const seen = new Set(prev.map((b) => b.id));
  const fresh = next.filter((b) => !seen.has(b.id));
  return fresh.length ? [...prev, ...fresh] : prev;
}

export function Shelf({ id }: { id: string }) {
  const cardDisplay = useCardDisplay();
  const t = useT();
  const announce = useAnnouncer();
  const [, navigate] = useLocation();
  const [reordering, setReordering] = useState(false);
  // Pages instead of endless scrolling (#1625): the address then holds the page.
  // Reordering needs the whole shelf in one list, so it leaves the pages.
  const [paging, setPaging] = useCatalogPaging();
  const paged = paging === 'pages' && !reordering;
  const [urlPage, setUrlPage] = useUrlPage();
  const [scrolledPage, setScrolledPage] = useState(1);
  const page = paged ? urlPage : scrolledPage;
  const [bulkBusy, setBulkBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [addingBooks, setAddingBooks] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [selectAllBusy, setSelectAllBusy] = useState(false);
  const [selectAllError, setSelectAllError] = useState('');
  const selectAllRequest = useRef(0);
  useShelfDragSelection({ ids: [...selected], busy: bulkBusy || selectAllBusy, onFailed: (ids) => {
    setSelected(new Set(ids)); setSelecting(true);
  } });
  const clearSelection = () => {
    selectAllRequest.current += 1;
    setSelectAllBusy(false);
    setSelected(new Set());
    setSelecting(false);
  };
  const refreshAfterBulk = (changedIds: number[]) => {
    // Successful books leave selection; partial failures remain retryable.
    const changed = new Set(changedIds);
    setSelected((previous) => new Set([...previous].filter((bookId) => !changed.has(bookId))));
    setBooks([]);
    setScrolledPage(1);
    setRevision((value) => value + 1);
  };
  const [books, setBooks] = useState<Book[]>([]);
  const addProps = useAddBookToLibrary(setBooks);
  const toggleSelect = useRangeSelection(setSelected, books.map((book) => book.id), selecting);
  const [sort, setSort] = useState(() => readShelfSort(id));
  const accKeyRef = useRef<string>('');
  // The Library's density choice, so a shelf is as dense as the Library (#980).
  const [density, setDensity] = useCatalogDensity();
  const [rowsChoice] = useCatalogRowsPerLoad();
  const rowsPerLoad = Number(rowsChoice);
  // "Rows per load" means whole rows, so the request size is rows x the number of
  // columns the grid really renders. The first request waits for that
  // measurement (fail-open after a moment) rather than fetching at a guess and
  // refetching, as the Library does (#1144).
  const { gridRef, columns, measured: gridMeasured } = useMeasuredGridColumns({
    fallbackColumns: Math.ceil(SHELF_FALLBACK_PER_PAGE / rowsPerLoad),
    minWidthVar: '--shelf-grid-min',
    layoutKey: density,
  });
  // Page N of an infinite scroll is only meaningful at the page size that page 1
  // used, so follow the live measurement while on page 1 and hold that size once
  // scrolling has started. Rotating a phone mid-scroll then cannot skip or
  // repeat books; the next sort, bulk change or shelf starts afresh at page 1.
  const pageSizeRef = useRef(rowsPerLoad * columns);
  if (page === 1) pageSizeRef.current = rowsPerLoad * columns;
  const booksPerPage = useMe().data?.display?.books_per_page || SHELF_FALLBACK_PER_PAGE;
  const perPage = paged ? booksPerPage : paging === 'pages' ? REORDER_PER_PAGE : pageSizeRef.current;

  const { data, isLoading, isFetching, isPlaceholderData, error } = useShelf(id, page, sort, revision, perPage, gridMeasured);
  const shelves = useShelves();
  const updateShelf = useUpdateShelf(id);
  const deleteShelf = useDeleteShelf();
  const reorder = useReorderShelfBooks(id);
  const { remove } = useShelfMembership();
  const me = useMe().data;
  const updateProfile = useUpdateProfile();
  const customColumns = selectedCustomColumns(data?.custom_column_definitions, me);

  const selectAllBooks = async () => {
    const requestId = ++selectAllRequest.current;
    setSelectAllBusy(true);
    setSelectAllError('');
    announce(t('Selecting all books in this view…'));
    try {
      const params = new URLSearchParams({ select_all: '1', sort });
      const result = await apiGet<{ ids: number[] }>(`/api/v1/shelves/${id}?${params.toString()}`);
      if (requestId !== selectAllRequest.current) return;
      setSelected(new Set(result.ids));
      announce(t('Selected all {count} books in this view.', { count: result.ids.length }));
    } catch (error) {
      if (requestId !== selectAllRequest.current) return;
      const apiError = error instanceof ApiError ? error : undefined;
      const message = apiError?.detail?.code === 'selection_too_large'
        ? t('Select all is limited to {max} books. Narrow the current view and try again.', {
          max: typeof apiError.detail.max_items === 'number' ? apiError.detail.max_items : 100000,
        })
        : t('Could not select all books. Try again.');
      setSelectAllError(message);
      announce(message, { assertive: true });
    } finally {
      if (requestId === selectAllRequest.current) setSelectAllBusy(false);
    }
  };

  const [editing, setEditing] = useState(false);
  const [draftName, setDraftName] = useState('');
  const [actionError, setActionError] = useState<string | null>(null);

  // Route reuse (/shelf/A -> /shelf/B keeps this component mounted): reset
  // paging and per-shelf UI modes when the shelf changes (#612).
  useLayoutEffect(() => {
    selectAllRequest.current += 1;
    setSelectAllBusy(false);
    setSelectAllError('');
    setSelected(new Set());
    setSelecting(false);
    setSort(readShelfSort(id));
    setScrolledPage(1);
    setBooks([]);
    accKeyRef.current = '';
    setEditing(false);
    setReordering(false);
    setActionError(null);
  }, [id]);

  useEffect(() => {
    try { localStorage.setItem(`${SHELF_SORT_KEY_PREFIX}${id}`, sort); } catch { /* storage can be disabled */ }
  }, [id, sort]);

  // Accumulate pages; replace when the shelf or sort changes. Skip placeholder
  // data so a previous query's rows can never be stamped into a new result set
  // (#612). The sort handler clears immediately; this key also guards updates
  // that settle out of order while a new request is in flight (#2059).
  useEffect(() => {
    if (!data || isPlaceholderData) return;
    const key = `${id}:${sort}:${revision}:${paged}`;
    if (paged || key !== accKeyRef.current || data.page === 1) {
      setBooks(data.items);
      accKeyRef.current = key;
    } else {
      setBooks((prev) => dedupAppend(prev, data.items));
    }
  }, [data, id, isPlaceholderData, sort, revision, paged]);

  // The books that made up the last page are gone, or the bookmark is old.
  const pages = pageCount(data?.total ?? 0, booksPerPage);
  useEffect(() => {
    if (paged && data && !isPlaceholderData && page > pages) setUrlPage(pages, { replace: true });
  }, [paged, data, isPlaceholderData, page, pages, setUrlPage]);
  const topRef = useRef<HTMLDivElement>(null);
  const turnPage = (next: number) => {
    setUrlPage(next);
    if (topRef.current && topRef.current.getBoundingClientRect().top < 0) topRef.current.scrollIntoView();
    announce(t('Page {page} of {pages}', { page: next, pages }));
  };

  const changeSort = (nextSort: string) => {
    selectAllRequest.current += 1;
    setSelectAllBusy(false);
    const safeSort = SHELF_SORT_VALUES.has(nextSort) ? nextSort : 'stored';
    setReordering(false);
    setBooks([]);
    accKeyRef.current = '';
    setScrolledPage(1);
    setUrlPage(1, { replace: true });
    setSort(safeSort);
  };

  // Infinite-scroll sentinel. This hook MUST be called before any conditional
  // early return below — Rules of Hooks require a stable hook order across
  // renders. `data` is undefined on the first (loading) render and populated on
  // the next, so `enabled` is guarded null-safely rather than deriving it from
  // the post-guard `total`/`hasMore` (#784: calling it after the guards made the
  // hook count jump loading→loaded and crashed the shelf to a blank screen).
  const sentinelRef = useIntersectionObserver({
    onIntersect: () => setScrolledPage((p) => p + 1),
    enabled: !paged && !!data && books.length < data.total && !isFetching,
  });

  // The reorder list has nothing to scroll towards, so load the rest at once.
  const loadingRest = reordering && !!data && books.length < data.total;
  useEffect(() => {
    if (loadingRest && !isFetching && !isPlaceholderData && data.page === scrolledPage
        && scrolledPage * perPage < data.total) setScrolledPage(scrolledPage + 1);
  }, [loadingRest, isFetching, isPlaceholderData, data, scrolledPage, perPage]);

  // The sidebar's list usually knows the name before the shelf itself arrives.
  const knownName = data?.name ?? shelves.data?.items.find((shelf) => String(shelf.id) === id)?.name;
  const layout = {
    title: knownName ?? (error ? t('Shelves') : '…'),
    icon: PAGE_ICONS.shelves,
    back: { href: '/shelves', label: t('All shelves') },
  };

  // The loading state is itself a grid so there is something to measure before
  // the first request is allowed to go out.
  if ((isLoading || !gridMeasured) && !data) {
    return (
      <PageLayout {...layout}>
        <div ref={gridRef} className={`${styles.grid} ${styles[`density_${density}`]}`}>
          <div className={styles.gridLoading}><SpinnerCentered size={40} /></div>
        </div>
      </PageLayout>
    );
  }
  if (error || !data) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={error instanceof Error ? error.message : t('Shelf not found.')} />
      </PageLayout>
    );
  }

  const total = data.total;
  const hasMore = !paged && books.length < total;
  const canEdit = data.can_edit;
  const visibilityAction = getShelfVisibilityAction({
    canEdit,
    canMakePublic: data.is_owner ? !!me?.role?.share_shelfs : !!me?.role?.edit_shelfs,
    isPublic: data.is_public,
  });

  const startRename = () => {
    setDraftName(data.name);
    setEditing(true);
    setActionError(null);
  };

  const saveRename = () => {
    const trimmed = draftName.trim();
    if (!trimmed || trimmed === data.name) {
      setEditing(false);
      return;
    }
    updateShelf.mutate(
      { name: trimmed },
      {
        onSuccess: () => setEditing(false),
        onError: (err) =>
          setActionError(err instanceof ApiError ? err.message : t('Could not rename shelf.')),
      },
    );
  };

  const onDelete = () => {
    if (!window.confirm(t('Delete shelf "{name}"? This cannot be undone.', { name: data.name }))) return;
    deleteShelf.mutate(Number(id), {
      onSuccess: () => navigate('/shelves'),
      onError: (err) =>
        setActionError(err instanceof ApiError ? err.message : t('Could not delete shelf.')),
    });
  };

  const onRemoveBook = (book: Book) => {
    // Optimistically drop from the local list; the query invalidation reconciles.
    setBooks((prev) => prev.filter((b) => b.id !== book.id));
    remove.mutate({ shelfId: Number(id), bookId: book.id });
  };

  const toggleVisibility = () => {
    if (!visibilityAction) return;
    setActionError(null);
    updateShelf.mutate({ is_public: visibilityAction === 'make-public' }, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : t('Could not update shelf.')),
    });
  };

  const toggleKoboSync = () => {
    setActionError(null);
    updateShelf.mutate({ kobo_sync: !data.kobo_sync }, {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : t('Could not update shelf.')),
    });
  };

  // #866 (@auspex): "Kobo sync on" on a shelf does nothing while the account
  // still syncs the whole library — the device pages through every book and
  // never settles on the shelf. Nothing said so, so the mark looked broken.
  // Only warn when the flag is actually known (an older server omits it) and
  // the shelf is one of ours — a public shelf someone else marked is not synced
  // to our device either way.
  const koboMarkInert = Boolean(
    shelfMarksReachDevices(me?.features) && data.kobo_sync && data.is_owner
    && me?.kobo_only_shelves_sync === false,
  );
  const ereaderWording = shelfMarkAudience(me?.features) === 'ereader';

  const enableShelfOnlySync = () => {
    setActionError(null);
    updateProfile.mutate({ kobo_only_shelves_sync: true }, {
      onError: (err) => setActionError(
        err instanceof ApiError ? err.message : t('Could not update your account setting.'),
      ),
    });
  };

  // Move a book up/down in the loaded order, then persist the full order.
  const moveBook = (index: number, dir: -1 | 1) => {
    const next = [...books];
    const target = index + dir;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setBooks(next);
    reorder.mutate(next.map((b) => b.id), {
      onError: (err) => setActionError(err instanceof ApiError ? err.message : t('Could not save order.')),
    });
  };

  return (
    <PageLayout {...layout} titleTestId="shelf-heading" titleFocusable titleHidden={editing}
      bulkBarOpen={selecting && selected.size > 0} count={<>
        {editing ? (
          <div className={styles.renameRow}>
            <input
              className={styles.renameInput}
              value={draftName}
              onChange={(e) => setDraftName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') saveRename();
                if (e.key === 'Escape') setEditing(false);
              }}
              autoFocus
              aria-label={t('Shelf name')}
              maxLength={120}
            />
            <button className={styles.iconBtn} onClick={saveRename} aria-label={t('Save name')} title={t('Save')}>
              <Check size={18} />
            </button>
            <button
              className={styles.iconBtn}
              onClick={() => setEditing(false)}
              aria-label={t('Cancel rename')}
              title={t('Cancel')}
            >
              <X size={18} />
            </button>
          </div>
        ) : (
          <span
            className={styles.visibility}
            title={data.is_public ? t('Public shelf') : t('Private shelf')}
          >
            {data.is_public ? <Globe size={16} /> : <Lock size={16} />}
          </span>
        )}
        <span className={styles.count}>
          {total === 1
            ? t('{count} book', { count: total })
            : t('{count} books', { count: total })}
        </span>
      </>}>
      <div ref={topRef} className={styles.controls}>
        <div className={styles.subRow}>
          <button type="button"
            className={selecting ? styles.manageBtnActive : styles.manageBtn}
            aria-pressed={selecting} disabled={bulkBusy} title={t('Select multiple')}
            onClick={() => {
              selectAllRequest.current += 1;
              setSelectAllBusy(false);
              setSelecting((value) => !value);
              setSelected(new Set());
              setReordering(false);
            }}>
            <ListChecks size={15} aria-hidden="true" /> {selecting ? t('Done') : t('Select')}
          </button>
          {selecting && (
            <button type="button" className={styles.manageBtn}
              onClick={() => { void selectAllBooks(); }}
              disabled={selectAllBusy || bulkBusy || isFetching || total === 0}
              aria-busy={selectAllBusy}>
              {selectAllBusy ? t('Selecting…') : t('Select all {count} books', { count: total })}
            </button>
          )}
          <select
            className={styles.sortSelect}
            value={sort}
            onChange={(event) => changeSort(event.target.value)}
            aria-label={t('Sort order')} disabled={bulkBusy}
          >
            {SHELF_SORT_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {t(option.label)}
              </option>
            ))}
          </select>
          {canEdit && <Link href={`/shelf/${id}/edit`} className={styles.manageBtn}>{t('Settings')}</Link>}
          {canEdit && !editing && (
            <div className={styles.manage}>
              <button className={styles.manageBtn} onClick={() => setAddingBooks(true)} disabled={bulkBusy}>
                <Plus size={14} /> {t('Add books')}
              </button>
              <button className={styles.manageBtn} onClick={startRename}>
                <Pencil size={14} /> {t('Rename')}
              </button>
              {visibilityAction && (
                <button className={styles.manageBtn} onClick={toggleVisibility} disabled={updateShelf.isPending}>
                  {visibilityAction === 'make-private'
                    ? <Lock size={14} aria-hidden="true" focusable={false} />
                    : <Globe size={14} aria-hidden="true" focusable={false} />}
                  {visibilityAction === 'make-private' ? t('Make private') : t('Make public')}
                </button>
              )}
              {data.is_owner && shelfMarksReachDevices(me?.features) && (
                <button className={data.kobo_sync ? styles.manageBtnActive : styles.manageBtn}
                  onClick={toggleKoboSync} disabled={updateShelf.isPending}>
                  <Smartphone size={14} /> {ereaderWording
                    ? (data.kobo_sync ? t('E-reader sync on') : t('Enable e-reader sync'))
                    : (data.kobo_sync ? t('Kobo sync on') : t('Enable Kobo sync'))}
                </button>
              )}
              {sort === 'stored' && total > 1 && (reordering || !hasMore) && (
                <button className={reordering ? styles.manageBtnActive : styles.manageBtn}
                  disabled={bulkBusy}
                  onClick={() => { clearSelection(); setScrolledPage(1); setReordering((v) => !v); }}>
                  <ArrowUpDown size={14} /> {reordering ? t('Done reordering') : t('Reorder')}
                </button>
              )}
              <button className={styles.manageBtnDanger} onClick={onDelete} disabled={deleteShelf.isPending}>
                <Trash2 size={14} /> {t('Delete')}
              </button>
            </div>
          )}
          {total > 0 && <ViewSettingsMenu exportDisabled={bulkBusy || isFetching || isPlaceholderData || !!error}
            exportSource={{ source: 'shelf', id: Number(id), params: { sort } }}
            triggerClassName={styles.manageBtn} toggles={<CardDisplayToggles display={cardDisplay} />}>
            <DensityChoice density={density} onChange={setDensity} />
            <PagingChoice paging={paging} onChange={setPaging} booksPerPage={booksPerPage} />
          </ViewSettingsMenu>}
        </div>
        {actionError && <p className={styles.actionError}>{actionError}</p>}
        {selectAllError && <p className={styles.actionError}>{selectAllError}</p>}

        {koboMarkInert && (
          <div className={styles.koboNotice} role="status">
            <Info size={18} className={styles.koboNoticeIcon} aria-hidden="true" />
            <div className={styles.koboNoticeBody}>
              <p className={styles.koboNoticeText}>
                {ereaderWording
                  ? t('Your e-readers are still set to sync your whole library, so marking this shelf does nothing on its own. Switch your account to shelf-only syncing to make it take effect.')
                  : t('Your Kobo is still set to sync your whole library, so marking this shelf does nothing on its own. Switch your account to shelf-only syncing to make it take effect.')}
              </p>
              <p className={styles.koboNoticeFine}>
                {ereaderWording
                  ? t('Books that are not on an e-reader sync shelf then leave the e-reader\'s library on its next sync. They stay in your library here.')
                  : t('Books that are not on a Kobo-sync shelf are then removed from the device on its next sync. They stay in your library here.')}
              </p>
              <div className={styles.koboNoticeActions}>
                <button
                  className={styles.koboNoticeBtn}
                  onClick={enableShelfOnlySync}
                  disabled={updateProfile.isPending}
                >
                  {updateProfile.isPending
                    ? t('Saving…')
                    : t('Sync only my selected shelves')}
                </button>
                <Link href="/account" className={styles.koboNoticeLink}>
                  {t('Account settings')}
                </Link>
              </div>
            </div>
          </div>
        )}
      </div>

      {books.length === 0 && !isFetching ? (
        <EmptyState message={t("This shelf is empty. Add books from any book's page.")} />
      ) : reordering ? (
        <ol className={styles.reorderList}>
          {books.map((book, i) => (
            <li key={book.id} className={styles.reorderItem}>
              <span className={styles.reorderPos}>{i + 1}</span>
              <span className={styles.reorderTitle}>{book.title}</span>
              <span className={styles.reorderControls}>
                <button className={styles.iconBtn} onClick={() => moveBook(i, -1)}
                  disabled={i === 0 || loadingRest || reorder.isPending} aria-label={t('Move up')}>
                  <ArrowUp size={16} />
                </button>
                <button className={styles.iconBtn} onClick={() => moveBook(i, 1)}
                  disabled={i === books.length - 1 || loadingRest || reorder.isPending} aria-label={t('Move down')}>
                  <ArrowDown size={16} />
                </button>
              </span>
            </li>
          ))}
        </ol>
      ) : (
        <>
          <div ref={gridRef} className={`${styles.grid} ${styles[`density_${density}`]}`} data-testid="shelf-grid">
            {books.map((book, i) => (
              <BookCard
                key={book.id}
                book={book}
                selectable={selecting} selectionDisabled={bulkBusy || selectAllBusy}
                selected={selected.has(book.id)}
                onToggleSelect={toggleSelect}
                style={{ animationDelay: i < 24 ? `${i * 35}ms` : '0ms' }}
                onRemove={canEdit && !selecting ? onRemoveBook : undefined}
                removeLabel={t('Remove from shelf')}
                canRead={!!me?.role?.viewer}
                hideActions={cardDisplay.actionsHidden}
                hideReadingTags={cardDisplay.readingTagsHidden}
                hideShelfTags={cardDisplay.shelfTagsHidden}
                excludeShelfId={Number(id)}
                customColumnDefinitions={customColumns}
                {...addProps(book)}
              />
            ))}
          </div>

          {paged && <Pager page={page} pages={pages} busy={isPlaceholderData} onPage={turnPage} />}
          {hasMore && (
            <div ref={sentinelRef} className={styles.loadMore}>
              {isFetching && (
                <>
                  <Spinner size={16} /> {t('Loading…')}
                </>
              )}
            </div>
          )}
        </>
      )}
      {selecting && selected.size > 0 && (
        <BulkBar key={id} ids={[...selected]} books={books} sharedShelf
          currentShelf={canEdit ? Number(id) : undefined}
          personalLibrary={me?.library_mode === 'personal_library'}
          onClear={clearSelection}
          onRetryable={(failedIds) => setSelected(new Set(failedIds))}
          onChanged={refreshAfterBulk} onBusyChange={setBulkBusy}
          actionsDisabled={selectAllBusy} />
      )}
      {addingBooks && (
        <ShelfAddBooks shelfId={Number(id)} onClose={() => setAddingBooks(false)}
          onAdded={() => refreshAfterBulk([])} />
      )}
    </PageLayout>
  );
}
