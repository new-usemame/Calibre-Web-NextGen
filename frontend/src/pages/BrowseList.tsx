import { useEffect, useMemo, useState, useDeferredValue } from 'react';
import { Link } from 'wouter';
import { LayoutGrid, List, Search, Pencil, Trash2, Check, X, Merge } from 'lucide-react';
import { useEntityList, usePagedEntityList, useMe, useRenameValue, useDeleteTag, tagConflictOf } from '../lib/queries';
import type { TagConflict, TagWriteResult } from '../lib/queries';
import { SPA_ROUTES } from '../lib/routes';
import { ApiError } from '../lib/api';
import { SpinnerCentered } from '../components/Spinner';
import { BookCover } from '../components/BookCover';
import { EmptyState } from '../components/EmptyState';
import { useI18n } from '../lib/i18n';
import { useAnnouncer } from '../lib/a11y/announcer';
import { usePersistentBool } from '../lib/usePersistentBool';
import { useIntersectionObserver } from '../lib/useIntersectionObserver';
import { browserLocale } from '../lib/locale';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './BrowseList.module.css';

interface BrowseListProps {
  /** Endpoint/route segment, e.g. "authors". */
  plural: 'authors' | 'series' | 'tags' | 'publishers' | 'languages' | 'ratings' | 'formats';
  /** Heading, e.g. "Authors". */
  title: string;
}

/** One tag or publisher row with in-place rename, and delete for tags (#973).
 *
 *  Publishers get rename (and merge on a collision) only: a book has one
 *  publisher, so deleting one would leave books with none.
 *
 *  The reporter asked for these "where I can see all the tags, so I can more
 *  easily dedupe and consolidate" — the tag's own page already had rename, and
 *  bouncing into each tag to compare it with its neighbour is the ergonomics
 *  problem. Each row owns its own mutations, which is why this is a component
 *  rather than inline JSX in the map.
 */
type AddedRule = NonNullable<TagWriteResult['rule']>;

/** "Also add a rule": a Tags page edit is a one-off unless an admin asks for it
 *  to become a clean-up rule too (Discussion #2481). Unticked by default, and
 *  only offered to admins, since the clean-up map is admin-managed. */
function AddRuleBox({ id, checked, onChange }: { id: string; checked: boolean; onChange: (next: boolean) => void }) {
  const { t } = useI18n();
  return (
    <label className={styles.rowRule} htmlFor={id}>
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {t('Also add a rule in Metadata clean-up')}
    </label>
  );
}

