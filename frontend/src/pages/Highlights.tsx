import { useEffect, useState } from 'react';
import { Link } from 'wouter';
import { keepPreviousData, useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { LayoutGrid, List, ListChecks, Search, Trash2 } from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { annotationSourceLabel, highlightHref, isInBook } from '../lib/annotationDevices';
import { formatAuthors } from '../lib/authors';
import { useI18n, useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';
import { SPA_ROUTES } from '../lib/routes';
import { usePersistentBool } from '../lib/usePersistentBool';
import { BookCover } from '../components/BookCover';
import { BulkSelectionBar } from '../components/BulkBar';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { HighlightText } from '../components/HighlightText';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import styles from './Highlights.module.css';

interface Highlight {
  annotation_id: string; highlighted_text: string | null; note_text: string | null;
  highlight_color: string | null; position_type: string | null; book_percent: number | null;
  pdf_page: number | null; comic_page: number | null; source: string | null; created_at: string | null;
}
interface HighlightedBook {
  id: number; title: string; authors: string[]; series: string | null; series_index: number | null;
  cover_url: string | null; formats: string[]; count: number; highlights: Highlight[];
}
interface HighlightsPage { items: HighlightedBook[]; books: number; highlights: number; next_page: number | null }

const KEY = 'highlights-by-book';
const DELETED_AT_ONCE = 100;

/** The highlights picked for deletion: annotation id → book id. */
type Picked = ReadonlyMap<string, number>;

/** Every highlight and note of this account, book by book (#3438). */
export function Highlights() {
  const t = useT();
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('recent');
  const [covers, setCovers] = usePersistentBool('cwng:highlights-covers', false);
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Picked>(new Map());
  const [deleting, setDeleting] = useState(false);
  const [problem, setProblem] = useState('');
  const client = useQueryClient();
  const announce = useAnnouncer();
  useEffect(() => {
    const timer = setTimeout(() => setQuery(draft.trim()), 250);
    return () => clearTimeout(timer);
  }, [draft]);

  const pages = useInfiniteQuery({
    queryKey: [KEY, query, sort, covers],
    queryFn: ({ pageParam, signal }) => apiGet<HighlightsPage>(
      `/api/v1/annotations/books?${new URLSearchParams({ q: query, sort, page: String(pageParam), ...(covers ? { view: 'covers' } : {}) })}`, { signal }),
    initialPageParam: 1,
    getNextPageParam: (last) => last.next_page ?? undefined,
    // Another search or order keeps what is shown meanwhile. The two views hold different things.
    placeholderData: (previous, before) => (before?.queryKey[3] === covers ? keepPreviousData(previous) : undefined),
  });
  const books = pages.data?.pages.flatMap((page) => page.items) ?? [];
  const total = pages.data?.pages[0];
  const empty = !!total && total.books === 0;

  const stopSelecting = () => { setSelecting(false); setPicked(new Map()); };
  const pick = (ids: string[], book: number, on: boolean) => setPicked((current) => {
    const next = new Map(current);
    ids.forEach((id) => { if (on) next.set(id, book); else next.delete(id); });
    return next;
  });
  const remove = async (chosen: Picked) => {
    const question = chosen.size === 1 ? t('Delete this highlight or note?') : t('Delete {n} highlights and notes?', { n: chosen.size });
    if (!chosen.size || !window.confirm(`${question}\n\n${t('This can’t be undone. Highlights made on an e-reader can stay on that e-reader until you delete them there too.')}`)) return;
    setDeleting(true); setProblem('');
    const items = [...chosen].map(([annotation_id, book_id]) => ({ annotation_id, book_id }));
    const failed = new Map<string, number>();
    for (let at = 0; at < items.length; at += DELETED_AT_ONCE) {
      const batch = items.slice(at, at + DELETED_AT_ONCE);
      let left = batch.map((item) => item.annotation_id);
      try { left = (await apiPost<{ failed: string[] }>('/api/v1/annotations/delete', { items: batch })).failed; } catch { /* all of them are left */ }
      left.forEach((id) => failed.set(id, chosen.get(id)!));
    }
    await Promise.all([KEY, 'annotations', 'book'].map((key) => client.invalidateQueries({ queryKey: [key] })));
    setDeleting(false);
    if (failed.size) {
      setProblem(t('{n} could not be deleted. Try again.', { n: failed.size }));
      if (selecting) setPicked(failed);
      return;
    }
    announce(chosen.size === 1 ? t('Deleted.') : t('{n} deleted.', { n: chosen.size }));
    if (selecting) stopSelecting();
  };

  return (
    <PageLayout width={covers ? 'wide' : 'text'} title={t('Highlights')} icon={PAGE_ICONS.annotations} count={total?.highlights}
      actions={!(empty && !query) && (
        <div className={styles.actions}>
        {!covers && (
          <div className={styles.views}>
            <button type="button" aria-pressed={selecting} aria-label={t('Select')} title={t('Select')}
              onClick={() => { if (selecting) stopSelecting(); else setSelecting(true); }}>
              <ListChecks size={17} aria-hidden="true" focusable={false} />
            </button>
          </div>
        )}
        <div className={styles.views} role="group" aria-label={t('View')}>
          <button type="button" onClick={() => setCovers(false)} aria-pressed={!covers} aria-label={t('List view')} title={t('List view')}>
            <List size={17} aria-hidden="true" focusable={false} />
          </button>
          <button type="button" onClick={() => { setCovers(true); stopSelecting(); }} aria-pressed={covers} aria-label={t('Cover view')} title={t('Cover view')}>
            <LayoutGrid size={17} aria-hidden="true" focusable={false} />
          </button>
        </div>
        </div>
      )}>
      {!(empty && !query) && (
        <div className={styles.controls}>
          <label className={styles.search}>
            <Search size={16} aria-hidden="true" focusable={false} />
            <input type="search" value={draft} onChange={(event) => setDraft(event.target.value)}
              placeholder={t('Search highlights, notes and books')} aria-label={t('Search highlights, notes and books')} />
          </label>
          <select value={sort} onChange={(event) => setSort(event.target.value)} aria-label={t('Sort by')}>
            <option value="recent">{t('Latest highlight')}</option>
            <option value="oldest">{t('Longest ago')}</option>
            <option value="title">{t('Book title')}</option>
            <option value="author">{t('Author')}</option>
            <option value="count">{t('Most highlights')}</option>
          </select>
        </div>
      )}
      {selecting && !covers && (
        <BulkSelectionBar count={picked.size} sticky busy={deleting} onClear={stopSelecting}>
          <button type="button" className={styles.delete} disabled={!picked.size || deleting} onClick={() => void remove(picked)}>
            <Trash2 size={15} aria-hidden="true" focusable={false} /> {deleting ? t('Deleting…') : t('Delete')}
          </button>
        </BulkSelectionBar>
      )}
      {problem && <p className={styles.problem} role="alert">{problem}</p>}
      {pages.isPending ? <SpinnerCentered size={40} />
        : pages.isError && !books.length ? (
          <SectionError message={t('Could not load highlights and notes.')}
            onRetry={() => void pages.refetch()} retrying={pages.isFetching} />
        ) : empty ? (
          query
            ? <EmptyState icon={Search} message={t('No highlight, note or book matches that.')} />
            : <EmptyState icon={PAGE_ICONS.annotations} title={t('No highlights yet')}
                message={t('Mark a passage while you read, here or on your e-reader, and it shows up on this page.')}>
                <Link href={SPA_ROUTES.importHighlights} className={styles.link}>{t('Import highlights and notes')}</Link>
              </EmptyState>
        ) : (
          <>
            <ul className={covers ? styles.covers : styles.books} role="list">
              {books.map((book) => (covers
                ? <BookTile key={book.id} book={book} />
                : <BookHighlights key={`${book.id}-${query}`} book={book} query={query}
                    picked={selecting ? picked : null} busy={deleting} onPick={pick}
                    onDelete={(id) => void remove(new Map([[id, book.id]]))} />))}
            </ul>
            {pages.hasNextPage && (
              <div className={styles.more}>
                <Button type="button" disabled={pages.isFetchingNextPage} onClick={() => void pages.fetchNextPage()}>
                  {pages.isFetchingNextPage ? t('Loading…') : t('Show more books')}
                </Button>
              </div>
            )}
          </>
        )}
    </PageLayout>
  );
}

/** A cover with the number of highlights in it; it opens them. */
function BookTile({ book }: { book: HighlightedBook }) {
  const t = useT();
  const count = book.count === 1 ? t('1 highlight or note') : t('{n} highlights and notes', { n: book.count });
  return (
    <li>
      <Link href={`/book/${book.id}/annotations`} className={styles.tile} aria-label={`${book.title}, ${count}`} title={count}>
        <span className={styles.tileCover}>
          <BookCover coverUrl={book.cover_url} title={book.title} authors={book.authors} />
          <span className={styles.badge}>{book.count}</span>
        </span>
        <span className={styles.tileTitle} dir="auto">{book.title}</span>
        <span className={styles.muted} dir="auto">{formatAuthors(book.authors)}</span>
      </Link>
    </li>
  );
}

function BookHighlights({ book, query, picked, busy, onPick, onDelete }: {
  book: HighlightedBook; query: string;
  /** What is selected, or null while nothing can be. */
  picked: Picked | null; busy: boolean;
  onPick: (ids: string[], book: number, on: boolean) => void; onDelete: (id: string) => void;
}) {
  const t = useT();
  const { locale } = useI18n();
  const [open, setOpen] = useState(false);
  const all = useQuery({
    queryKey: [KEY, 'book', book.id, query],
    queryFn: () => apiGet<HighlightsPage>(`/api/v1/annotations/books?${new URLSearchParams({ q: query, book: String(book.id) })}`),
    enabled: open,
  });
  const highlights = (open && all.data?.items[0]?.highlights) || book.highlights;
  const hidden = book.count - highlights.length;
  const readable = book.formats.some((format) => ['EPUB', 'KEPUB'].includes(format.toUpperCase()));
  const allPicked = !!picked && highlights.every((row) => picked.has(row.annotation_id));
  const dates = new Intl.DateTimeFormat(locale, { dateStyle: 'medium' });

  return (
    <li className={styles.book}>
      <header className={styles.head}>
        <Link href={`/book/${book.id}`} className={styles.cover} tabIndex={-1} aria-hidden="true">
          <BookCover coverUrl={book.cover_url} title={book.title} authors={book.authors} thumbnail />
        </Link>
        <div className={styles.about}>
          <h2 dir="auto"><Link href={`/book/${book.id}`}>{book.title}</Link></h2>
          <p className={styles.muted} dir="auto">{formatAuthors(book.authors)}</p>
          {book.series && (
            <p className={styles.muted} dir="auto">
              {book.series_index != null ? t('{series} #{n}', { series: book.series, n: String(book.series_index) }) : book.series}
            </p>
          )}
          <Link href={`/book/${book.id}/annotations`} className={styles.link}>
            {book.count === 1 ? t('1 highlight or note') : t('{n} highlights and notes', { n: book.count })}
          </Link>
        </div>
        {picked && (
          <input type="checkbox" className={styles.check} checked={allPicked} disabled={busy}
            aria-label={t('Select all {n}', { n: highlights.length })} title={t('Select all {n}', { n: highlights.length })}
            onChange={() => onPick(highlights.map((row) => row.annotation_id), book.id, !allPicked)} />
        )}
      </header>
      <ul className={styles.list} role="list">
        {highlights.map((row) => {
          const page = row.pdf_page ?? row.comic_page;
          const where = page != null ? t('Page {n}', { n: page }) : row.book_percent != null ? `${row.book_percent}%` : null;
          return (
            <li key={row.annotation_id} className={styles.highlight}>
              <label className={picked ? styles.pickable : undefined}>
                <HighlightText text={row.highlighted_text} note={row.note_text} color={row.highlight_color}
                  positionType={row.position_type} clamp={!open} />
                {picked && (
                  <input type="checkbox" className={styles.check} checked={picked.has(row.annotation_id)} disabled={busy}
                    onChange={(event) => onPick([row.annotation_id], book.id, event.target.checked)} />
                )}
              </label>
              <div className={styles.meta}>
                <span>{[where, annotationSourceLabel(row.source, t), row.created_at && dates.format(new Date(row.created_at))]
                  .filter(Boolean).join(' · ')}</span>
                {!picked && (
                  <span className={styles.rowActions}>
                    {readable && isInBook(row.position_type) && (
                      <Link className={styles.link} href={highlightHref(book.id, row.annotation_id)}>{t('Open in book')}</Link>
                    )}
                    <button type="button" className={styles.trash} disabled={busy} title={t('Delete')}
                      aria-label={t('Delete: {text}', { text: (row.highlighted_text || row.note_text || '').slice(0, 60) })}
                      onClick={() => onDelete(row.annotation_id)}>
                      <Trash2 size={16} aria-hidden="true" focusable={false} />
                    </button>
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      {(hidden > 0 || open) && (
        <button type="button" className={styles.expand} aria-expanded={open} disabled={open && all.isFetching && !all.data}
          onClick={() => setOpen((value) => !value)}>
          {open ? (all.isFetching && !all.data ? t('Loading…') : t('Show fewer')) : t('Show {n} more', { n: hidden })}
        </button>
      )}
      {open && all.isError && <p className={styles.muted} role="alert">{t('Could not load highlights and notes.')}</p>}
    </li>
  );
}
