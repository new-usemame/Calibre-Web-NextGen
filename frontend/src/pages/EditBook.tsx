import { Fragment, useState, useEffect, useRef, useId, cloneElement, isValidElement, type ReactElement } from 'react';
import { apiGet } from '../lib/api';
import { createPortal } from 'react-dom';
import { Link, useLocation, useSearch } from 'wouter';
import { ChevronLeft, Save, Trash2, Image as ImageIcon, Sparkles, Search, Plus, X, MoreHorizontal } from 'lucide-react';
import {
  useBookMetadata, useUpdateMetadata, useBook, useMe,
  useSetCover, useMetadataSearch, useMetadataProviders, useSetMetadataProviderActive,
  useDeleteBook, useBookSearch, knownBook, type KnownBook,
} from '../lib/queries';
import { endReview, neighbours, readReview, recordOutcome, reviewHref, tally, type ReviewOutcome, type ReviewQueue } from '../lib/reviewQueue';
import { Button } from '../components/Button';
import { MetadataTypeahead } from '../components/MetadataTypeahead';
import { CcValuePicker } from '../components/CcValuePicker';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { StarRating } from '../components/StarRating';
import { ApiKeysPanel, SearchLog, SourceReport, SourceSummary } from '../components/MetadataSources';
import { FileIsbnSuggestions } from '../components/FileIsbnSuggestions';
import { RichTextEditor } from '../components/RichTextEditor';
import type { MetadataUpdate, MetaResult, MetaSearchResponse, EditableCustomColumn, HardcoverExclusions } from '../lib/api';
import { formatAuthors } from '../lib/authors';
import { coverSizeLabel, isLowRes, useCoverSize } from '../lib/coverSize';
import { groupTags, mergeTags } from '../lib/mergeTags';
import { fieldsLeftOut, rememberFields } from '../lib/fetchFields';
import {
  customValuesForForm, isMultilineCustomColumn,
} from '../lib/customColumnMultiline';
import { ApiError, resourceUrl } from '../lib/api';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './EditBook.module.css';
import { canDeleteBooks } from '../lib/permissions';

interface Ident { type: string; val: string }

interface FormState {
  title: string;
  authors: string;
  series: string;
  series_index: string;
  tags: string;
  publishers: string;
  languages: string;
  rating: string;
  comments: string;
  pubdate: string;
  identifiers: Ident[];
  /** Custom-column values keyed by their server key ('custom_column_7').
   *  The comma-separated API format also accepts wrapped lines in the editor. */
  custom: Record<string, string>;
  hardcover: HardcoverExclusions;
}

function RatingSelector({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const t = useT();
  const rating = Number(value) || 0;
  // Half stars are hard to read at a glance, so the slider carries the value as
  // both its accessible text and a hover tooltip.
  const valueText = rating ? t('Rated {rating} out of 5', { rating }) : t('Not rated');
  const setRating = (next: number) => onChange(next > 0 ? String(Math.max(0.5, Math.min(5, next))) : '');
  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    let next: number | null = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowUp') next = rating + 0.5;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') next = rating - 0.5;
    if (e.key === 'Home') next = 0;
    if (e.key === 'End') next = 5;
    if (next !== null) { e.preventDefault(); setRating(next); }
  };
  const choose = (e: React.MouseEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    setRating(Math.ceil(((e.clientX - rect.left) / rect.width) * 10) / 2);
  };
  return (
    <div className={styles.ratingControl}>
      <div className={styles.ratingStars} role="slider" tabIndex={0}
        aria-label={t('Rating')} aria-valuemin={0} aria-valuemax={5} aria-valuenow={rating}
        aria-valuetext={valueText} title={valueText}
        onKeyDown={onKeyDown} onClick={choose}>
        {/* One renderer for both states. Hand-rolling the empty track here gave
            it a different width to <StarRating>'s (no inter-star gap), so the
            whole row re-flowed by 8px the moment a book was rated (#1064). */}
        <StarRating rating={rating * 2} size={26} decorative />
      </div>
      <button type="button" className={styles.clearRating} onClick={() => onChange('')} disabled={!rating}>
        {t('Clear rating')}
      </button>
    </div>
  );
}

/** Which fields a fetched result can contribute, in display order. `has` decides
 *  whether the result actually offers the field (so we only show applicable rows),
 *  and `preview` renders the incoming value in the per-field apply checklist. */
type ApplyKey = 'title' | 'authors' | 'series' | 'tags' | 'publisher' | 'pubdate' | 'pages' | 'rating' | 'description' | 'identifiers' | 'cover';

const PUBLICATION_TIME = /^[T ](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)?$/;

function normalizePublicationDate(raw: MetaResult['publishedDate']) {
  if (typeof raw !== 'string') return;
  const match = /^(\d{4}(?:-\d{2}(?:-\d{2})?)?)(.*)$/.exec(raw.trim());
  if (!match) return;
  const [, calendar, suffix] = match;
  if (suffix && (calendar.length !== 10 || !PUBLICATION_TIME.test(suffix))) return;

  const [year, month = '01', day = '01'] = calendar.split('-');
  if (Number(year) <= 101) return;
  const value = `${year}-${month}-${day}`;
  // Validate the calendar day in UTC so a provider's time or offset cannot shift it.
  const date = new Date(`${value}T00:00:00Z`);
  if (!Number.isFinite(date.getTime()) || !date.toISOString().startsWith(`${value}T`)) return;
  return { value, preview: calendar };
}

