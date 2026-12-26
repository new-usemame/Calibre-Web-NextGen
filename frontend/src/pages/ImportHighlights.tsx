import { useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearch } from 'wouter';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { apiGet, apiUpload, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';
import { useMe } from '../lib/queries';
import styles from './ImportHighlights.module.css';

type Counts = Record<string, number>;
interface CalibreReader { user_type: string; user: string; highlights: number; books: number }

/** Highlights made elsewhere: on a Kobo, or in Calibre's own viewer. */
export function ImportHighlights() {
  const t = useT();
  const book = new URLSearchParams(useSearch()).get('book');
  const admin = !!useMe().data?.role?.admin;
  // One library's Calibre highlights can be several people's, so only an administrator sees them.
  const calibre = useQuery({ queryKey: ['calibre-readers'], enabled: admin,
    queryFn: () => apiGet<{ readers: CalibreReader[] }>('/api/annotations/calibre-readers') }).data?.readers ?? [];
  return (
    <PageLayout width="text" title={t('Import highlights and notes')} icon={PAGE_ICONS.annotations}
      back={book && /^\d+$/.test(book) ? { href: `/book/${book}/annotations`, label: t('Highlights and notes') } : { href: '/', label: t('Library') }}
      hint={t('They are added to your own account, in the books this library has.')}>
      <FromKobo />
      {calibre.length > 0 && <FromCalibre readers={calibre} />}
    </PageLayout>
  );
}

/** Runs one import and shows below its button what came of it. */
function Section({ id, title, children, button, lines, work }: {
  id: string; title: string; children: ReactNode; button: string; lines: [string, string][];
  work: (say: (text: string) => void) => Promise<Counts>;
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
    </section>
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
    ]} work={async (say) => {
      const totals: Counts = {};
      // Each call does as many books as fit in a few seconds.
      for (let after: number | null = 0; after !== null;) {
        const body = new FormData();
        body.append('user_type', readers[chosen].user_type);
        body.append('user', readers[chosen].user);
        body.append('after', String(after));
        let part: Counts & { next_after: number | null };
        try {
          part = await apiUpload('/annotations/import/calibre', body);
        } catch {
          throw new ApiError(500, t('The import stopped before it was done. Start it again to continue; nothing is imported twice.'));
        }
        for (const [key, count] of Object.entries(part)) totals[key] = (totals[key] ?? 0) + (count ?? 0);
        after = part.next_after;
        if (after !== null) say(t('Importing… {count} books left', { count: part.books_left }));
      }
      return totals;
    }}>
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
