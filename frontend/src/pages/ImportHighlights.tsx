import { useDeferredValue, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearch } from 'wouter';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { apiGet, apiUpload, ApiError } from '../lib/api';
import { formatAuthors } from '../lib/authors';
import { useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';
import { useMe } from '../lib/queries';
import styles from './ImportHighlights.module.css';

type Counts = Record<string, number>;
interface CalibreReader { user_type: string; user: string; highlights: number; books: number }

/** Highlights made elsewhere: on a Kobo, on a Kindle, or in Calibre's own viewer. */
export function ImportHighlights() {
  const t = useT();
  const book = new URLSearchParams(useSearch()).get('book');
  const admin = !!useMe().data?.role?.admin;
  // One library's Calibre highlights can be several people's, so only an administrator sees them.
  const calibre = useQuery({ queryKey: ['calibre-readers'], enabled: admin,
    queryFn: () => apiGet<{ readers: CalibreReader[] }>('/api/annotations/calibre-readers') }).data?.readers ?? [];
  return (
    <PageLayout width="text" title={t('Import highlights and notes')} icon={PAGE_ICONS.annotations}
      back={book && /^\d+$/.test(book) ? { href: `/book/${book}/annotations`, label: t('Highlights and notes') } : { href: '/account', label: t('Account') }}
      hint={t('They are added to your own account, in the books this library has.')}>
      <FromKobo />
      <FromKindle />
      {calibre.length > 0 && <FromCalibre readers={calibre} />}
    </PageLayout>
  );
}

/** Runs one import and shows below its button what came of it. */
function Section({ id, title, children, button, lines, work, more }: {
  id: string; title: string; children: ReactNode; button: string; lines: [string, string][];
  work: (say: (text: string) => void) => Promise<Counts>;
  /** Shown below what came of it. */
  more?: ReactNode;
}) {
  const t = useT();
  const client = useQueryClient();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [counts, setCounts] = useState<Counts | null>(null);
  const run = async () => {
    setBusy(t('Importing…')); setError(''); setCounts(null);
    try {
      setCounts(await work(setBusy));
      void client.invalidateQueries({ queryKey: ['annotations'] });
    } catch (reason) {
      setError(reason instanceof ApiError && reason.message ? reason.message : t('That did not work. Try again.'));
    } finally { setBusy(''); }
  };
  return (
    <section className={styles.section} aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <form onSubmit={(event) => { event.preventDefault(); void run(); }}>
        {children}
        <Button type="submit" variant="primary" disabled={!!busy}>{busy || button}</Button>
      </form>
      <p role="alert" className={error ? styles.error : styles.empty}>{error}</p>
      <div role="status">
        {counts && (
          <ul className={styles.result}>
            {lines.filter(([key], index) => index === 0 || counts[key] > 0).map(([key, label]) => (
              <li key={key}><strong>{counts[key] ?? 0}</strong> {label}</li>
            ))}
          </ul>
        )}
      </div>
      {!busy && more}
    </section>
  );
}

interface Unmatched { title: string; author: string; highlights: number }

/** Runs an import that answers in parts, each with where to go on, and adds up the counts. */
async function inParts<Extra>(address: string, fields: Record<string, string | File>, say: (left: number) => void, stopped: string,
  each?: (part: Extra) => void): Promise<Counts> {
  const totals: Counts = {};
  for (let after: number | null = 0; after !== null;) {
    const body = new FormData();
    for (const [name, value] of Object.entries(fields)) body.append(name, value);
    body.append('after', String(after));
    let part: Record<string, unknown> & { next_after: number | null; books_left: number };
    try {
      part = await apiUpload(address, body);
    } catch (reason) {
      // The first answer says what is wrong with the request; a later one only that it stopped.
      if (after === 0 && reason instanceof ApiError && reason.status < 500) throw reason;
      throw new ApiError(500, stopped);
    }
    for (const [key, count] of Object.entries(part)) if (typeof count === 'number') totals[key] = (totals[key] ?? 0) + count;
    each?.(part as Extra);
    after = part.next_after;
    if (after !== null) say(part.books_left);
  }
  return totals;
}

function FromKindle() {
  const t = useT();
  const input = useRef<HTMLInputElement>(null);
  const [unmatched, setUnmatched] = useState<Unmatched[]>([]);
  const upload = (fields: Record<string, string>, say: (text: string) => void, each?: (part: { unmatched: Unmatched[] }) => void) => {
    const file = input.current?.files?.[0];
    return inParts('/annotations/import/clippings', file ? { ...fields, file } : fields,
      (left) => say(t('Importing… {count} books left', { count: left })),
      t('The import stopped before it was done. Start it again to continue; nothing is imported twice.'), each);
  };
  return (
    <Section id="from-kindle" title={t('From a Kindle')} button={t('Import')} lines={[
      ['imported', t('new highlights imported')],
      ['unplaced', t("of these not found in the book's EPUB, so listed without a place in the text")],
      ['updated', t('updated from a newer note')],
      ['skipped_existing', t('imported earlier (skipped)')],
      ['skipped_newer_server', t('changed here since the import (kept as they are)')],
      ['skipped_hidden', t('deleted here since the import (not brought back)')],
      ['skipped_limit', t("without their words: the publisher's limit on copying was reached")],
      ['failed', t('could not be saved. Importing again retries them')],
    ]} work={(say) => {
      setUnmatched([]);
      return upload({}, say, (part) => setUnmatched((before) => [...before, ...part.unmatched]));
    }} more={unmatched.length > 0 && (
      <div className={styles.unmatched}>
        <h3>{t('Not found in this library')}</h3>
        <p className={styles.quiet}>{t('If one of these is here under another title, choose it.')}</p>
        <ul>
          {unmatched.map((book) => (
            <ChooseBook key={`${book.title}|${book.author}`} from={book}
              take={(id) => upload({ title: book.title, author: book.author, book_id: String(id) }, () => {})} />
          ))}
        </ul>
      </div>
    )}>
      <p>{t('Connect the Kindle with its USB cable and choose the file My Clippings.txt from the folder documents on it.')}</p>
      <p className={styles.quiet}>{t('On a Mac, a Kindle Scribe or a Kindle from 2024 or later shows its files only in Amazon’s app “Send to Kindle”, under Tools ▸ USB File Manager. The same file from KOReader or an Xteink reader works too.')}</p>
      <input ref={input} type="file" required accept=".txt,text/plain" className={styles.file} aria-label={t('My Clippings.txt')} />
    </Section>
  );
}

/** One book of the file that was not recognised: find it here by hand. */
function ChooseBook({ from, take }: { from: Unmatched; take: (id: number) => Promise<Counts> }) {
  const t = useT();
  const client = useQueryClient();
  const [search, setSearch] = useState<string | null>(null);
  const [said, setSaid] = useState('');
  const [busy, setBusy] = useState(false);
  const words = useDeferredValue((search ?? '').trim());
  const { data } = useQuery({ queryKey: ['choose-book', words], enabled: search !== null && words.length > 1,
    queryFn: ({ signal }) => apiGet<{ items: { id: number; title: string; authors: string[] }[] }>(
      `/api/v1/books?per_page=6&search=${encodeURIComponent(words)}`, { signal }) });
  const choose = async (id: number, title: string) => {
    setBusy(true);
    try {
      const counts = await take(id);
      setSaid(t('{count} imported into {title}.', { count: counts.imported ?? 0, title }));
      setSearch(null);
      void client.invalidateQueries({ queryKey: ['annotations'] });
    } catch (reason) {
      setSaid(reason instanceof ApiError && reason.message ? reason.message : t('That did not work. Try again.'));
    } finally { setBusy(false); }
  };
  return (
    <li>
      <div className={styles.lost}>
        <span><strong>{from.title}</strong>{from.author && ` (${from.author})`}<br />
          <span className={styles.quiet}>{t('Highlights: {count}', { count: from.highlights })}</span></span>
        {search === null && !said && <Button type="button" variant="ghost" size="sm" aria-label={t('Choose the book for {title}', { title: from.title })}
          onClick={() => setSearch(from.title.split(/[:([]/)[0].trim())}>{t('Choose the book')}</Button>}
      </div>
      {search !== null && <>
        <input type="search" value={search} autoFocus aria-label={t('Search for the book')} onChange={(event) => setSearch(event.target.value)} />
        <ul className={styles.found}>
          {data?.items.map((book) => (
            <li key={book.id}><button type="button" disabled={busy} onClick={() => { void choose(book.id, book.title); }}>
              {book.title} <span>{formatAuthors(book.authors)}</span></button></li>
          ))}
        </ul>
        {data?.items.length === 0 && <p className={styles.quiet}>{t('No books here.')}</p>}
      </>}
      <p role="status" className={styles.empty}>{said}</p>
    </li>
  );
}

function FromKobo() {
  const t = useT();
  const input = useRef<HTMLInputElement>(null);
  return (
    <Section id="from-kobo" title={t('From a Kobo')} button={t('Import')} lines={[
      ['imported', t('new highlights imported')],
      ['updated', t('updated from a newer copy on the Kobo')],
      ['skipped_existing', t('imported earlier (skipped)')],
      ['skipped_newer_server', t('changed here since the import (kept as they are)')],
      ['skipped_orphan', t("for books you can't open (skipped)")],
      ['skipped_hidden', t('deleted on the Kobo (skipped)')],
      ['skipped_empty', t('without any text (skipped)')],
      ['unreadable', t('unreadable in the file (skipped)')],
      ['failed', t('could not be saved. Importing again retries them')],
    ]} work={async () => {
      const body = new FormData();
      const file = input.current?.files?.[0];
      if (file) body.append('file', file);
      const counts = await apiUpload<Counts>('/annotations/import', body);
      return { ...counts, unreadable: (counts.skipped_invalid ?? 0) + (counts.skipped_invalid_content_id ?? 0) };
    }}>
      <p>{t('Connect the Kobo with its USB cable and choose the file KoboReader.sqlite from the folder .kobo on it. That folder is hidden: on a Mac, press Command, Shift and the full stop to see it, on Windows turn on “Hidden items”.')}</p>
      <p className={styles.quiet}>{t('The server reads the file once and does not keep it.')}</p>
      <input ref={input} type="file" required accept=".sqlite,application/x-sqlite3,application/octet-stream"
        className={styles.file} aria-label={t('KoboReader.sqlite')} />
    </Section>
  );
}

function FromCalibre({ readers }: { readers: CalibreReader[] }) {
  const t = useT();
  const [chosen, setChosen] = useState(0);
  return (
    <Section id="from-calibre" title={t('From Calibre')} button={t('Import')} lines={[
      ['imported', t('new highlights imported')],
      ['unplaced', t("of these not found in the book's EPUB, so listed without a place in the text")],
      ['updated', t('updated from a newer Calibre copy')],
      ['skipped_existing', t('imported earlier (skipped)')],
      ['skipped_newer_server', t('changed here since the import (kept as they are)')],
      ['skipped_hidden', t('deleted here since the import (not brought back)')],
      ['skipped_orphan', t("for books you can't open (skipped)")],
      ['skipped_empty', t('without any text (skipped)')],
      ['failed', t('could not be saved. Importing again retries them')],
    ]} work={(say) => inParts('/annotations/import/calibre', { user_type: readers[chosen].user_type, user: readers[chosen].user },
      (left) => say(t('Importing… {count} books left', { count: left })),
      t('The import stopped before it was done. Start it again to continue; nothing is imported twice.'))}>
      <p>{t("This library holds highlights made in Calibre's own e-book viewer. Import them to see them here and on your devices. They go into your account only, and nothing in the library changes.")}</p>
      <label className={styles.who}>{t('Made by')}
        <select value={chosen} onChange={(event) => setChosen(Number(event.target.value))}>
          {readers.map((reader, index) => (
            <option key={`${reader.user_type}:${reader.user}`} value={index}>
              {reader.user_type === 'local' ? t("Calibre's viewer on a computer") : t("{name} in Calibre's content server", { name: reader.user })}
              {' '}({t('{highlights} highlights in {books} books', { highlights: reader.highlights, books: reader.books })})
            </option>
          ))}
        </select>
      </label>
    </Section>
  );
}