const APPLY_FIELDS: { key: ApplyKey; label: string; has: (r: MetaResult) => boolean; preview: (r: MetaResult) => string }[] = [
  { key: 'title', label: 'Title', has: (r) => !!r.title, preview: (r) => r.title },
  { key: 'authors', label: 'Authors', has: (r) => !!r.authors?.length, preview: (r) => formatAuthors(r.authors) },
  { key: 'series', label: 'Series', has: (r) => !!r.series, preview: (r) => `${r.series}${r.series_index ? ` #${r.series_index}` : ''}` },
  { key: 'tags', label: 'Tags', has: (r) => !!r.tags?.length, preview: (r) => (r.tags || []).join(', ') },
  { key: 'publisher', label: 'Publisher', has: (r) => !!r.publisher, preview: (r) => r.publisher || '' },
  { key: 'pubdate', label: 'Published', has: (r) => !!normalizePublicationDate(r.publishedDate), preview: (r) => normalizePublicationDate(r.publishedDate)?.preview || '' },
  { key: 'pages', label: 'Page count', has: (r) => !!r.page_count, preview: (r) => String(r.page_count) },
  { key: 'rating', label: 'Rating', has: (r) => !!r.rating, preview: (r) => `${Math.round(r.rating || 0)} ★` },
  { key: 'description', label: 'Description', has: (r) => !!r.description, preview: (r) => stripTags(r.description || '').slice(0, 140) },
  { key: 'identifiers', label: 'Identifiers', has: (r) => !!r.identifiers && Object.keys(r.identifiers).length > 0, preview: (r) => Object.entries(r.identifiers || {}).map(([k, v]) => `${k}:${v}`).join(', ') },
  { key: 'cover', label: 'Cover', has: (r) => !!r.cover, preview: () => '' },
];

function stripTags(s: string) {
  // Parsing the tagless text decodes entities ("&amp;"); nothing in it can run.
  const text = new DOMParser().parseFromString(s.replace(/<[^>]*>/g, ' '), 'text/html').documentElement.textContent || '';
  return text.replace(/\s+/g, ' ').trim();
}

export function EditBook({ id }: { id: string }) {
  const t = useT();
  const { data: meta, isLoading, error } = useBookMetadata(id);
  const { data: book } = useBook(id);
  const update = useUpdateMetadata(id);
  const setCover = useSetCover(id);
  const me = useMe().data;
  const deleteBook = useDeleteBook(id);
  const [, navigate] = useLocation();

  const [form, setForm] = useState<FormState | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [banner, setBanner] = useState<{ ok: boolean; text: string } | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // Opened from a selection of books: the same page, book after book (#2382).
  const reviewing = new URLSearchParams(useSearch()).has('review');
  const [queue] = useState(() => (reviewing ? readReview(Number(id)) : null));
  const [finished, setFinished] = useState<ReviewQueue | null>(null);
  // "Skip" promises an untouched book, so a cover picked in a review waits for the save.
  const [pendingCover, setPendingCover] = useState<string | null>(null);
  const [applied, setApplied] = useState(false);

  const advance = (outcome: ReviewOutcome) => {
    const done = queue && recordOutcome(Number(id), outcome);
    if (!done) { navigate('/'); return; }
    const { next } = neighbours(done, Number(id));
    if (next !== undefined) navigate(reviewHref(next));
    else { endReview(); setFinished(done); }
  };
  const leaveReview = () => {
    if (!queue) return;
    endReview();
    navigate(queue.returnTo);
  };
  const reviewBar = queue && (
    <ReviewBar queue={queue} id={Number(id)} title={meta?.title} canSave={!!form}
      busy={update.isPending || setCover.isPending}
      applied={applied} problem={banner && !banner.ok ? banner.text : null}
      onSkip={() => advance('skipped')} onStop={leaveReview} />
  );

  useEffect(() => {
    if (!meta) return;
    setForm({
      title: meta.title,
      authors: meta.authors,
      series: meta.series,
      series_index: meta.series_index != null ? String(meta.series_index) : '',
      tags: meta.tags,
      publishers: meta.publishers,
      languages: meta.languages,
      rating: meta.rating ? String(meta.rating) : '',
      comments: meta.comments,
      pubdate: meta.pubdate || '',
      identifiers: (meta.identifiers || []).map((i) => ({ type: i.type, val: i.val })),
      custom: customValuesForForm(meta.custom_columns || []),
      hardcover: meta.hardcover_exclusions ?? {},
    });
    indexChosen.current = false;
    setNextIndex(null);
  }, [meta]);

  // A book put into a series takes the number after the last one there, until
  // somebody picks a number (#3440).
  const indexChosen = useRef(false);
  const [nextIndex, setNextIndex] = useState<string | null>(null);
  const seriesName = form?.series.trim();
  useEffect(() => {
    if (!meta || seriesName === undefined || indexChosen.current) return;
    const own = meta.series_index != null ? String(meta.series_index) : '';
    const fill = (value: string | null) => {
      if (indexChosen.current) return;
      setNextIndex(value);
      setForm((f) => (f && f.series.trim() === seriesName ? { ...f, series_index: value ?? own } : f));
    };
    if (!seriesName || seriesName.toLowerCase() === (meta.series ?? '').trim().toLowerCase()) { fill(null); return; }
    let current = true;
    const timer = setTimeout(() => {
      apiGet<{ next: number | null }>(`/api/v1/metadata/next-series-index?${new URLSearchParams({ series: seriesName, book: String(id) })}`)
        .then(({ next }) => { if (current) fill(next == null ? null : String(next)); })
        .catch(() => { /* the field keeps its number */ });
    }, 350);
    return () => { current = false; clearTimeout(timer); };
  }, [seriesName, meta, id]);

  const layout = {
    width: 'text', title: t('Edit metadata'), icon: PAGE_ICONS.editBook,
    back: queue ? undefined : { href: `/book/${id}`, label: t('Back to book') },
  } as const;
  if (finished) {
    const { saved, skipped } = tally(finished);
    return (
      <PageLayout {...layout}>
        <EmptyState icon={Sparkles} title={t('That was the last book')}
          message={t('{saved} saved, {skipped} left as they were.', { saved, skipped })}>
          <Button type="button" autoFocus onClick={() => navigate(finished.returnTo)}>{t('Back to your books')}</Button>
        </EmptyState>
      </PageLayout>
    );
  }

  if (isLoading || !form) {
    if (error) {
      return (
        <PageLayout {...layout}>
          {reviewBar}
          <EmptyState message={error instanceof Error ? error.message : t('Could not load metadata.')} />
        </PageLayout>
      );
    }
    return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  }

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => (f ? { ...f, [key]: value } : f));

  // Definitions come from the server, not from the form: `form.custom` only
  // carries values, and the datatype decides which control to render.
  const customColumns = meta?.custom_columns ?? [];

  // Apply only the user-selected fields of an online result into the form. Tags
  // join the book's own unless the user chose to replace them (#3132). Cover
  // is applied as a side effect (it isn't a form field). Identifiers merge by
  // type (result overrides same-type rows, keeps the rest).
  const applySelected = (r: MetaResult, sel: Set<ApplyKey>, replaceTags: boolean) => {
    setApplied(true);
    setForm((f) => {
      if (!f) return f;
      const next = { ...f };
      if (sel.has('title') && r.title) next.title = r.title;
      if (sel.has('authors') && r.authors?.length) next.authors = formatAuthors(r.authors);
      if (sel.has('tags') && r.tags?.length) next.tags = mergeTags(replaceTags ? '' : f.tags, r.tags);
      if (sel.has('publisher') && r.publisher) next.publishers = r.publisher;
      if (sel.has('pubdate')) {
        const date = normalizePublicationDate(r.publishedDate);
        if (date) next.pubdate = date.value;
      }
      const pagesKey = meta?.page_count_column;
      if (sel.has('pages') && r.page_count && pagesKey) next.custom = { ...f.custom, [pagesKey]: String(r.page_count) };
      if (sel.has('series') && r.series) {
        next.series = r.series;
        if (r.series_index) { next.series_index = String(r.series_index); indexChosen.current = true; setNextIndex(null); }
      }
      if (sel.has('rating') && r.rating) next.rating = String(Math.round(r.rating));
      if (sel.has('description') && r.description) next.comments = r.description;
      if (sel.has('identifiers') && r.identifiers) {
        const byType = new Map(next.identifiers.map((i) => [i.type.toLowerCase(), i]));
        for (const [type, val] of Object.entries(r.identifiers)) {
          const ty = String(type || '').trim().toLowerCase();
          const vv = String(val ?? '').trim();
          if (ty && vv) byType.set(ty, { type: ty, val: vv });
        }
        next.identifiers = [...byType.values()];
      }
      return next;
    });
    if (sel.has('cover') && r.cover && queue) {
      setPendingCover(r.cover);
    } else if (sel.has('cover') && r.cover) {
      setCover.mutate({ url: r.cover }, {
        onSuccess: () => setBanner({ ok: true, text: t('Cover updated from the selected result.') }),
        onError: (err) => setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Cover update failed.') }),
      });
    }
  };

  const setIdent = (i: number, patch: Partial<Ident>) =>
    setForm((f) => (f ? { ...f, identifiers: f.identifiers.map((row, j) => (j === i ? { ...row, ...patch } : row)) } : f));
  const setCustom = (key: string, value: string) =>
    setForm((f) => (f ? { ...f, custom: { ...f.custom, [key]: value } } : f));
  const addIdent = () => setForm((f) => (f ? { ...f, identifiers: [...f.identifiers, { type: '', val: '' }] } : f));
  const removeIdent = (i: number) => setForm((f) => (f ? { ...f, identifiers: f.identifiers.filter((_, j) => j !== i) } : f));

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    setFieldErrors({});
    const payload: MetadataUpdate = {
      title: form.title,
      authors: form.authors,
      series: form.series,
      series_index: form.series_index,
      tags: form.tags,
      publishers: form.publishers,
      languages: form.languages,
      rating: form.rating ? Number(form.rating) : 0,
      comments: form.comments,
      pubdate: form.pubdate,
      // Drop blank rows; the backend reconciles the rest against existing rows.
      identifiers: form.identifiers
        .map((i) => ({ type: i.type.trim().toLowerCase(), val: i.val.trim() }))
        .filter((i) => i.type && i.val),
      // Custom columns go up flat under their own keys. Only columns the server
      // told us about are in `form.custom`, so this can't invent a key; an empty
      // string clears the value, which is what the classic editor does too.
      ...form.custom,
      hardcover_exclusions: form.hardcover,
    };
    update.mutate(payload, {
      onSuccess: (data) => {
        if (data.errors && Object.keys(data.errors).length > 0) {
          setFieldErrors(data.errors);
          setBanner({ ok: false, text: t('Some fields could not be saved.') });
        } else if (pendingCover) {
          setCover.mutate({ url: pendingCover }, {
            onSuccess: () => advance('saved'),
            onError: (err) => {
              setPendingCover(null);
              setBanner({ ok: false, text: t('Saved, but the cover could not be changed: {reason}', {
                reason: err instanceof ApiError ? err.message : t('Cover update failed.'),
              }) });
            },
          });
        } else if (queue) {
          advance('saved');
        } else {
          setBanner({ ok: true, text: t('Saved.') });
          navigate(`/book/${id}`);
        }
      },
      onError: (err) =>
        setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Save failed.') }),
    });
  };

  const onDeleteBook = () => {
    if (deleteBook.isPending) return;
    if (!window.confirm(
      t('Delete "{title}"? This permanently removes the book and all its files from your library. This cannot be undone.', { title: form.title })
    )) return;
    setDeleteError(null);
    deleteBook.mutate(undefined, {
      onSuccess: () => (queue ? advance('skipped') : navigate('/')),
      onError: (err) =>
        setDeleteError(err instanceof ApiError ? err.message : t('Could not delete this book.')),
    });
  };

  return (
    <PageLayout {...layout}
      hint={book?.original_filename && <>{t('Imported as')}: {book.original_filename}</>}
      actions={canDeleteBooks(me) && (
        <Button type="button" variant="danger" data-testid="edit-book-delete"
          aria-label={t('Delete book')} disabled={deleteBook.isPending} onClick={onDeleteBook}>
          <Trash2 size={16} aria-hidden="true" focusable={false} />
          {deleteBook.isPending ? t('Deleting…') : t('Delete book')}
        </Button>
      )}>
      {reviewBar}
      {deleteError && <p className={styles.deleteErr} role="alert">{deleteError}</p>}

      <CoverManager id={id} pending={pendingCover} reviewing={!!queue} />

      <MetadataFetch defaultQuery={form.title} onApply={applySelected}
        known={knownBook(form.authors, form.identifiers)}
        review={queue ? { id, next: neighbours(queue, Number(id)).next } : undefined} />

      <form id={EDIT_FORM} className={styles.form} onSubmit={onSubmit}>
        <Field label={t('Title')} error={fieldErrors.title}>
          <input className={styles.input} value={form.title} onChange={(e) => set('title', e.target.value)} />
        </Field>
        <Field label={t('Authors (separate with &)')} error={fieldErrors.authors}>
          <MetadataTypeahead field="authors" multi sep=" & " inputClassName={styles.input}
            value={form.authors} onChange={(v) => set('authors', v)}
            aria-label={t('Authors (separate with &)')} />
        </Field>

        <div className={styles.row}>
          <Field label={t('Series')} error={fieldErrors.series}>
            <MetadataTypeahead field="series" multi={false} inputClassName={styles.input}
              value={form.series} onChange={(v) => set('series', v)} aria-label={t('Series')} />
          </Field>
          <Field label={t('Series index')} error={fieldErrors.series_index} grow={false}>
            <input className={styles.inputNarrow} type="number" name="series_index" step="any" value={form.series_index}
              onChange={(e) => { indexChosen.current = true; setNextIndex(null); set('series_index', e.target.value); }} />
          </Field>
        </div>
        {nextIndex !== null && (
          <p className={styles.seriesNote} role="status">{t('Number {n} is the next one in this series. You can change it.', { n: nextIndex })}</p>
        )}

        <Field label={t('Tags (comma separated)')} error={fieldErrors.tags}>
          <MetadataTypeahead field="tags" multi inputClassName={styles.input}
            value={form.tags} onChange={(v) => set('tags', v)} aria-label={t('Tags (comma separated)')} />
        </Field>
        <Field label={t('Publishers (comma separated)')} error={fieldErrors.publishers}>
          <MetadataTypeahead field="publishers" multi inputClassName={styles.input}
            value={form.publishers} onChange={(v) => set('publishers', v)}
            aria-label={t('Publishers (comma separated)')} />
        </Field>

        <Field label={t('Published')} error={fieldErrors.pubdate}>
          <input className={styles.input} type="date" value={form.pubdate}
            onChange={(e) => set('pubdate', e.target.value)} />
        </Field>

        <div className={styles.row}>
          <Field label={t('Languages (comma separated)')} error={fieldErrors.languages}>
            <MetadataTypeahead field="languages" multi inputClassName={styles.input}
              value={form.languages} onChange={(v) => set('languages', v)}
              aria-label={t('Languages (comma separated)')} />
          </Field>
          <Field label={t('Rating')} error={fieldErrors.rating} grow={false} composite>
            <RatingSelector value={form.rating} onChange={(value) => set('rating', value)} />
          </Field>
        </div>

        {/* #919 — the classic edit page has a formatting editor here (TinyMCE on
            #comments); the New UI shipped a bare textarea, so descriptions read
            as raw HTML with no preview. */}
        {/* composite: the editor owns its own buttons, and a wrapping <label>
            forwards clicks to its first labellable descendant — the same
            destructive activation that made the rating widget look dead in
            #1061. It also polluted the toolbar buttons' accessible names with
            the whole field's text. */}
        <Field label={t('Description')} error={fieldErrors.comments} composite>
          <RichTextEditor value={form.comments} onChange={(html) => set('comments', html)}
            ariaLabel={t('Description')} />
          <span className={styles.hint}>{t('Formatting is kept where the book page supports it.')}</span>
        </Field>

        {/* Identifiers table (ISBN/ASIN/…) — fork #580. */}
        <div className={styles.identSection}>
          <span className={styles.label}>{t('Identifiers')}</span>
          {fieldErrors.identifiers && <span className={styles.fieldError} role="alert">{fieldErrors.identifiers}</span>}
          {form.identifiers.length > 0 && (
            <div className={styles.identTable} role="group" aria-label={t('Identifiers')}>
              {form.identifiers.map((idn, i) => (
                <div key={i} className={styles.identRow}>
                  <input className={styles.identType} value={idn.type} aria-label={t('Identifier type')}
                    placeholder={t('type (isbn, amazon, doi…)')} onChange={(e) => setIdent(i, { type: e.target.value })} />
                  <input className={styles.identVal} value={idn.val} aria-label={t('Identifier value')}
                    placeholder={t('value')} onChange={(e) => setIdent(i, { val: e.target.value })} />
                  <button type="button" className={styles.identRemove} onClick={() => removeIdent(i)}
                    aria-label={t('Remove identifier')}><X size={15} /></button>
                </div>
              ))}
            </div>
          )}
          <button type="button" className={styles.identAdd} onClick={addIdent}>
            <Plus size={14} /> {t('Add identifier')}
          </button>
          <span className={styles.hint}>{t('Each type (isbn, amazon, google, doi…) may appear once.')}</span>
          <FileIsbnSuggestions key={id} bookId={id} disabled={update.isPending} onUse={isbn => setForm(current => current ? {
            ...current,
            identifiers: [...current.identifiers.filter(identifier =>
              !['isbn', 'isbn10', 'isbn_10', 'isbn13', 'isbn_13'].includes(identifier.type.trim().toLowerCase())), { type: 'isbn', val: isbn }],
          } : current)} />
        </div>

        {/* Custom columns — the library's own fields (#pages, #status, …). The
            new UI displayed these from v4.1.11 but had no way to change one, so
            setting a page count meant going back to the classic view (#997). */}
        {customColumns.length > 0 && (
          <div className={styles.customSection}>
            <h2 className={styles.customHeading}>{t('Custom columns')}</h2>
            <div className={styles.customGrid}>
              {customColumns.map((column) => (
                <CustomColumnField key={column.key} column={column}
                  value={form.custom[column.key] ?? ''}
                  error={fieldErrors[column.key]}
                  onChange={(v) => setCustom(column.key, v)} />
              ))}
            </div>
          </div>
        )}

        {Object.keys(form.hardcover).length > 0 && (
          <div className={styles.customSection} role="group" aria-labelledby="edit-hardcover">
            <h2 id="edit-hardcover" className={styles.customHeading}>{t('Hardcover sync')}</h2>
            {fieldErrors.hardcover_exclusions && (
              <span className={styles.fieldError} role="alert">{fieldErrors.hardcover_exclusions}</span>
            )}
            {form.hardcover.annotations !== undefined && (
              <label className={styles.checkRow}>
                <input type="checkbox" checked={form.hardcover.annotations}
                  onChange={(e) => set('hardcover', { ...form.hardcover, annotations: e.target.checked })} />
                {t("Don't send highlights and notes from this book")}
              </label>
            )}
            {form.hardcover.reading_progress !== undefined && (
              <label className={styles.checkRow}>
                <input type="checkbox" checked={form.hardcover.reading_progress}
                  onChange={(e) => set('hardcover', { ...form.hardcover, reading_progress: e.target.checked })} />
                {t("Don't send reading progress for this book")}
              </label>
            )}
            <span className={styles.hint}>{t('This applies to everyone who reads the book on this server.')}</span>
          </div>
        )}

        <div className={styles.actions}>
          <Button type="submit" disabled={update.isPending}>
            <Save size={16} /> {queue ? t('Save and continue') : t('Save changes')}
          </Button>
          {!queue && <Link href={`/book/${id}`} className={styles.cancel}>{t('Cancel')}</Link>}
          <span className={banner ? (banner.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">{banner?.text}</span>
        </div>
      </form>
    </PageLayout>
  );
}

const EDIT_FORM = 'edit-book-form';

/** Where a metadata review stands, and the ways on from here. It stays in reach
 *  while scrolling: the search results and the form are both long. */
function ReviewBar({ queue, id, title, canSave, busy, applied, problem, onSkip, onStop }: {
  queue: ReviewQueue; id: number; title?: string; canSave: boolean; busy: boolean; applied: boolean;
  problem: string | null; onSkip: () => void; onStop: () => void;
}) {
  const t = useT();
  const { position, previous } = neighbours(queue, id);
  const heading = useRef<HTMLParagraphElement>(null);
  // The next book replaces the page under the button that was just pressed.
  useEffect(() => {
    window.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div className={styles.reviewBar} role="region" aria-label={t('Fetch metadata')}>
      <p ref={heading} tabIndex={-1} className={styles.reviewPlace}>
        <span>{t('Book {position} of {total}', { position, total: queue.ids.length })}</span>
        {title && <strong>{title}</strong>}
      </p>
      <div className={styles.reviewActions}>
        {previous !== undefined && <Link href={reviewHref(previous)} className={styles.cancel}>{t('Back')}</Link>}
        <button type="button" className={styles.cancel} onClick={onStop} disabled={busy}>{t('Stop')}</button>
        <Button type="button" variant="ghost" onClick={onSkip} disabled={busy}>{t('Skip')}</Button>
        <Button type="submit" form={EDIT_FORM} disabled={busy || !canSave}>
          {busy ? <Spinner size={15} /> : <Save size={15} aria-hidden="true" focusable={false} />} {t('Save and continue')}
        </Button>
      </div>
      {/* The fields a result fills in are further down the page, out of sight. */}
      <p className={`${problem ? styles.msgErr : styles.msgOk} ${styles.reviewNote}`} role="status">
        {problem || (applied && t('The fields below are filled in. Save to keep them.'))}
      </p>
    </div>
  );
}

/** Fetch metadata from online providers (Google Books, OpenLibrary, Amazon,
 *  ComicVine, …). Each result expands a per-field checklist so you apply only the
 *  values you want (fork #580) instead of overwriting the whole form. Reuses the
 *  legacy /metadata/search endpoint (per-user provider toggles live there). */
function MetadataFetch({ defaultQuery, known, review, onApply }:
  { defaultQuery: string; known: KnownBook; review?: { id: string; next?: number };
    onApply: (r: MetaResult, sel: Set<ApplyKey>, replaceTags: boolean) => void }) {
  const t = useT();
  const search = useMetadataSearch();
  const searchBook = useBookSearch();
  const [open, setOpen] = useState(!!review);
  const [opening, setOpening] = useState(!!review);
  const searching = search.isPending || opening;
  const providers = useMetadataProviders(open);
  const setProviderActive = useSetMetadataProviderActive();
  const [query, setQuery] = useState(defaultQuery);
  const [results, setResults] = useState<MetaResult[]>([]);
  // What each source did in the last search; null until one has finished.
  const [sources, setSources] = useState<Omit<MetaSearchResponse, 'results'> | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const visibleProviders = (providers.data || []).filter((provider) => provider.globally_enabled);
  // Editions drill-down (Hardcover): when set we're showing the editions of one
  // book, and `prev` holds the title-level view to return to via "Back".
  const [editions, setEditions] = useState<{ prevQuery: string; prevResults: MetaResult[] } | null>(null);
  // Monotonic search id. Every search (and closing the panel) bumps it; a response
  // only applies if it's still the latest — so a slow editions request that the
  // user has since abandoned (Close) or superseded (a second Editions click)
  // can't force the panel into a stale editions view or show the wrong book.
  const seq = useRef(0);

  // The book's author and ISBN belong to its own title. Once the user types
  // something else, they are looking for what they typed.
  const isOwnTitle = (q: string) => q.trim() === defaultQuery.trim();

  // Single search path for the normal form, the editions drill-down, and Back.
  // `ed` is the title-level snapshot captured before drilling in; when present
  // the search is restricted server-side to Hardcover, because `hardcover-id:<id>`
  // is that provider's own syntax and reads as a literal search string to every
  // other one (#303). The row filter below stays as a belt-and-braces guard.
  const doSearch = (q: string, ed?: { prevQuery: string; prevResults: MetaResult[] }) => {
    const term = q.trim();
    if (!term) return;
    const mine = ++seq.current;
    setErr(null);
    setSources(null);
    setOpening(false);
    setQuery(term);
    search.mutate({
      query: term,
      providers: ed ? ['hardcover'] : undefined,
      known: !ed && isOwnTitle(term) ? known : undefined,
    }, {
      onSuccess: (r) => {
        if (mine !== seq.current) return; // superseded/abandoned — ignore
        if (ed) {
          setResults(r.results.filter((x) => x.identifiers && 'hardcover-edition' in x.identifiers));
          setEditions(ed);
        } else {
          setResults(r.results);
          setSources(r);
          setEditions(null);
        }
      },
      onError: (e2) => { if (mine === seq.current) setErr(e2 instanceof ApiError ? e2.message : t('Search failed.')); },
    });
  };

  // A review opens with the book's search already run, and has the next book's
  // run behind it. One book ahead and only once this one is answered: the
  // sources throttle whoever asks them for too much at once.
  const reviewed = review?.id;
  const next = review?.next;
  useEffect(() => {
    if (!reviewed) return;
    const mine = ++seq.current;
    searchBook(reviewed).then(
      (r) => { if (mine === seq.current) { setResults(r.results); setSources(r); } },
      (e) => { if (mine === seq.current) setErr(e instanceof ApiError ? e.message : t('Search failed.')); },
    ).finally(() => {
      setOpening(false);
      if (next !== undefined) searchBook(next).catch(() => { /* that book's page reports it */ });
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps -- once per book; `t` changes identity
  }, [reviewed, next, searchBook]);

  const run = (e: React.FormEvent) => { e.preventDefault(); doSearch(query); };
  const openEditions = (hardcoverId: string) =>
    doSearch(`hardcover-id:${hardcoverId}`, { prevQuery: query, prevResults: results });
  const backToResults = () => {
    if (!editions) return;
    setQuery(editions.prevQuery);
    setResults(editions.prevResults);
    setEditions(null);
    setErr(null);
  };
  // Open/close the panel from a clean state: never reopen stranded in an editions
  // drill-down, and invalidate any in-flight request on close.
  const openPanel = () => { seq.current++; setOpen(true); setQuery(defaultQuery); setEditions(null); setErr(null); };
  const closePanel = () => { seq.current++; setOpen(false); setEditions(null); };
  const toggleProvider = (id: string, active: boolean) => {
    setErr(null);
    setProviderActive.mutate({ id, value: !active }, {
      onError: (error) => setErr(error instanceof ApiError ? error.message : t('Could not update provider.')),
    });
  };

  return (
    <section className={styles.metaFetch}>
      {!open ? (
        <Button type="button" variant="ghost" onClick={openPanel}>
          <Sparkles size={15} /> {t('Fetch metadata from web')}
        </Button>
      ) : (
        <div className={styles.metaPanel}>
          <div className={styles.providerSection}>
            <span className={styles.providerLabel}>{t('Metadata providers')}</span>
            {providers.isLoading ? (
              <span className={styles.providerLoading} role="status"><Spinner size={14} /> {t('Loading providers…')}</span>
            ) : providers.isError ? (
              <span className={styles.msgErr} role="alert">{t('Could not load providers.')}</span>
            ) : (
              <div className={styles.providerPills} role="group" aria-label={t('Metadata providers')}>
                {visibleProviders.map((provider) => (
                  <button key={provider.id} type="button" role="switch"
                    aria-checked={provider.active}
                    aria-label={t('{provider}: {state}', {
                      provider: provider.name,
                      state: provider.active ? t('On') : t('Off'),
                    })}
                    className={styles.providerPill}
                    disabled={setProviderActive.isPending}
                    onClick={() => toggleProvider(provider.id, provider.active)}>
                    <span className={styles.providerIndicator} aria-hidden="true" />
                    {provider.name}
                  </button>
                ))}
              </div>
            )}
          </div>
          {!editions && <ApiKeysPanel hint={t('Some sources need a key')} />}
          {editions ? (
            <div className={styles.editionsHead}>
              <button type="button" className={styles.cancel} onClick={backToResults}>
                <ChevronLeft size={14} aria-hidden="true" focusable={false} /> {t('Back to results')}
              </button>
              <span className={styles.editionsTitle}>{t('Editions')}</span>
              {search.isPending && <Spinner size={14} />}
              <button type="button" className={styles.cancel} style={{ marginLeft: 'auto' }} onClick={closePanel}>{t('Close')}</button>
            </div>
          ) : (
            <form className={styles.metaSearchRow} onSubmit={run}>
              <input className={styles.input} value={query} onChange={(e) => setQuery(e.target.value)}
                aria-label={t('Search for metadata')}
                placeholder={t('Title, author, or ISBN')} autoFocus={!review} />
              <Button type="submit" disabled={searching || setProviderActive.isPending || !query.trim()}>
                {searching ? <Spinner size={15} /> : <Search size={15} />} {t('Search')}
              </Button>
              <button type="button" className={styles.cancel} onClick={closePanel}>{t('Close')}</button>
            </form>
          )}
          {!editions && isOwnTitle(query) && (known.authors || known.isbn) && (
            <p className={styles.hint}>
              {t('The author and ISBN of this book are used too. Change the text to search only for what you type.')}
            </p>
          )}
          {/* Announced to screen readers (SC 4.1.3). */}
          <span className={err ? styles.msgErr : undefined} role="alert">{err}</span>
          {editions && !search.isPending && results.length === 0 && (
            <span className={styles.metaEmpty}>{t('No editions found for this book.')}</span>
          )}
          {!editions && !searching && sources && (
            <div className={styles.sources}>
              <p className={styles.hint} role="status">
                {results.length === 0 && <>{t('No matches found.')} </>}
                <SourceSummary providers={sources.providers} />
              </p>
              <SourceReport providers={sources.providers} />
              <SearchLog log={sources.log} />
            </div>
          )}
          {results.length > 0 && (
            <ul className={styles.metaResults}>
              {results.map((r, i) => (
                <ResultRow key={i} r={r} onApply={onApply} onEditions={editions ? undefined : openEditions} />
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}

/** One search result: shows the book, and (on "Choose fields") a checklist of the
 *  values it offers so the user applies exactly what they want. Hardcover title
 *  results also expose an "Editions" drill-down (via `onEditions`) so the user can
 *  pick a specific edition — each carries its own `hardcover-edition`/ISBN
 *  identifiers, which Hardcover progress-sync needs. */
function ResultRow({ r, onApply, onEditions }:
  { r: MetaResult; onApply: (r: MetaResult, sel: Set<ApplyKey>, replaceTags: boolean) => void; onEditions?: (hardcoverId: string) => void }) {
  const t = useT();
  const fields = APPLY_FIELDS.filter((f) => f.has(r));
  const [showDetails, setShowDetails] = useState(false);
  // Offer "Editions" only on a title-level Hardcover result (has hardcover-id but
  // is not itself an edition row). onEditions is absent while already viewing editions.
  const hcId = r.identifiers?.['hardcover-id'];
  const canEditions = !!onEditions && hcId != null && hcId !== ''
    && !(r.identifiers && 'hardcover-edition' in r.identifiers);
  const editionMeta = [r.format, r.publisher, r.publishedDate].filter(Boolean).join(' · ');
  const coverSize = useCoverSize(r.cover);
  const [expanded, setExpanded] = useState(false);
  const [sel, setSel] = useState<Set<ApplyKey>>(() => new Set(fields.map((f) => f.key)));
  const [replaceTags, setReplaceTags] = useState(false);
  const tags = groupTags(r.tags || [], r.library_tags);
  const [tagsLeftOut, setTagsLeftOut] = useState<Set<string>>(() => new Set());
  const tagModeName = useId();

  // Results are keyed by index, so a new search reuses this instance rather than
  // remounting — reset the checklist (and collapse) whenever the result changes,
  // or a prior result's selection would leak onto a different book.
  useEffect(() => {
    setSel(new Set(APPLY_FIELDS.filter((f) => f.has(r)).map((f) => f.key)));
    setReplaceTags(false);
    setTagsLeftOut(new Set());
    setExpanded(false);
    setShowDetails(false);
  }, [r]);

  // Every result opens with the fields chosen last time.
  const open = () => {
    if (!expanded) {
      const out = fieldsLeftOut();
      setSel(new Set(fields.map((f) => f.key).filter((k) => !out.has(k))));
    }
    setExpanded(!expanded);
  };
  const choose = (keys: ApplyKey[], on: boolean) => {
    const n = new Set(sel);
    for (const k of keys) if (on) n.add(k); else n.delete(k);
    setSel(n);
    rememberFields(keys, on);
  };
  const all = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (all.current) all.current.indeterminate = sel.size > 0 && sel.size < fields.length;
  }, [expanded, sel.size, fields.length]);

  return (
    <li className={styles.metaResult}>
      <div className={styles.metaResultHead}>
        {r.cover && <img src={r.cover} alt="" className={styles.metaCover} loading="lazy" onLoad={coverSize.onLoad} />}
        <div className={styles.metaInfo}>
          <span className={styles.metaTitle}>{r.title}</span>
          <span className={styles.metaAuthors}>{formatAuthors(r.authors)}</span>
          {editionMeta && <span className={styles.metaEdition}>{editionMeta}</span>}
          {r.source?.id && <span className={styles.metaSource}>{r.source.id}</span>}
          {coverSize.size && (
            <span className={styles.metaCoverSize}>
              {t('Cover: {size}', { size: coverSizeLabel(coverSize.size) })}
              {isLowRes(coverSize.size) && <> · <span className={styles.metaLowRes}>{t('Low-res')}</span></>}
            </span>
          )}
        </div>
        <div className={styles.metaResultActions}>
          {canEditions && (
            <Button type="button" variant="ghost" onClick={() => onEditions!(String(hcId))}>
              <Search size={14} /> {t('Editions')}
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => setShowDetails(true)}
            aria-label={t('View all details')} title={t('View all details')}>
            <MoreHorizontal size={16} />
          </Button>
          <Button type="button" variant="ghost" onClick={open}>
            {expanded ? t('Hide fields') : t('Choose fields')}
          </Button>
        </div>
      </div>
      {showDetails && <ResultDetails r={r} onClose={() => setShowDetails(false)} />}
      {expanded && (
        <div className={styles.applyPanel}>
          <label className={`${styles.applyRow} ${styles.applyAll}`}>
            <input ref={all} type="checkbox" checked={sel.size === fields.length}
              onChange={(e) => choose(fields.map((f) => f.key), e.target.checked)} />
            <span className={styles.applyLabel}>{t('Select all')}</span>
          </label>
          {fields.map((f) => (
            <Fragment key={f.key}>
              <label className={styles.applyRow}>
                <input type="checkbox" checked={sel.has(f.key)} onChange={(e) => choose([f.key], e.target.checked)} />
                <span className={styles.applyLabel}>{t(f.label)}</span>
                {!(f.key === 'tags' && sel.has('tags')) && (
                  <span className={styles.applyPreview}>{f.key === 'cover' ? t('(replace cover)') : f.preview(r)}</span>
                )}
              </label>
              {f.key === 'tags' && sel.has('tags') && (<>
                <TagGroup label={t('Tags in your library')} tags={tags.inLibrary} leftOut={tagsLeftOut} onChange={setTagsLeftOut} />
                <TagGroup label={t('New tags')} tags={tags.fresh} leftOut={tagsLeftOut} onChange={setTagsLeftOut} />
                <div className={styles.tagMode} role="radiogroup" aria-label={t('Tags')}>
                  <label>
                    <input type="radio" name={tagModeName} checked={!replaceTags} onChange={() => setReplaceTags(false)} />
                    {t('Add to existing')}
                  </label>
                  <label>
                    <input type="radio" name={tagModeName} checked={replaceTags} onChange={() => setReplaceTags(true)} />
                    {t('Replace existing')}
                  </label>
                </div>
              </>)}
            </Fragment>
          ))}
          <div className={styles.applyActions}>
            <Button type="button" disabled={sel.size === 0}
              onClick={() => {
                const chosen = [...tags.inLibrary, ...tags.fresh].filter((tag) => !tagsLeftOut.has(tag));
                onApply({ ...r, tags: chosen }, sel, replaceTags);
                setExpanded(false);
              }}>
              {t('Apply selected')}
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}

/** One group of a result's tags. Its own box takes or leaves them all at once. */
function TagGroup({ label, tags, leftOut, onChange }:
  { label: string; tags: string[]; leftOut: Set<string>; onChange: (leftOut: Set<string>) => void }) {
  const chosen = tags.filter((tag) => !leftOut.has(tag)).length;
  const all = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (all.current) all.current.indeterminate = chosen > 0 && chosen < tags.length;
  }, [chosen, tags.length]);
  if (!tags.length) return null;

  const take = (names: string[], on: boolean) => {
    const next = new Set(leftOut);
    for (const name of names) if (on) next.delete(name); else next.add(name);
    onChange(next);
  };
  return (
    <div className={styles.tagGroup} role="group" aria-label={label}>
      <label className={styles.tagGroupHead}>
        <input ref={all} type="checkbox" checked={chosen === tags.length} onChange={(e) => take(tags, e.target.checked)} />
        {label}
      </label>
      <div className={styles.tagChoices}>
        {tags.map((tag) => (
          <label key={tag} className={styles.tagChoice}>
            <input type="checkbox" checked={!leftOut.has(tag)} onChange={(e) => take([tag], e.target.checked)} />
            <span>{tag}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

/** Full-record overlay for one search result. The compact result row + per-field
 *  checklist truncate long values (identifiers, tags, description) to one line; a
 *  Hardcover edition can carry a long ISBN/edition id that must be readable in full
 *  to pick the right one. This shows every field at full length — identifiers one
 *  per line. Centered dialog on desktop, bottom sheet on mobile. */
function ResultDetails({ r, onClose }: { r: MetaResult; onClose: () => void }) {
  const t = useT();
  const modalRef = useRef<HTMLDivElement>(null);
  // Keep the latest onClose in a ref so the focus/scroll effect can run once on
  // open ([] deps) — `onClose` is a fresh closure each parent render, and using
  // it as a dep would re-run the effect on any background re-render (e.g. a search
  // resolving), re-grabbing focus mid-read and flickering the trap.
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const titleId = `md-details-title-${useId()}`;

  // Accessibility: focus the dialog on open, trap Tab within it, restore focus to
  // the trigger on close, Escape closes, and lock background scroll while open
  // (mirrors CoverPicker's confirm modal, plus scroll-lock for the mobile sheet).
  useEffect(() => {
    const prevFocus = document.activeElement as HTMLElement | null;
    const node = modalRef.current;
    const focusables = () => node
      ? Array.from(node.querySelectorAll<HTMLElement>(
          'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'))
        .filter((el) => !el.hasAttribute('disabled'))
      : [];
    (focusables()[0] ?? node)?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { onCloseRef.current(); return; }
      if (e.key !== 'Tab') return;
      const els = focusables();
      if (!els.length) return;
      const first = els[0], last = els[els.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      prevFocus?.focus?.();
    };
  }, []);

  const idents = Object.entries(r.identifiers || {}).filter(([, v]) => v !== '' && v != null);
  const rows = [
    { label: t('Authors'), value: formatAuthors(r.authors) },
    { label: t('Series'), value: r.series ? `${r.series}${r.series_index ? ` #${r.series_index}` : ''}` : '' },
    { label: t('Format'), value: r.format || '' },
    { label: t('Publisher'), value: r.publisher || '' },
    { label: t('Published'), value: r.publishedDate || '' },
    { label: t('Rating'), value: r.rating ? `${Math.round(r.rating)} ★` : '' },
    { label: t('Tags'), value: (r.tags || []).join(', ') },
    { label: t('Source'), value: r.source?.id || '' },
  ].filter((row) => row.value);

  return createPortal(
    <div className={styles.detailsOverlay} onClick={onClose} role="presentation">
      <div className={styles.detailsModal} onClick={(e) => e.stopPropagation()} ref={modalRef}
        role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className={styles.detailsHead}>
          <span className={styles.detailsTitle} id={titleId}>{r.title}</span>
          <button type="button" className={styles.detailsClose} onClick={onClose} aria-label={t('Close')}>
            <X size={18} />
          </button>
        </div>
        <div className={styles.detailsBody}>
          {r.cover && <img src={r.cover} alt="" className={styles.detailsCover} loading="lazy" />}
          <dl className={styles.detailsFields}>
            {rows.map((row) => (
              <div key={row.label} className={styles.detailsRow}>
                <dt className={styles.detailsLabel}>{row.label}</dt>
                <dd className={styles.detailsValue}>{row.value}</dd>
              </div>
            ))}
            {r.description && (
              <div className={styles.detailsRow}>
                <dt className={styles.detailsLabel}>{t('Description')}</dt>
                <dd className={styles.detailsValue}>{stripTags(r.description)}</dd>
              </div>
            )}
            {idents.length > 0 && (
              <div className={styles.detailsRow}>
                <dt className={styles.detailsLabel}>{t('Identifiers')}</dt>
                <dd className={styles.detailsValue}>
                  <ul className={styles.detailsIdents}>
                    {idents.map(([k, v]) => (
                      <li key={k}><code>{k}</code>: {String(v)}</li>
                    ))}
                  </ul>
                </dd>
              </div>
            )}
          </dl>
        </div>
      </div>
    </div>,
    document.body,
  );
}

/** The book's cover. All cover changes happen in the cover editor (provider
 *  search, URL/upload, embedded art, e-reader preview, personal cover) — this
 *  section is just the current cover plus the way in. */
function CoverManager({ id, pending, reviewing }: { id: string; pending: string | null; reviewing: boolean }) {
  const t = useT();
  const { data: book } = useBook(id);

  return (
    <section className={styles.coverSection}>
      <div className={styles.coverPreview}>
        {/* Cover URLs carry ?c=<version> and a replacement bumps it, so a plain
            refetch always hands back the fresh image (#989). */}
        {pending
          ? <img src={pending} alt={t('New cover')} className={styles.coverImg} />
          : book?.cover_url
          ? <img src={resourceUrl(book.cover_url)} alt={t('Current cover')} className={styles.coverImg} />
          : <div className={styles.coverPlaceholder}><ImageIcon size={28} /></div>}
      </div>
      <div className={styles.coverControls}>
        <Link className={styles.coverEditorLink} href={`/book/${id}/cover?origin=${reviewing ? 'review' : 'edit'}`}
          data-testid="open-cover-editor">
          <ImageIcon size={15} aria-hidden="true" focusable={false} /> {t('Open cover editor')}
        </Link>
        {pending && <span className={styles.hint}>{t('This cover is set when you save.')}</span>}
      </div>
    </section>
  );
}

/** One custom column, rendered as the control its calibre datatype calls for —
 *  the same set the classic editor offers. Every value is carried as the string
 *  the server parses back (see EditableCustomColumn.value), so this only picks
 *  the widget; it never reformats what it is handed. Composite and series
 *  columns never arrive here — calibre can't edit those and the server drops
 *  them (db.cc_exceptions). */
function CustomColumnField({ column, value, error, onChange }:
  { column: EditableCustomColumn; value: string; error?: string; onChange: (v: string) => void }) {
  const t = useT();
  const [pickerOpen, setPickerOpen] = useState(false);
  const label = column.name || column.label;

  if (column.datatype === 'bool' && !column.is_multiple) {
    return (
      <Field label={label} error={error} grow={false}>
        <select className={styles.select} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t('Not set')}</option>
          <option value="True">{t('Yes')}</option>
          <option value="False">{t('No')}</option>
        </select>
      </Field>
    );
  }

  // is_multiple is checked before datatype for the single-value widgets below:
  // calibre accepts --is-multiple on an enumeration, and rendering that as a
  // one-of select would delete every other stored value the moment you picked
  // one. Multi-value columns fall through to the comma-separated text input.
  if (column.datatype === 'enumeration' && !column.is_multiple) {
    return (
      <Field label={label} error={error}>
        <select className={styles.select} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">{t('Not set')}</option>
          {/* A value already stored but no longer in the column's allowed list
              would otherwise vanish from the select and get silently cleared on
              the next save, so keep it as an option. */}
          {[...new Set([...(column.enum_values || []), ...(value ? [value] : [])])].map((opt) => (
            <option key={opt} value={opt}>{opt}</option>
          ))}
        </select>
      </Field>
    );
  }

  if (column.datatype === 'rating' && !column.is_multiple) {
    return (
      <Field label={label} error={error} grow={false} composite>
        <RatingSelector value={value} onChange={onChange} />
      </Field>
    );
  }

  if (column.datatype === 'comments' && !column.is_multiple) {
    return (
      <Field label={label} error={error}>
        <textarea className={styles.textarea} rows={4} value={value}
          onChange={(e) => onChange(e.target.value)} />
      </Field>
    );
  }

  if (column.datatype === 'datetime' && !column.is_multiple) {
    return (
      <Field label={label} error={error} grow={false}>
        <input className={styles.inputNarrow} type="date" value={value}
          onChange={(e) => onChange(e.target.value)} />
      </Field>
    );
  }

  if ((column.datatype === 'int' || column.datatype === 'float') && !column.is_multiple) {
    return (
      <Field label={label} error={error} grow={false}>
        <input className={styles.inputNarrow} type="number"
          step={column.datatype === 'int' ? '1' : '0.01'} value={value}
          onChange={(e) => onChange(e.target.value)} />
      </Field>
    );
  }

  // Everything else: text and any datatype calibre grows, plus the multi-value
  // forms of the typed controls above.
  //
  // Wrap long paths and start each comma-separated value on its own line.
  // The picker uses the same hierarchy mode as the browse page.
  const multiline = isMultilineCustomColumn(column);
  return (
    <>
      <Field
        label={column.is_multiple
          ? t('{field} (comma separated)', { field: label })
          : label}
        error={error}
        composite>
        <div className={`${styles.inputWithButton} ${multiline ? styles.multilineInput : ''}`}>
          {multiline ? (
            <textarea
              className={`${styles.textarea} ${styles.customTextarea}`}
              rows={3}
              aria-label={label}
              value={value}
              onChange={(e) => onChange(e.target.value)}
            />
          ) : (
            <input className={styles.input} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} />
          )}
          <button type="button" className={styles.pickerBtn}
            onClick={() => setPickerOpen(true)}
            aria-label={t('Choose from stored values')}
            title={column.hierarchical ? t('Choose from the existing hierarchy') : t('Choose from the existing values')}>
            <Search size={16} aria-hidden="true" focusable={false} />
          </button>
        </div>
      </Field>
      {pickerOpen && (
        <CcValuePicker
          columnId={column.id}
          columnLabel={label}
          hierarchical={!!column.hierarchical}
          multiple={column.is_multiple}
          value={value}
          onApply={onChange}
          onClose={() => setPickerOpen(false)}
        />
      )}
    </>
  );
}

function Field({ label, error, grow = true, composite = false, children }:
  { label: string; error?: string; grow?: boolean; composite?: boolean; children: React.ReactNode }) {
  const errId = useId();
  const labelId = useId();
  // SC 3.3.1: associate the error with the field (aria-invalid + aria-describedby)
  // and announce it (role=alert), rather than leaving a disconnected red string.
  const child = error && isValidElement(children)
    ? cloneElement(children as ReactElement<Record<string, unknown>>, {
        'aria-invalid': true,
        'aria-describedby': errId,
      })
    : children;
  const body = (
    <>
      <span className={styles.label} id={composite ? labelId : undefined}>{label}</span>
      {child}
      {error && <span className={styles.fieldError} id={errId} role="alert">{error}</span>}
    </>
  );
  const className = grow ? styles.field : styles.fieldNarrow;
  // A <label> forwards every click inside it to its first labellable descendant.
  // For a composite widget that owns its own controls that forwarding is
  // destructive: clicking a star in the rating selector also synthesised a click
  // on its "Clear rating" button, so the rating snapped straight back to 0 and
  // the widget looked dead (#1061). Composite fields render as a labelled group
  // instead — same visual, no implicit activation.
  if (composite) {
    return (
      <div className={className} role="group" aria-labelledby={labelId}>{body}</div>
    );
  }
  return <label className={className}>{body}</label>;
}