function TagRow({ id, name, count, href, kind = 'tag', canAddRule = false, onRule }: {
  id: number | string; name: string; count: number; href: string; kind?: 'tag' | 'publisher';
  canAddRule?: boolean; onRule?: (rule: AddedRule) => void;
}) {
  const { t } = useI18n();
  const announce = useAnnouncer();
  const isTag = kind === 'tag';
  const rename = useRenameValue(isTag ? 'tags' : 'publishers', id);
  const remove = useDeleteTag(id);
  const [mode, setMode] = useState<'idle' | 'rename' | 'delete'>('idle');
  const [draft, setDraft] = useState(name);
  const [err, setErr] = useState('');
  const [conflict, setConflict] = useState<TagConflict | null>(null);
  const [addRule, setAddRule] = useState(false);

  const close = () => { setMode('idle'); setErr(''); setConflict(null); setAddRule(false); };
  const failure = (error: unknown, fallback: string) => {
    if (error instanceof ApiError) {
      const messages: Record<number, string> = {
        400: isTag ? t('Enter a valid tag name') : t('Enter a valid publisher name'),
        401: t('You must be signed in'),
        403: t('You are not allowed to edit metadata'),
        404: isTag ? t('Tag not found') : t('Publisher not found'),
      };
      return messages[error.status] ?? fallback;
    }
    return fallback;
  };

  const submit = (next: string, merge?: boolean) => {
    rename.mutate({ name: next, merge, addRule: canAddRule && addRule }, {
      onSuccess: (result) => {
        announce(result.merged
          ? t('Merged into {name}', { name: result.name })
          : isTag ? t('Tag renamed to {name}', { name: result.name }) : t('Publisher renamed to {name}', { name: result.name }));
        if (result.rule) onRule?.(result.rule);
        close();
      },
      onError: (error) => {
        // A named collision is the merge offer, not a failure (#973).
        const found = tagConflictOf(error);
        if (found && !merge) { setConflict(found); setErr(''); return; }
        setConflict(null);
        setErr(failure(error, isTag ? t('Could not rename tag') : t('Could not rename publisher')));
      },
    });
  };

  if (mode === 'rename') {
    return (
      <li className={styles.rowEditing}>
        <form className={styles.rowForm} onSubmit={(e) => {
          e.preventDefault();
          const next = draft.trim();
          setConflict(null);
          if (!next) { setErr(isTag ? t('Tag name cannot be empty') : t('Publisher name cannot be empty')); return; }
          submit(next);
        }}>
          <label className="sr-only" htmlFor={`tag-rename-${id}`}>{isTag ? t('Tag name') : t('Publisher name')}</label>
          <input id={`tag-rename-${id}`} className={styles.rowInput} value={draft} autoFocus
            aria-invalid={!!err} aria-describedby={err ? `tag-rename-err-${id}` : undefined}
            onKeyDown={(e) => { if (e.key === 'Escape') close(); }}
            onChange={(e) => setDraft(e.target.value)} />
          <button type="submit" className={styles.rowAction} disabled={rename.isPending}
            aria-label={isTag ? t('Save tag name') : t('Save publisher name')}><Check size={17} aria-hidden="true" focusable={false} /></button>
          <button type="button" className={styles.rowAction} onClick={close}
            aria-label={t('Cancel')}><X size={17} aria-hidden="true" focusable={false} /></button>
          {canAddRule && <AddRuleBox id={`tag-rename-rule-${id}`} checked={addRule} onChange={setAddRule} />}
          {err && <span id={`tag-rename-err-${id}`} className={styles.rowError} role="alert">{err}</span>}
          {conflict && (
            <div className={styles.rowConfirm} role="alert">
              <span>{isTag
                ? (conflict.count === 1
                  ? t('“{name}” already exists on {count} book. Merge this tag into it?', { name: conflict.name, count: conflict.count })
                  : t('“{name}” already exists on {count} books. Merge this tag into it?', { name: conflict.name, count: conflict.count }))
                : (conflict.count === 1
                  ? t('“{name}” already exists on {count} book. Merge this publisher into it?', { name: conflict.name, count: conflict.count })
                  : t('“{name}” already exists on {count} books. Merge this publisher into it?', { name: conflict.name, count: conflict.count }))}</span>
              <button type="button" className={styles.rowAction} disabled={rename.isPending}
                onClick={() => submit(conflict.name, true)}
                aria-label={t('Merge into {name}', { name: conflict.name })}>
                <Merge size={16} aria-hidden="true" focusable={false} />
                <span className={styles.actionLabel}>{t('Merge')}</span>
              </button>
              <button type="button" className={styles.rowAction} onClick={() => setConflict(null)}
                aria-label={t('Cancel')}><X size={16} aria-hidden="true" focusable={false} /></button>
            </div>
          )}
        </form>
      </li>
    );
  }

  if (mode === 'delete' && isTag) {
    return (
      <li className={styles.rowEditing}>
        <div className={styles.rowConfirm} role="alert">
          <span>{count === 1
            ? t('Delete “{name}”? It is removed from {count} book, which is kept.', { name, count })
            : t('Delete “{name}”? It is removed from {count} books, which are kept.', { name, count })}</span>
          <button type="button" className={styles.rowDanger} disabled={remove.isPending}
            aria-label={t('Confirm delete tag {name}', { name })}
            onClick={() => remove.mutate(canAddRule && addRule, {
              onSuccess: (result) => {
                announce(t('Deleted tag {name}', { name: result.name }));
                if (result.rule) onRule?.(result.rule);
                close();
              },
              onError: (error) => setErr(failure(error, t('Could not delete tag'))),
            })}>
            <Trash2 size={16} aria-hidden="true" focusable={false} />
            <span className={styles.actionLabel}>{t('Delete')}</span>
          </button>
          <button type="button" className={styles.rowAction} onClick={close}
            aria-label={t('Cancel')}><X size={16} aria-hidden="true" focusable={false} /></button>
          {canAddRule && <AddRuleBox id={`tag-delete-rule-${id}`} checked={addRule} onChange={setAddRule} />}
          {err && <span className={styles.rowError} role="alert">{err}</span>}
        </div>
      </li>
    );
  }

  // The link and the buttons are siblings — a button nested inside an anchor is
  // invalid and unreachable by keyboard.
  return (
    <li className={styles.rowWithActions}>
      <Link href={href} className={styles.item}>
        <span className={styles.name}>{name}</span>
        <span className={styles.badge}>{count}</span>
      </Link>
      <span className={styles.rowActions}>
        <button type="button" className={styles.rowAction}
          onClick={() => { setDraft(name); setErr(''); setConflict(null); setMode('rename'); }}
          aria-label={isTag ? t('Rename tag {name}', { name }) : t('Rename publisher {name}', { name })}>
          <Pencil size={16} aria-hidden="true" focusable={false} />
        </button>
        {isTag && (
          <button type="button" className={styles.rowAction}
            onClick={() => { setErr(''); setMode('delete'); }}
            aria-label={t('Delete tag {name}', { name })}>
            <Trash2 size={16} aria-hidden="true" focusable={false} />
          </button>
        )}
      </span>
    </li>
  );
}

