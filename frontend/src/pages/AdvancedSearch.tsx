import { CardDisplayToggles, ViewSettingsMenu } from '../components/ViewSettingsMenu';
import { useState, useEffect, useRef, useId } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useLocation, useSearch } from 'wouter';
import { Search as SearchIcon, RotateCcw } from 'lucide-react';
import { useIntersectionObserver } from '../lib/useIntersectionObserver';
import { useSearchOptions, useAdvancedSearch, useAddToMyLibrary, useMe } from '../lib/queries';
import { useAnnouncer } from '../lib/a11y/announcer';
import { MultiSelect } from '../components/MultiSelect';
import { BookCard } from '../components/BookCard';
import { SelectControls, SelectionBar, useBookSelection } from '../components/BookSelection';
import { useShelfDragSelection } from '../components/ShelfDrag';
import { Button } from '../components/Button';
import { Spinner, SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { apiPost, type Book, type AdvancedSearchParams, type Me, type SearchCustomColumn } from '../lib/api';
import { advancedSearchFromQuery, advancedSearchScope, advancedSearchToQuery, MAX_SHELF_COUNT } from '../lib/advancedSearchUrl';
import { SPA_ROUTES } from '../lib/routes';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './AdvancedSearch.module.css';
import { useCardDisplay } from '../lib/useCardDisplay';
import { selectedCustomColumns } from '../lib/customColumnDisplay';

type ReadStatus = 'all' | 'read' | 'unread' | 'in_progress' | 'did_not_finish' | 'on_hold';
type ShelfCountOperator = NonNullable<AdvancedSearchParams['shelf_count']>['operator'];

interface FormState {
  title: string;
  authors: string;
  publisher: string;
  comments: string;
  read_status: ReadStatus;
  publishstart: string;
  publishend: string;
  rating_low: string;
  rating_high: string;
  include_tag: (string | number)[];
  exclude_tag: (string | number)[];
  include_serie: (string | number)[];
  exclude_serie: (string | number)[];
  include_language: (string | number)[];
  exclude_language: (string | number)[];
  include_extension: string[];
  exclude_extension: string[];
  shelfCountOperator: ShelfCountOperator;
  shelfCount: string;
  custom: Record<string, string>;
  scope: AdvancedSearchParams['scope'];
}

const EMPTY: FormState = {
  title: '', authors: '', publisher: '', comments: '',
  read_status: 'all', publishstart: '', publishend: '', rating_low: '', rating_high: '',
  include_tag: [], exclude_tag: [], include_serie: [], exclude_serie: [],
  include_language: [], exclude_language: [], include_extension: [], exclude_extension: [],
  shelfCountOperator: 'exactly', shelfCount: '',
  custom: {}, scope: undefined,
};

const RATINGS = ['', '1', '2', '3', '4', '5'];

/** Loaded pages in page order, each book once. A page is stored by its number
 *  and REPLACED when it is fetched again, so a refetch that no longer returns a
 *  book (it was edited out of the criteria) drops it instead of appending the
 *  fresh page onto the stale one. */
function mergePages(pages: Map<number, Book[]>): Book[] {
  const seen = new Set<number>();
  const merged: Book[] = [];
  for (const n of [...pages.keys()].sort((a, b) => a - b)) {
    for (const book of pages.get(n) ?? []) {
      if (seen.has(book.id)) continue;
      seen.add(book.id);
      merged.push(book);
    }
  }
  return merged;
}

/** The raw query string. wouter's useSearch() is unescaped, which turns an
 *  encoded `&`, `=` or `+` inside a value into a separator; parse this instead. */
function currentQuery(): string {
  return window.location.search.replace(/^\?/, '');
}

function formFrom(params: AdvancedSearchParams | null): FormState {
  if (!params) return { ...EMPTY, scope: advancedSearchScope(currentQuery()) };
  const { shelf_count, ...criteria } = params;
  return {
    ...EMPTY, ...criteria, custom: { ...params.custom },
    shelfCountOperator: shelf_count?.operator ?? 'exactly',
    shelfCount: shelf_count ? String(shelf_count.count) : '',
  };
}

/** The submitted criteria: custom-column fields left blank are dropped, and
 *  the key is omitted entirely when none is set, so a search that never
 *  touched a custom column posts (and saves as a default view) as before. */
function toParams(form: FormState): AdvancedSearchParams {
  const { custom, shelfCount, shelfCountOperator, scope, ...rest } = form;
  const set = Object.fromEntries(Object.entries(custom).filter(([, v]) => v.trim() !== ''));
  return {
    ...rest,
    ...(Object.keys(set).length ? { custom: set } : {}),
    ...(scope ? { scope } : {}),
    ...(shelfCount !== '' ? { shelf_count: { operator: shelfCountOperator, count: Number(shelfCount) } } : {}),
  };
}

export function AdvancedSearch() {
  const cardDisplay = useCardDisplay();
  const t = useT();
  const qc = useQueryClient();
  const me = useMe().data;
  const canEdit = !!me?.role?.edit;  // quick-edit pencil on results (#572)
  const { data: options } = useSearchOptions();
  const [, navigate] = useLocation();
  const urlSearch = useSearch();  // change signal only; see currentQuery()
  // The submitted query lives in the URL (#2211), so opening a result and
  // coming back, or reloading to pick up edits, re-runs the same search.
  const [fromUrl] = useState(() => advancedSearchFromQuery(currentQuery()));
  const [form, setForm] = useState<FormState>(() => formFrom(fromUrl));
  const [submitted, setSubmitted] = useState<AdvancedSearchParams | null>(fromUrl);
  const [defaultSaving, setDefaultSaving] = useState(false);
  const [defaultStatus, setDefaultStatus] = useState('');
  const [page, setPage] = useState(1);
  const [results, setResults] = useState<Book[]>([]);
  const accKeyRef = useRef<string>('');
  const pagesRef = useRef<Map<number, Book[]>>(new Map());
  const writtenQueryRef = useRef(currentQuery());

  const { data, isFetching, isPlaceholderData, error } = useAdvancedSearch(submitted, page);
  const customColumns = selectedCustomColumns(data?.custom_column_definitions, me);

  // Skip placeholder data: on a new search react-query briefly returns the
  // PREVIOUS result (placeholderData) under the new key — acting on it would
  // seed the grid with stale cards that then survive the real-data append.
  useEffect(() => {
    if (!data || isPlaceholderData) return;
    const key = JSON.stringify(submitted);
    if (key !== accKeyRef.current) {
      pagesRef.current = new Map();
      accKeyRef.current = key;
    }
    pagesRef.current.set(page, data.items);
    setResults(mergePages(pagesRef.current));
  }, [data, isPlaceholderData, submitted, page]);

  const selection = useBookSelection(results, async () =>
    (await apiPost<{ ids: number[] }>('/api/v1/search/advanced', { ...submitted, select_all: true })).ids);
  // Shelves take books from the user's own library only.
  useShelfDragSelection({ ids: submitted?.scope ? [] : [...selection.selected], busy: selection.locked, onFailed: (ids) => {
    selection.setMode(true); selection.setSelected(new Set(ids));
  } });
  const announce = useAnnouncer();
  const add = useAddToMyLibrary();
  const canBrowseArchive = me?.library_mode === 'personal_library' && !!me.role.browse_global;
  const addBook = (book: Book) => add.mutate(book.id, {
    onSuccess: () => {
      // The refetch that follows covers only the last page loaded.
      const owned = (item: Book) => item.id === book.id ? { ...item, in_my_library: true } : item;
      pagesRef.current.forEach((items, n) => pagesRef.current.set(n, items.map(owned)));
      setResults((current) => current.map(owned));
      announce(t('Added to your library'));
    },
    onError: () => announce(t('Could not add the book. Please try again.'), { assertive: true }),
  });

  const clearResults = () => {
    setPage(1);
    setResults([]);
    accKeyRef.current = '';
    pagesRef.current = new Map();
  };

  const writeUrl = (query: string) => {
    writtenQueryRef.current = query;
    navigate(query ? `${SPA_ROUTES.search}?${query}` : SPA_ROUTES.search, { replace: true });
  };

  // The URL changed under us (a nav link to a bare /search, a typed URL):
  // follow it rather than keep showing a query the address bar no longer names.
  useEffect(() => {
    const query = currentQuery();
    if (query === writtenQueryRef.current) return;
    writtenQueryRef.current = query;
    const params = advancedSearchFromQuery(query);
    setForm(formFrom(params));
    selection.setMode(false);
    clearResults();
    setSubmitted(params);
  }, [urlSearch]);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  const setCustom = (key: string, value: string) =>
    setForm((f) => ({ ...f, custom: { ...f.custom, [key]: value } }));

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    // Searching again with the same criteria must ask the server again: the
    // library may have been edited since (another tab, another user), and under
    // an unchanged key react-query would answer from its cached pages (#2211).
    qc.removeQueries({ queryKey: ['adv-search'] });
    selection.clear();
    clearResults();
    const next = toParams(form);
    setSubmitted(next);
    writeUrl(advancedSearchToQuery(next));
  };

  const onReset = () => {
    setForm(EMPTY);
    selection.setMode(false);
    clearResults();
    setSubmitted(null);
    writeUrl('');
  };

  const persistDefault = async (value: AdvancedSearchParams | null) => {
    setDefaultSaving(true);
    setDefaultStatus('');
    try {
      await apiPost('/ajax/view', { catalog: { default_filter: value } });
      qc.setQueryData<Me | null>(['me'], (previous) => previous
        ? { ...previous, catalog: { default_filter: value } }
        : previous);
      setDefaultStatus(value ? t('Default library filter saved.') : t('Default library filter cleared.'));
    } catch {
      setDefaultStatus(t('Could not save the default library filter.'));
    } finally {
      setDefaultSaving(false);
    }
  };

  const total = data?.total ?? 0;
  const hasMore = results.length < total;
  const sentinelRef = useIntersectionObserver({
    onIntersect: () => setPage((p) => p + 1),
    enabled: hasMore && !isFetching,
  });
  const formatOptions = (options?.formats ?? []).map((f) => ({ id: f, name: f }));

  return (
    <PageLayout title={t('Advanced search')} icon={PAGE_ICONS.search} bulkBarOpen={selection.active}
      back={{ href: '/', label: t('Back to library') }}>
      <form className={styles.form} onSubmit={onSubmit} data-testid="advanced-search-form">
        <div className={styles.grid}>
          {canBrowseArchive && (
            <Field label={t('Search in')} wide>
              <div className={styles.segmented} role="group" aria-label={t('Search in')}>
                {([
                  [undefined, t('My Library')], ['global', t('Global Library')], ['unowned', t('Not in your library')],
                ] as const).map(([scope, label]) => (
                  <button key={label} type="button" aria-pressed={form.scope === scope}
                    className={form.scope === scope ? styles.segActive : styles.seg}
                    onClick={() => set('scope', scope)}>{label}</button>
                ))}
              </div>
            </Field>
          )}
          <Field label={t('Title')}>
            <input className={styles.input} value={form.title} aria-label={t('Title')}
              onChange={(e) => set('title', e.target.value)} />
          </Field>
          <Field label={t('Author')}>
            <input className={styles.input} value={form.authors} aria-label={t('Author')}
              onChange={(e) => set('authors', e.target.value)} />
          </Field>
          <Field label={t('Publisher')}>
            <input className={styles.input} value={form.publisher} aria-label={t('Publisher')}
              onChange={(e) => set('publisher', e.target.value)} />
          </Field>
          <Field label={t('Description contains')}>
            <input className={styles.input} value={form.comments} aria-label={t('Description contains')}
              onChange={(e) => set('comments', e.target.value)} />
          </Field>

          <Field label={t('Read status')}>
            <div className={styles.segmented} role="group" aria-label={t('Read status')}>
              {(['all', 'unread', 'read', 'in_progress', 'did_not_finish', 'on_hold'] as ReadStatus[]).map((rs) => (
                <button key={rs} type="button"
                  className={form.read_status === rs ? styles.segActive : styles.seg}
                  aria-pressed={form.read_status === rs}
                  onClick={() => set('read_status', rs)}>
                  {t(({ all: 'Any', unread: 'Unread', read: 'Read', in_progress: 'Currently reading', did_not_finish: 'Did not finish', on_hold: 'On hold' })[rs])}
                </button>
              ))}
            </div>
          </Field>

          <Field label={t('Published')}>
            <div className={styles.rangeRow}>
              <input type="date" className={styles.input} value={form.publishstart}
                onChange={(e) => set('publishstart', e.target.value)} aria-label={t('Published after')} />
              <span className={styles.rangeSep}>→</span>
              <input type="date" className={styles.input} value={form.publishend}
                onChange={(e) => set('publishend', e.target.value)} aria-label={t('Published before')} />
            </div>
          </Field>

          <Field label={t(me && !me.role.anonymous ? 'Your rating (stars)' : 'Rating (stars)')}>
            <div className={styles.rangeRow}>
              <select className={styles.input} value={form.rating_low}
                onChange={(e) => set('rating_low', e.target.value)} aria-label={t('Minimum rating')}>
                {RATINGS.map((r) => <option key={r} value={r}>{r ? `≥ ${r}` : t('Min')}</option>)}
              </select>
              <span className={styles.rangeSep}>→</span>
              <select className={styles.input} value={form.rating_high}
                onChange={(e) => set('rating_high', e.target.value)} aria-label={t('Maximum rating')}>
                {RATINGS.map((r) => <option key={r} value={r}>{r ? `≤ ${r}` : t('Max')}</option>)}
              </select>
            </div>
          </Field>

          <Field label={t('Tags — include')}>
            <MultiSelect options={options?.tags ?? []} value={form.include_tag}
              onChange={(v) => set('include_tag', v)} placeholder={t('Any tags')} />
          </Field>
          <Field label={t('Tags — exclude')}>
            <MultiSelect options={options?.tags ?? []} value={form.exclude_tag}
              onChange={(v) => set('exclude_tag', v)} placeholder={t('No excluded tags')} />
          </Field>

          <Field label={t('Series — include')}>
            <MultiSelect options={options?.series ?? []} value={form.include_serie}
              onChange={(v) => set('include_serie', v)} placeholder={t('Any series')} />
          </Field>
          <Field label={t('Series — exclude')}>
            <MultiSelect options={options?.series ?? []} value={form.exclude_serie}
              onChange={(v) => set('exclude_serie', v)} placeholder={t('None')} />
          </Field>

          <Field label={t('Languages — include')}>
            <MultiSelect options={options?.languages ?? []} value={form.include_language}
              onChange={(v) => set('include_language', v)} placeholder={t('Any language')} />
          </Field>
          <Field label={t('Languages — exclude')}>
            <MultiSelect options={options?.languages ?? []} value={form.exclude_language}
              onChange={(v) => set('exclude_language', v)} placeholder={t('None')} />
          </Field>

          <Field label={t('Formats — include')}>
            <MultiSelect options={formatOptions} value={form.include_extension}
              onChange={(v) => set('include_extension', v.map(String))} placeholder={t('Any format')} />
          </Field>
          <Field label={t('Formats — exclude')}>
            <MultiSelect options={formatOptions} value={form.exclude_extension}
              onChange={(v) => set('exclude_extension', v.map(String))} placeholder={t('None')} />
          </Field>

          <Field label={t('Regular shelf count')}>
            <div className={styles.rangeRow}>
              <select className={styles.input} value={form.shelfCountOperator}
                aria-label={t('Compare shelf count')}
                onChange={(e) => set('shelfCountOperator', e.target.value as ShelfCountOperator)}>
                <option value="exactly">{t('Exactly')}</option>
                <option value="at_least">{t('At least')}</option>
                <option value="at_most">{t('At most')}</option>
              </select>
              <input type="number" min={0} max={MAX_SHELF_COUNT} step={1} inputMode="numeric"
                className={styles.input} value={form.shelfCount} aria-label={t('Number of shelves')}
                onChange={(e) => set('shelfCount', e.target.value)} />
            </div>
          </Field>

          {(options?.custom_columns ?? []).map((column) => (
            <Field key={column.id} label={column.name}>
              <CustomColumnInput column={column} values={form.custom} onChange={setCustom} />
            </Field>
          ))}
        </div>

        <div className={styles.actions}>
          <Button type="submit">
            <SearchIcon size={16} aria-hidden="true" focusable={false} /> {t('Search')}
          </Button>
          <Button type="button" variant="ghost" onClick={onReset}>
            <RotateCcw size={15} aria-hidden="true" focusable={false} /> {t('Reset')}
          </Button>
          {submitted && !submitted.scope && (
            <Button type="button" variant="ghost" disabled={defaultSaving}
              onClick={() => { void persistDefault(submitted); }}>
              {t('Make this my default library view')}
            </Button>
          )}
          {me?.catalog?.default_filter && (
            <Button type="button" variant="ghost" disabled={defaultSaving}
              onClick={() => { void persistDefault(null); }}>
              {t('Clear default')}
            </Button>
          )}
        </div>
        <p role="status" aria-live="polite">{defaultStatus}</p>
      </form>

      {/* Results */}
      {submitted !== null && (
        <section className={styles.results} aria-label={t('Search results')}>
          {error ? (
            <EmptyState message={error instanceof Error ? error.message : t('Search failed.')} />
          ) : isFetching && results.length === 0 ? (
            <SpinnerCentered size={32} />
          ) : results.length === 0 ? (
            <EmptyState message={t('No books match those criteria.')} />
          ) : (
            <>
              <div className={styles.resultsHead}>
                <p className={styles.resultCount}>
                  {total === 1
                    ? t('{count} result', { count: total })
                    : t('{count} results', { count: total })}
                  {data?.criteria ? ` · ${data.criteria}` : ''}
                </p>
                <SelectControls selection={selection} total={total} disabled={isFetching || isPlaceholderData} />
                <ViewSettingsMenu exportDisabled={isFetching || isPlaceholderData || !!error}
                  exportSource={{ source: 'advanced', params: { ...submitted } }}
                  toggles={<CardDisplayToggles display={cardDisplay} />} />
              </div>
              {selection.error && <p role="alert">{selection.error}</p>}
              <div className={styles.resultsGrid}>
                {results.map((book, i) => (
                  <BookCard key={book.id} book={book} quickEdit={canEdit && !selection.selecting}
                    canRead={!!me?.role?.viewer && book.in_my_library !== false}
                    membership={book.in_my_library === undefined ? undefined : book.in_my_library ? 'owned' : 'unowned'}
                    detailsEnabled={book.in_my_library !== undefined || undefined}
                    onAddToLibrary={book.in_my_library === false ? addBook : undefined}
                    addPending={add.isPending && add.variables === book.id}
                    selectable={selection.selecting} selected={selection.selected.has(book.id)}
                    selectionDisabled={selection.locked} onToggleSelect={selection.toggle}
                    hideActions={cardDisplay.actionsHidden} customColumnDefinitions={customColumns}
                    hideReadingTags={cardDisplay.readingTagsHidden}
                hideShelfTags={cardDisplay.shelfTagsHidden}
                    style={{ animationDelay: i < 24 ? `${i * 35}ms` : '0ms' }} />
                ))}
              </div>
              {hasMore && (
                <div ref={sentinelRef} className={styles.loadMore}>
                  {isFetching && (<><Spinner size={16} /> {t('Loading…')}</>)}
                </div>
              )}
            </>
          )}
        </section>
      )}
      <SelectionBar selection={selection} books={results} onChanged={() => {
        qc.removeQueries({ queryKey: ['adv-search'] });
        clearResults();
      }} />
    </PageLayout>
  );
}

