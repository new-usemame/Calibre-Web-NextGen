import { useEffect, useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Database } from 'lucide-react';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiPost, apiUrl, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import styles from './AdminLibraryLocation.module.css';

interface Library { found: boolean; readable?: boolean; books?: number; in_use?: boolean; writable?: boolean }
interface Location {
  path: string; library: Library; locked: boolean; books_elsewhere: boolean; books_path: string;
  content_server: boolean; google_drive: boolean;
}

const ADDRESS = '/api/v1/admin/library-location';

/** Where the Calibre library is (cps/api/admin_library_location.py). */
export function AdminLibraryLocation() {
  const t = useT();
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey: ['library-location'], queryFn: () => apiGet<Location>(ADDRESS), staleTime: 0 });
  const [path, setPath] = useState('');
  const [elsewhere, setElsewhere] = useState(false);
  const [booksPath, setBooksPath] = useState('');
  const [seen, setSeen] = useState<Library & { path: string }>();
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string }>();
  useEffect(() => {
    if (!data) return;
    setPath(data.path); setElsewhere(data.books_elsewhere); setBooksPath(data.books_path); setSeen(undefined); setSure(false);
  }, [data]);

  const layout = { width: 'text', title: t('Library location'), icon: Database, back: { href: '/admin', label: t('Admin') } } as const;
  if (error) return <PageLayout {...layout}><SectionError message={t('Could not load the settings.')} onRetry={() => { void refetch(); }} /></PageLayout>;
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const moved = path !== data.path;
  const another = moved && !!seen?.readable && !seen.in_use;
  const books = (count = 0) => count === 1 ? t('{count} book', { count }) : t('{count} books', { count });
  const work = async (what: () => Promise<void>) => {
    setBusy(true); setSaid(undefined);
    try { await what(); } catch (reason) {
      setSaid({ ok: false, text: reason instanceof ApiError ? reason.message : t('That did not work. Try again.') });
    } finally { setBusy(false); }
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    // A path is looked at before anything is saved.
    if (moved && !seen) {
      void work(async () => { setSeen(await apiPost<Library & { path: string }>(`${ADDRESS}/check`, { path })); });
      return;
    }
    void work(async () => {
      const now = await apiPost<Location>(ADDRESS, { path, books_elsewhere: elsewhere, books_path: booksPath, another_library: another && sure });
      client.setQueryData(['library-location'], now);
      if (moved) await client.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'library-location' });
      setSaid({ ok: true, text: t('Saved.') });
    });
  };
  const state = (library: Library) => !library.found ? t('There is no Calibre library here: metadata.db is missing.')
    : !library.readable ? t('There is a metadata.db here, but it can’t be opened. It may be damaged, or this server may not read it.')
      : !library.writable ? t('{books}, but this server may not change the library. Check the owner and the permissions of the folder.', { books: books(library.books) })
        : books(library.books);
  const changed = moved || elsewhere !== data.books_elsewhere || (elsewhere && booksPath !== data.books_path);
  return (
    <PageLayout {...layout}>
      <form className={styles.form} onSubmit={submit}>
        <section>
          <h2>{t('The library')}</h2>
          <p className={styles.now}><code>{data.path || '?'}</code><span>{state(data.library)}</span></p>
          {data.locked
            ? <p>{t('The container finds your library in /calibre-library by itself when it starts. To use another one, change which folder of your computer is mounted there in docker-compose.yml, on the left of the colon.')}</p>
            : <>
              <label htmlFor="library-path">{t('Folder with metadata.db')}</label>
              <input id="library-path" value={path} spellCheck={false} autoCapitalize="off" onChange={(event) => { setPath(event.target.value); setSeen(undefined); setSure(false); }} />
              {moved && seen && <div className={another ? styles.careful : styles.found} role="status">
                <p>{seen.readable && seen.in_use ? t('This is the library you use now, in a new place: {books}. Everything your readers stored stays.', { books: books(seen.books) })
                  : another ? t('This is another library, with {books}.', { books: books(seen.books) }) : state(seen)}</p>
                {another && <label className={styles.check}>
                  <input type="checkbox" checked={sure} onChange={(event) => setSure(event.target.checked)} />
                  <span>{t('Delete what all accounts stored with the books of the old library: reading places, highlights, ratings and the books on their shelves. This can’t be undone.')}</span>
                </label>}
              </div>}
            </>}
        </section>
        <section>
          <h2>{t('The books')}</h2>
          <label className={styles.check}>
            <input type="checkbox" checked={elsewhere} disabled={data.content_server && !elsewhere} onChange={(event) => setElsewhere(event.target.checked)} />
            <span>{t('The books are in another folder than metadata.db')}
              {data.content_server && <small>{t('Not possible while the Calibre content server is on.')}</small>}</span>
          </label>
          {elsewhere && <>
            <label htmlFor="books-path">{t('Folder with the books')}</label>
            <input id="books-path" value={booksPath} required spellCheck={false} autoCapitalize="off" onChange={(event) => setBooksPath(event.target.value)} />
          </>}
        </section>
        {said && <p role={said.ok ? 'status' : 'alert'} className={said.ok ? styles.good : styles.bad}>{said.text}</p>}
        <Button type="submit" disabled={busy || !changed || (moved && !!seen && (!seen.readable || (another && !sure)))}>
          {moved && !seen ? t('Look what is there') : t('Save')}
        </Button>
        <p className={styles.rest}>
          {data.google_drive ? t('Google Drive, and rebuilding a damaged library from its book folders, are in the old interface:')
            : t('Rebuilding a damaged library from its book folders is in the old interface:')}{' '}
          <a href={apiUrl('/admin/dbconfig')} target="_blank" rel="noreferrer">{t('Open the old page')}</a>
        </p>
      </form>
    </PageLayout>
  );
}
