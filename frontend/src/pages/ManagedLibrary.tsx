import { useState } from 'react';
import { Link } from 'wouter';
import { BookMinus, BookPlus, ChevronLeft, Search } from 'lucide-react';
import { BookCard } from '../components/BookCard';
import { SelectControls, useBookSelection } from '../components/BookSelection';
import { BulkSelectionBar } from '../components/BulkBar';
import { EmptyState } from '../components/EmptyState';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { managedLibraryFailureReason, managedLibrarySummary } from '../lib/bulkRemoval';
import { useCatalogDensity } from '../lib/catalogDensity';
import { useT } from '../lib/i18n';
import {
  managedLibraryIds, useChangeManagedLibrary, useManagedLibrary, type ManagedLibraryQuery,
} from '../lib/queries';
import { useBulkReport } from '../lib/useBulkReport';
import barStyles from '../components/BulkBar.module.css';
import catalogStyles from './Catalog.module.css';
import globalStyles from './GlobalLibrary.module.css';
import styles from './ManagedLibrary.module.css';

/** An administrator chooses the books in another account's My Library (#2352). */
export function ManagedLibrary({ userId }: { userId: number }) {
  const t = useT();
  const [density] = useCatalogDensity();
  const [scope, setScope] = useState<ManagedLibraryQuery['scope']>('chosen');
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('new');
  const view = { scope, search, sort };
  const listing = useManagedLibrary(userId, view);
  const pages = listing.data?.pages ?? [];
  const books = pages.flatMap((page) => page.items);
  const total = pages[0]?.total ?? 0;
  // Kept while another view loads, so that the heading doesn't blink.
  const [lastName, setLastName] = useState('');
  const name = pages[0]?.user.name ?? lastName;
  if (name !== lastName) setLastName(name);

  const change = useChangeManagedLibrary();
  const selection = useBookSelection(books, () => managedLibraryIds(userId, view), true);
  const report = useBulkReport(books, (ids) => selection.setSelected(new Set(ids)));
  const locked = selection.locked || change.isPending;

  const showScope = (next: ManagedLibraryQuery['scope']) => { selection.clear(); setScope(next); };

  const apply = (operation: 'add' | 'remove') => {
    const ids = [...selection.selected];
    if (operation === 'remove' && !window.confirm(t("Remove {n} selected book(s) from {name}'s library? They also leave {name}'s regular shelves and, with Kobo's built-in sync, {name}'s Kobo devices at the next sync. Highlights, notes, bookmarks, and reading progress are kept, and nothing is deleted from the global library.", { n: ids.length, name }))) return;
    change.mutate({ userId, operation, ids }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        selection.clear();
        report(result, managedLibrarySummary(t, operation, name, succeeded, failed), {
          failureReasonFor: (failure) => managedLibraryFailureReason(failure, t),
        });
      },
    });
  };

  const back = (
    <Link href="/admin" className={styles.back}>
      <ChevronLeft size={16} aria-hidden="true" focusable={false} /> {t('Admin')}
    </Link>
  );

  // No such account, or one without a selection of its own.
  if (listing.error && !name) {
    return (
      <main className={catalogStyles.container}>
        {back}
        <EmptyState message={listing.error instanceof Error ? listing.error.message : t('Failed to load books.')} />
      </main>
    );
  }

  return (
    <main className={`${catalogStyles.container} ${selection.active ? catalogStyles.containerBulkActive : ''}`}>
      {back}
      <div className={catalogStyles.header}>
        <h1 className={`${catalogStyles.title} ${styles.title}`}>{name ? t("{name}'s library", { name }) : t('My Library')}</h1>
        {total > 0 && <span className={catalogStyles.count} role="status">{total === 1
          ? t('{count} book', { count: total })
          : t('{count} books', { count: total })}</span>}
      </div>
      <p className={globalStyles.intro}>{scope === 'chosen'
        ? t('The books chosen for this account. Select the ones to take out.')
        : t('Books this account may have but does not. Select the ones to add.')}</p>

      <div className={catalogStyles.toolbar}>
        <div className={globalStyles.scope} role="group" aria-label={t('Library scope')}>
          <button type="button" aria-pressed={scope === 'chosen'} disabled={locked}
            onClick={() => showScope('chosen')}>{t('In this library')}</button>
          <button type="button" aria-pressed={scope === 'available'} disabled={locked}
            onClick={() => showScope('available')}>{t('Not in this library')}</button>
        </div>
        <form className={catalogStyles.searchWrap} onSubmit={(event) => {
          event.preventDefault();
          selection.clear();
          setSearch(query.trim());
        }}>
          <Search size={15} className={catalogStyles.searchIcon} aria-hidden="true" focusable={false} />
          <label className="sr-only" htmlFor="managed-library-search">{t('Search')}</label>
          <input id="managed-library-search" type="search" className={catalogStyles.searchInput}
            value={query} onChange={(event) => setQuery(event.target.value)}
            placeholder={t('Title, author, series, tag or book ID')} />
        </form>
        <select className={catalogStyles.sortSelect} value={sort} aria-label={t('Sort order')}
          onChange={(event) => setSort(event.target.value)}>
          <option value="new">{t('Recently added')}</option>
          <option value="old">{t('Oldest')}</option>
          <option value="abc">{t('Title A–Z')}</option>
          <option value="authaz">{t('Author A–Z')}</option>
          <option value="seriesaz">{t('Series A–Z')}</option>
        </select>
        {total > 0 && <SelectControls selection={selection} total={total}
          disabled={listing.isFetching || change.isPending} />}
      </div>

      {selection.error && <p className={catalogStyles.refreshStatusError}>{selection.error}</p>}

      {listing.isLoading ? <SpinnerCentered size={36} /> : listing.error && books.length === 0 ? (
        <EmptyState message={listing.error instanceof Error ? listing.error.message : t('Failed to load books.')} />
      ) : books.length === 0 ? (
        <EmptyState message={search ? t('No results for "{q}".', { q: search })
          : scope === 'chosen' ? t('No books here.')
            : t('This library already has every book the account may have.')} />
      ) : (
        <div className={`${catalogStyles.grid} ${catalogStyles[`density_${density}`]}`}>
          {books.map((book) => (
            <BookCard key={book.id} book={book} selectable selected={selection.selected.has(book.id)}
              selectionDisabled={locked} onToggleSelect={selection.toggle}
              hideActions hideReadingTags hideShelfTags hideShelfDrag />
          ))}
        </div>
      )}
      {listing.hasNextPage && <div className={catalogStyles.loadMore}>
        <button type="button" className={catalogStyles.loadMoreButton} disabled={listing.isFetching}
          onClick={() => void listing.fetchNextPage()}>{t('Load more')}</button>
        {listing.isFetchingNextPage && <span className={catalogStyles.loadMoreStatus} role="status"><Spinner size={16} />{t('Loading…')}</span>}
      </div>}

      {selection.active && (
        <BulkSelectionBar count={selection.selected.size} onClear={selection.clear} busy={locked}>
          <button type="button" className={`${barStyles.actionPrimary} ${styles.action}`} disabled={locked}
            onClick={() => apply(scope === 'chosen' ? 'remove' : 'add')}>
            {change.isPending ? <Spinner size={15} />
              : scope === 'chosen' ? <BookMinus size={15} aria-hidden="true" focusable={false} />
                : <BookPlus size={15} aria-hidden="true" focusable={false} />}
            {' '}{scope === 'chosen' ? t('Remove from this library') : t('Add to this library')}
          </button>
        </BulkSelectionBar>
      )}
    </main>
  );
}
