import { CardDisplayToggles, DensityChoice, PagingChoice, ViewSettingsMenu } from '../components/ViewSettingsMenu';
import { useShelfDragSelection } from '../components/ShelfDrag';
import { useState, useEffect, useLayoutEffect, useRef } from 'react';
import { Link, useLocation } from 'wouter';
import { useIntersectionObserver } from '../lib/useIntersectionObserver';
import { Copy, Trash2, Pencil, Smartphone, Info, ListChecks } from 'lucide-react';
import {
  useMagicShelfBooks, useDeleteMagicShelf, useDuplicateMagicShelf,
  useToggleMagicShelfKoboSync, useMe, useUpdateProfile, useMagicShelves,
} from '../lib/queries';
import { BulkBar } from '../components/BulkBar';
import { BookCard } from '../components/BookCard';
import { useAddBookToLibrary } from '../lib/useAddBookToLibrary';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { useT } from '../lib/i18n';
import { useRangeSelection } from '../lib/useRangeSelection';
import type { Book } from '../lib/api';
import { apiGet, ApiError } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Shelf.module.css';
import { useCatalogDensity } from '../lib/catalogDensity';
import { useCatalogRowsPerLoad } from '../lib/catalogRowsPerLoad';
import { pageCount, useCatalogPaging, useUrlPage } from '../lib/catalogPaging';
import { Pager } from '../components/Pager';
import { useMeasuredGridColumns } from '../lib/useMeasuredGridColumns';
import { useCardDisplay } from '../lib/useCardDisplay';
import { SORT_OPTIONS } from '../lib/bookSortOptions';
import { selectedCustomColumns } from '../lib/customColumnDisplay';
import { shelfMarkAudience, shelfMarksReachDevices } from '../lib/ereaderWording';
import {
  canonicalMagicShelfSortAdoption,
  customMagicShelfSortOptions,
} from '../lib/magicShelfSort';

function magicShelfSortKey(id: string) {
  return `cwng:magic-shelf-sort:${id}`;
}

function savedMagicShelfSort(id: string) {
  try {
    return localStorage.getItem(magicShelfSortKey(id)) || 'new';
  } catch {
    return 'new';
  }
}

function dedupAppend(prev: Book[], next: Book[]): Book[] {
  const seen = new Set(prev.map((b) => b.id));
  const fresh = next.filter((b) => !seen.has(b.id));
  return fresh.length ? [...prev, ...fresh] : prev;
}

/** Books per request before the grid has been measured (the old fixed size). */
const MAGIC_SHELF_FALLBACK_PER_PAGE = 24;