export function BrowseList(props: BrowseListProps) {
  // Wouter renders the same component type for Authors, Series, Tags, etc. Key
  // the view by its route scope so list-specific filters reset on navigation.
  return <BrowseListContent key={props.plural} {...props} />;
}

function BrowseListContent({ plural, title }: BrowseListProps) {
  const { t, locale } = useI18n();
  const paged = plural === 'authors' || plural === 'series' || plural === 'publishers';
  const fullList = useEntityList(paged ? '' : plural);
  const me = useMe().data;
  const canEditTags = (plural === 'tags' || plural === 'publishers') && !!me?.role?.edit;
  const canAddRule = canEditTags && !!me?.role?.admin;
  const [addedRule, setAddedRule] = useState<AddedRule | null>(null);
  const [q, setQ] = useState('');
  const minimumScope: 'authors' | 'series' | null = plural === 'authors' || plural === 'series' ? plural : null;
  const hasBookCountFilter = minimumScope !== null;
  const [minimumBooks, setMinimumBooks] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedQ(q.trim()), 250);
    return () => clearTimeout(timer);
  }, [q]);
  const [compact, setCompact] = usePersistentBool('cwng:browse-list-compact', false);
  const translatedItems = useMemo(() => {
    const translated = t(title);
    return translated.toLocaleLowerCase(browserLocale(locale));
  }, [locale, t, title]);

  // #1396 — the per-row rename/delete buttons (#973) only render for an editor,
  // and they are what crowds the name out of the track, so the wider track is
  // scoped to the same condition rather than applied to every browse list.
  // For non-editor tag views we apply gridTags (same 300px floor) so the grid
  // stays at ~4 columns instead of the dense ~6-column default.
  const gridClass = canEditTags
    ? `${styles.grid} ${styles.gridWithActions}`
    : plural === 'tags'
    ? `${styles.grid} ${styles.gridTags}`
    : styles.grid;

  // Typing stays responsive on 10k-entity libraries: the filter re-runs at
  // deferred priority instead of on every keystroke (#1813 item 6).
  const deferredQ = useDeferredValue(q);
  const parsedMinimum = !hasBookCountFilter || minimumBooks.trim() === '' ? null : Number(minimumBooks);
  const minimumInvalid = hasBookCountFilter && minimumBooks.trim() !== '' &&
    (!/^\d+$/.test(minimumBooks.trim()) || !Number.isSafeInteger(parsedMinimum) || (parsedMinimum ?? 0) < 1);
  const pages = usePagedEntityList(plural, debouncedQ, minimumInvalid ? null : parsedMinimum, paged && !minimumInvalid);
  const data = paged ? pages.data?.pages[0] : fullList.data;
  const isLoading = paged ? pages.isLoading : fullList.isLoading;
  const error = paged ? pages.error : fullList.error;
  const items = useMemo(() => {
    if (minimumInvalid) return [];
    if (paged) return pages.data?.pages.flatMap((page) => page.items) ?? [];
    const needle = deferredQ.trim().toLowerCase();
    return (fullList.data?.items ?? []).filter((e) => !needle || e.name.toLowerCase().includes(needle));
  }, [paged, pages.data, fullList.data, deferredQ, minimumInvalid]);
  const totalItems = paged ? pages.data?.pages[0]?.unfiltered_total ?? 0 : data?.items.length ?? 0;
  const shownItems = minimumInvalid ? 0 : paged ? pages.data?.pages[0]?.total ?? 0 : items.length;
  const sentinelRef = useIntersectionObserver({
    onIntersect: () => { void pages.fetchNextPage(); },
    enabled: paged && !minimumInvalid && q.trim() === debouncedQ &&
      !!pages.hasNextPage && !pages.isFetching && !pages.isPlaceholderData && !pages.error,
  });

  return (
    <PageLayout title={t(title)} icon={PAGE_ICONS[plural]} count={data && totalItems} actions={
        <div className={styles.viewToggle} role="group" aria-label={t('View')}>
          <button type="button" onClick={() => setCompact(false)} aria-pressed={!compact} aria-label={t('Grid view')}>
            <LayoutGrid size={17} aria-hidden="true" focusable={false} />
          </button>
          <button type="button" onClick={() => setCompact(true)} aria-pressed={compact} aria-label={t('List view')}>
            <List size={17} aria-hidden="true" focusable={false} />
          </button>
        </div>
      }>

      {data && (hasBookCountFilter || data.items.length > 8) && (
        <div className={styles.filters}>
          <div className={styles.searchWrap}>
            <Search size={15} className={styles.searchIcon} aria-hidden="true" />
            <input
              type="search"
              className={styles.searchInput}
              placeholder={t('Filter {items}…', { items: translatedItems })}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              aria-label={t('Filter {items}', { items: translatedItems })}
            />
          </div>
          {hasBookCountFilter && (
            <div className={styles.minimumWrap}>
              <label htmlFor="minimum-books">{t('Minimum books')}</label>
              <input
                id="minimum-books"
                type="text"
                inputMode="numeric"
                className={styles.minimumInput}
                value={minimumBooks}
                onChange={(e) => setMinimumBooks(e.target.value)}
                aria-invalid={minimumInvalid || undefined}
                aria-describedby={minimumInvalid ? 'minimum-books-error' : 'minimum-books-help'}
              />
              <span id="minimum-books-help" className={styles.filterHelp}>{t('Leave blank to show any number of books. The minimum is inclusive.')}</span>
              {minimumInvalid && <span id="minimum-books-error" className={styles.filterError} role="alert">{t('Enter a whole number of at least 1.')}</span>}
            </div>
          )}
        </div>
      )}

      {addedRule && <p className={styles.resultStatus} role="status" aria-live="polite">
        {addedRule.targets.length === 0
          ? t('Rule added: “{from}” is dropped when the clean-up rules are applied.', { from: addedRule.incoming })
          : t('Rule added: “{from}” becomes “{to}” when the clean-up rules are applied.',
            { from: addedRule.incoming, to: addedRule.targets.join(', ') })}{' '}
        <Link href={SPA_ROUTES.adminValueMaps}>{t('Open Metadata clean-up')}</Link>
      </p>}

      {hasBookCountFilter && data && <p className={styles.resultStatus} role="status" aria-live="polite">
        {t('Showing {shown} of {total} {items}.', { shown: shownItems, total: totalItems, items: translatedItems })}
      </p>}

      {isLoading ? (
        <SpinnerCentered size={36} />
      ) : error ? (
        <EmptyState message={error instanceof Error ? error.message : t('Failed to load.')} />
      ) : items.length === 0 ? (
        <EmptyState message={minimumInvalid ? t('Correct the minimum books value to see results.') : (q || parsedMinimum !== null)
          ? t('No matching {items} for the selected filters.', { items: translatedItems })
          : t('No {items} yet.', { items: translatedItems })} />
      ) : (
        <ul className={compact ? styles.list : gridClass} role="list">
          {items.map((e) => {
            const href = `/${plural}/${encodeURIComponent(String(e.id))}`;
            return canEditTags ? (
              <TagRow key={String(e.id)} id={e.id} name={e.name} count={e.count} href={href}
                kind={plural === 'publishers' ? 'publisher' : 'tag'} canAddRule={canAddRule} onRule={setAddedRule} />
            ) : (
              <li key={String(e.id)}>
                <Link href={href} className={styles.item}>
                  {!compact && plural === 'series' && e.cover_url && (
                    <div className={styles.seriesCover} aria-hidden="true">
                      <BookCover coverUrl={e.cover_url} title={e.name} />
                    </div>
                  )}
                  <span className={styles.name}>{e.name}</span>
                  <span className={styles.badge}>{e.count}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      {paged && items.length > 0 && pages.hasNextPage && (
        <div ref={sentinelRef} style={{ height: 1 }} aria-hidden="true" />
      )}
      {paged && pages.isFetchingNextPage && <SpinnerCentered size={24} />}
    </PageLayout>
  );
}