const CC_STARS = ['1', '2', '3', '4', '5'];

/** One custom column's criteria, in the field names the classic advanced
 *  search posts (#2365): a range for numbers and dates, a Yes/No/Empty choice,
 *  the column's own values for a fixed list, a star count, else "contains". */
function CustomColumnInput({ column, values, onChange }: {
  column: SearchCustomColumn;
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
}) {
  const t = useT();
  const key = `custom_column_${column.id}`;
  const value = (suffix = '') => values[key + suffix] ?? '';
  const range = (type: 'number' | 'date', low: string, high: string) => (
    <div className={styles.rangeRow}>
      <input type={type} className={styles.input} value={value(low)}
        step={column.datatype === 'float' ? 'any' : undefined}
        aria-label={`${column.name} ${t('From:')}`}
        onChange={(e) => onChange(key + low, e.target.value)} />
      <span className={styles.rangeSep}>→</span>
      <input type={type} className={styles.input} value={value(high)}
        step={column.datatype === 'float' ? 'any' : undefined}
        aria-label={`${column.name} ${t('To:')}`}
        onChange={(e) => onChange(key + high, e.target.value)} />
    </div>
  );
  const choice = (options: { value: string; text: string }[]) => (
    <select className={styles.input} value={value()} aria-label={column.name}
      onChange={(e) => onChange(key, e.target.value)}>
      <option value="">{t('Any')}</option>
      {options.map((o) => <option key={o.value} value={o.value}>{o.text}</option>)}
    </select>
  );

  switch (column.datatype) {
    case 'int':
    case 'float':
      return range('number', '_low', '_high');
    case 'datetime':
      return range('date', '_start', '_end');
    case 'bool':
      return choice([
        { value: 'True', text: t('Yes') },
        { value: 'False', text: t('No') },
        { value: 'Empty', text: t('Empty') },
      ]);
    case 'enumeration':
      return choice((column.enum_values ?? []).map((v) => ({ value: v, text: v })));
    case 'rating':
      return choice(CC_STARS.map((r) => ({ value: r, text: '★'.repeat(Number(r)) })));
    default:
      return (
        <input className={styles.input} value={value()} aria-label={column.name}
          onChange={(e) => onChange(key, e.target.value)} />
      );
  }
}

// A labelled group. role=group + aria-labelledby is valid for one OR several
// controls (a <label> may only wrap a single control — several date/rating/
// MultiSelect fields wrap two+). Individual controls carry their own names.
function Field({ label, wide, children }: { label: string; wide?: boolean; children: React.ReactNode }) {
  const id = useId();
  return (
    <div className={`${styles.field} ${wide ? styles.fieldWide : ''}`} role="group" aria-labelledby={id}>
      <span className={styles.label} id={id}>{label}</span>
      {children}
    </div>
  );
}