/** Native view of a saved smart shelf's matching books, with duplicate/delete. */
export function MagicShelfView({ id }: { id: string }) {
  const cardDisplay = useCardDisplay();
  const t = useT();
  const announce = useAnnouncer();
  const [, navigate] = useLocation();
  // Pages instead of endless scrolling (#1625): the address then holds the page.
  const [paging, setPaging] = useCatalogPaging();
  const paged = paging === 'pages';
  const [urlPage, setUrlPage] = useUrlPage();
  const [scrolledPage, setScrolledPage] = useState(1);
  const page = paged ? urlPage : scrolledPage;
  const firstPage = () => { setScrolledPage(1); setUrlPage(1, { replace: true }); };
  // The Library's density choice, like regular shelves (#980).
  const [density, setDensity] = useCatalogDensity();
  const [bulkBusy, setBulkBusy] = useState(false);
  const [revision, setRevision] = useState(0);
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
  const [sortState, setSortState] = useState(() => ({
    shelfId: id,
    value: savedMagicShelfSort(id),
    persist: true,
  }));
  // Route reuse can render once before its reset effect. Resolve that render
  // against the new shelf's own saved value, never the prior shelf's value.
  const sort = sortState.shelfId === id ? sortState.value : savedMagicShelfSort(id);
  const [books, setBooks] = useState<Book[]>([]);
  const addProps = useAddBookToLibrary(setBooks);
  const toggleSelect = useRangeSelection(setSelected, books.map((book) => book.id), selecting);
  const accKey = useRef('');
  const [rowsChoice] = useCatalogRowsPerLoad();
  const rowsPerLoad = Number(rowsChoice);
  // Whole rows per request, as on regular shelves and the Library: rows x the
  // columns the grid really renders. The first request waits for that
  // measurement (fail-open after a moment) instead of fetching at a guess and
  // refetching (#980, #1144).
  const { gridRef, columns, measured: gridMeasured } = useMeasuredGridColumns({
    fallbackColumns: Math.ceil(MAGIC_SHELF_FALLBACK_PER_PAGE / rowsPerLoad),
    minWidthVar: '--shelf-grid-min',
    layoutKey: density,
  });
  // Page N of an infinite scroll is only meaningful at the page size page 1 used,
  // so follow the live measurement while on page 1 and hold that size once
  // scrolling has started: a window resize mid-scroll then cannot skip or repeat
  // books, and the next sort, bulk change or shelf starts afresh at page 1.
  const pageSizeRef = useRef(rowsPerLoad * columns);
  if (page === 1) pageSizeRef.current = rowsPerLoad * columns;
  const booksPerPage = useMe().data?.display?.books_per_page || MAGIC_SHELF_FALLBACK_PER_PAGE;
  const perPage = paged ? booksPerPage : pageSizeRef.current;
  const magicShelves = useMagicShelves();
  const { data, isLoading, isFetching, isPlaceholderData, error } = useMagicShelfBooks(
    id, page, sort, revision, perPage, gridMeasured,
  );
  const del = useDeleteMagicShelf();
  const dup = useDuplicateMagicShelf();
  const { data: me } = useMe();
  const toggleKobo = useToggleMagicShelfKoboSync(id);
  const updateProfile = useUpdateProfile();

  const selectAllBooks = async () => {
    const requestId = ++selectAllRequest.current;
    setSelectAllBusy(true);
    setSelectAllError('');
    announce(t('Selecting all books in this view…'));
    try {
      const params = new URLSearchParams({ select_all: '1', sort });
      const result = await apiGet<{ ids: number[] }>(`/api/v1/magicshelf/${id}?${params.toString()}`);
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
  const [actionError, setActionError] = useState<string | null>(null);
  const [koboWarning, setKoboWarning] = useState<string | null>(null);
  const customColumns = selectedCustomColumns(data?.custom_column_definitions, me);

  // Route reuse: reset paging when the shelf id changes (#612).
  useLayoutEffect(() => {
    selectAllRequest.current += 1;
    setSelectAllBusy(false);
    setSelectAllError('');
    setScrolledPage(1);
    setSelected(new Set());
    setSelecting(false);
    setBooks([]);
    accKey.current = '';
  }, [id]);

  // Keep sort state paired with its shelf so the old value is never written
  // into the new shelf's storage key during route reuse.
  useEffect(() => {
    setSortState({ shelfId: id, value: savedMagicShelfSort(id), persist: true });
  }, [id]);

  useEffect(() => {
    if (sortState.shelfId !== id || !sortState.persist) return;
    try {
      localStorage.setItem(magicShelfSortKey(id), sortState.value);
    } catch {
      // Private browsing and hardened browsers may disable storage.
    }
  }, [id, sortState]);

  // A deleted, disabled, or type-changed custom column is normalized by the
  // server. Adopt that canonical fallback in the control and saved setting.
  // A transient library outage also serves a fallback, but marks it as unsafe
  // to persist so the administrator's configured choice survives recovery.
  useEffect(() => {
    if (!data) return;
    const adoption = canonicalMagicShelfSortAdoption(
      sort, data.sort, isPlaceholderData, data.sort_persistable,
    );
    if (!adoption) return;
    setScrolledPage(1);
    setSortState({ shelfId: id, ...adoption });
  }, [data, id, isPlaceholderData, sort]);

  // Skip placeholder data — accumulating the previous shelf's briefly-served
  // rows under the new id would mix both shelves' books (#612, see Shelf.tsx).
  useEffect(() => {
    if (!data || isPlaceholderData) return;
    const key = `${id}:${sort}:${revision}`;
    if (paged || key !== accKey.current || data.page === 1) { setBooks(data.items); accKey.current = key; }
    else setBooks((p) => dedupAppend(p, data.items));
  }, [data, id, sort, isPlaceholderData, revision, paged]);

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

  // Infinite-scroll sentinel. Called before the conditional early returns below
  // so the hook order stays stable across the loading→loaded transition; `data`
  // is undefined on the first render, so guard `enabled` null-safely (#784).
  const sentinelRef = useIntersectionObserver({
    onIntersect: () => setScrolledPage((p) => p + 1),
    enabled: !paged && !!data && books.length < data.total && !isFetching,
  });

  // The loading state is itself a grid so there is something to measure before
  // the first request is allowed to go out.
  // The sidebar's list usually knows the shelf before its books arrive.
  const known = data ?? magicShelves.data?.items.find((shelf) => String(shelf.id) === id);
  const layout = {
    title: known?.name ?? (error ? t('Smart shelves') : '…'),
    icon: known?.icon || PAGE_ICONS.smartShelves,
    back: { href: '/magic', label: t('Smart shelves') },
  };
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
    return <PageLayout {...layout}>
      <EmptyState message={error instanceof Error ? error.message : t('Smart shelf not found.')} />
    </PageLayout>;
  }

  const total = data.total;
  const hasMore = !paged && books.length < total;
  const sortOptions = [
    // The Library's own choices, minus "Recent": a smart shelf has no reading
    // activity order. A guest has no ratings to sort by.
    ...SORT_OPTIONS.filter(({ value }) => value !== 'recent'
      && !(me?.role?.anonymous && value.startsWith('rating')))
      .map(({ value, label }) => ({ value, label: t(label) })),
    ...customMagicShelfSortOptions(data.custom_sort_options),
  ];

  // #870 (@auspex, umbrella #867): ordinary shelves have had this button since
  // the SPA landed; smart shelves were the only type you had to open the rule
  // editor to mark. The admin-level "Sync Magic Shelves to Kobo" setting gates
  // whether the mark does anything, so hide the control when it is off rather
  // than let it store inert intent.
  const canKobo = Boolean(
    data.can_kobo_sync && shelfMarksReachDevices(me?.features)
    && me?.features?.kobo_sync_magic_shelves,
  );
  const ereaderWording = shelfMarkAudience(me?.features) === 'ereader';

  const onToggleKobo = () => {
    setActionError(null);
    setKoboWarning(null);
    toggleKobo.mutate(!data.kobo_sync, {
      onSuccess: (res) => setKoboWarning(res?.warning ?? null),
      onError: (err) => setActionError(
        err instanceof ApiError ? err.message : t('Could not update shelf.'),
      ),
    });
  };

  // Same trap as #866 on ordinary shelves: the per-shelf mark does nothing
  // while the account still syncs the whole library to the device.
  const koboMarkInert = Boolean(
    canKobo && data.kobo_sync && me?.kobo_only_shelves_sync === false,
  );

  const enableShelfOnlySync = () => {
    setActionError(null);
    updateProfile.mutate({ kobo_only_shelves_sync: true }, {
      onError: (err) => setActionError(
        err instanceof ApiError ? err.message : t('Could not update your account setting.'),
      ),
    });
  };

  return (
    <PageLayout {...layout} bulkBarOpen={selecting && selected.size > 0} count={total === 1
      ? t('{count} book', { count: total })
      : t('{count} books', { count: total })}>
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
            onChange={(event) => {
              selectAllRequest.current += 1;
              setSelectAllBusy(false);
              firstPage();
              setSortState({ shelfId: id, value: event.target.value, persist: true });
            }}
            aria-label={t('Sort order')} disabled={bulkBusy}
          >
            {sortOptions.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
          {(data.can_edit || data.can_duplicate || canKobo || data.can_delete) && (
            <div className={styles.manage}>
              {data.can_edit && (
                <Link href={`/magic/${id}/edit`} className={styles.manageBtn}>
                  <Pencil size={14} /> {t('Edit')}
                </Link>
              )}
              {data.can_duplicate && (
                <button className={styles.manageBtn} disabled={dup.isPending}
                  onClick={() => dup.mutate(Number(id))}>
                  <Copy size={14} /> {t('Duplicate')}
                </button>
              )}
              {canKobo && (
                <button className={data.kobo_sync ? styles.manageBtnActive : styles.manageBtn}
                  onClick={onToggleKobo} disabled={toggleKobo.isPending}>
                  <Smartphone size={14} /> {ereaderWording
                    ? (data.kobo_sync ? t('E-reader sync on') : t('Enable e-reader sync'))
                    : (data.kobo_sync ? t('Kobo sync on') : t('Enable Kobo sync'))}
                </button>
              )}
              {data.can_delete && (
                <button className={styles.manageBtnDanger} disabled={del.isPending}
                  onClick={() => {
                    if (window.confirm(t('Delete this smart shelf? Your books are not affected.')))
                      del.mutate(Number(id), { onSuccess: () => navigate('/') });
                  }}>
                  <Trash2 size={14} /> {t('Delete')}
                </button>
              )}
            </div>
          )}
          {total > 0 && <ViewSettingsMenu exportDisabled={bulkBusy || isFetching || isPlaceholderData || !!error}
            exportSource={{ source: 'smart_shelf', id: Number(id), params: { sort } }}
            triggerClassName={styles.manageBtn} toggles={<CardDisplayToggles display={cardDisplay} />}>
            <DensityChoice density={density} onChange={setDensity} />
            <PagingChoice paging={paging} onChange={setPaging} booksPerPage={booksPerPage} />
          </ViewSettingsMenu>}
        </div>
        {actionError && <p className={styles.actionError}>{actionError}</p>}
        {selectAllError && <p className={styles.actionError}>{selectAllError}</p>}
        {koboWarning && <p className={styles.actionError} role="status">{koboWarning}</p>}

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
                  {updateProfile.isPending ? t('Saving…') : t('Sync only my selected shelves')}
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
        <EmptyState message={t('No books match this smart shelf right now.')} />
      ) : (
        <>
          <div ref={gridRef} className={`${styles.grid} ${styles[`density_${density}`]}`} data-testid="magic-shelf-grid">
            {books.map((b, i) => (
              <BookCard key={b.id} book={b}
                selectable={selecting} selectionDisabled={bulkBusy || selectAllBusy} selected={selected.has(b.id)} onToggleSelect={toggleSelect}
                hideActions={cardDisplay.actionsHidden} hideReadingTags={cardDisplay.readingTagsHidden}
                hideShelfTags={cardDisplay.shelfTagsHidden}
                canRead={!!me?.role?.viewer} customColumnDefinitions={customColumns}
                membership={b.in_my_library === false ? 'unowned' : undefined} {...addProps(b)}
                style={{ animationDelay: i < 24 ? `${i * 35}ms` : '0ms' }} />
            ))}
          </div>
          {paged && <Pager page={page} pages={pages} busy={isPlaceholderData} onPage={turnPage} />}
          {hasMore && (
            <div ref={sentinelRef} className={styles.loadMore}>
              {isFetching && (<><Spinner size={16} /> {t('Loading…')}</>)}
            </div>
          )}
        </>
      )}
      {selecting && selected.size > 0 && (
        <BulkBar key={id} ids={[...selected]} books={books} sharedShelf
          personalLibrary={me?.library_mode === 'personal_library'}
          onClear={clearSelection}
          onRetryable={(failedIds) => setSelected(new Set(failedIds))}
          onChanged={refreshAfterBulk} onBusyChange={setBulkBusy}
          actionsDisabled={selectAllBusy} />
      )}
    </PageLayout>
  );
}
