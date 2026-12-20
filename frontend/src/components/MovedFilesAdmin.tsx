import { useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiPost } from '../lib/api';
import { selectAllState, toggleAll, toggleOne } from '../lib/coverFlagSelection';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import styles from './CoverFlagRepairAdmin.module.css';
import own from './MovedFilesAdmin.module.css';

interface MovedBook {
  id: number;
  title: string;
  state: 'found' | 'several' | 'missing' | 'unreadable';
  recorded_folder: string;
  folder: string | null;
  names: Record<string, string>;
  lost: string[];
  certain: boolean;
  evidence: string | null;
}
interface ScanPart { books: MovedBook[]; checked: number; next_after: number | null }
interface RepairResponse { fixed: number; skipped: number }

const REPAIR_AT_ONCE = 500;

/** Find books whose files moved on disk while the library still names the old place (#2073).
 *  The scan only reads. A repair changes the library's record and never a file. */
export function MovedFilesAdmin() {
  const t = useT();
  const announce = useAnnouncer();
  const qc = useQueryClient();
  const selectAllBox = useRef<HTMLInputElement>(null);
  const [books, setBooks] = useState<MovedBook[] | null>(null);
  const [checked, setChecked] = useState(0);
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);
  const report = (text: string, error: boolean) => {
    setMessage({ text, error });
    announce(text, { assertive: error });
  };

  const failure = (err: Error, fallback: string): string => {
    switch (err instanceof ApiError ? err.detail?.code : undefined) {
      case 'not_available': return t('This is not available for Google Drive libraries.');
      case 'library_unavailable': return t("The books folder can't be read right now. Check that its drive is connected, then scan again.");
      case 'write_failed': return t('Could not update the library database. No books were changed.');
      default: return fallback;
    }
  };

  const scan = useMutation({
    mutationFn: async () => {
      const all: MovedBook[] = [];
      let after: number | null = 0;
      let total = 0;
      while (after !== null) {
        const part: ScanPart = await apiPost<ScanPart>('/api/v1/admin/moved-files/scan', { after });
        all.push(...part.books);
        total += part.checked;
        setChecked(total);
        after = part.next_after;
      }
      return all;
    },
    onSuccess: (all) => {
      setBooks(all);
      setSelected(new Set(all.filter(book => book.state === 'found' && book.certain).map(book => book.id)));
      report(all.length
        ? t('{count} book(s) have files that are not where the library expects them.', { count: all.length })
        : t('Every book has its files where the library expects them.'), false);
    },
    onError: (err: Error) => {
      setBooks(null);
      report(failure(err, t('Could not scan the library.')), true);
    },
  });

  const repair = useMutation({
    mutationFn: async (chosen: MovedBook[]) => {
      const total: RepairResponse = { fixed: 0, skipped: 0 };
      for (let start = 0; start < chosen.length; start += REPAIR_AT_ONCE) {
        const part = await apiPost<RepairResponse>('/api/v1/admin/moved-files/repair', {
          books: chosen.slice(start, start + REPAIR_AT_ONCE)
            .map(({ id, folder, names, certain, evidence }) => ({ id, folder, names, certain, evidence })),
        });
        total.fixed += part.fixed;
        total.skipped += part.skipped;
      }
      return total;
    },
    onSuccess: async (result) => {
      setBooks(null);
      setSelected(new Set());
      const done = t('{count} book(s) can be opened again.', { count: result.fixed });
      report(result.skipped
        ? `${done} ${t('{count} book(s) were skipped because they changed since the scan.', { count: result.skipped })}`
        : done, false);
      await qc.invalidateQueries({ queryKey: ['books'] });
    },
    onError: (err: Error) => report(failure(err, t('Could not repair the books.')), true),
  });

  const found = books?.filter(book => book.state === 'found') ?? [];
  const others = books?.filter(book => book.state !== 'found') ?? [];
  const ids = found.map(book => book.id);
  const state = selectAllState(selected, ids);
  useEffect(() => {
    if (selectAllBox.current) selectAllBox.current.indeterminate = state === 'some';
  }, [state]);
  const busy = scan.isPending || repair.isPending;

  const reason = (book: MovedBook): string => {
    if (book.state === 'several') return t('More than one folder or file could be this book.');
    if (book.state === 'unreadable') return t("The server isn't allowed to read this book's folder.");
    return t('Not found: {formats}', { formats: book.lost.join(', ') });
  };

  return <section className={styles.section} aria-labelledby="moved-files-heading" id="moved-files">
    <h2 id="moved-files-heading" tabIndex={-1} className={styles.heading}>{t('Find moved book files')}</h2>
    <p className={styles.hint}>{t("Find books that won't open because their folder or files have another name on disk than in the library, for example after a rename that was interrupted.")}</p>
    <p className={styles.hint}>{t('A repair only corrects the library. It never moves, renames or deletes a file.')}</p>

    <div className={styles.actions}>
      <Button type="button" variant="ghost" disabled={busy}
        onClick={() => { setMessage(null); setBooks(null); setChecked(0); scan.mutate(); }}>
        {scan.isPending ? t('Scanning…') : t('Scan library')}
      </Button>
    </div>
    {scan.isPending && checked > 0 && <p className={styles.message}>{t('{count} book(s) checked so far.', { count: checked })}</p>}

    {found.length > 0 && <div className={own.results}>
      <div className={styles.toolbar}>
        <label className={styles.selectAll}>
          <input ref={selectAllBox} type="checkbox" checked={state === 'all'} disabled={busy}
            onChange={() => setSelected(toggleAll(selected, ids))} />
          {t('Select all books')}
        </label>
        <span className={styles.count} aria-live="polite">
          {t('{selected} of {count} selected', { selected: selected.size, count: ids.length })}
        </span>
      </div>
      <ul className={styles.list} aria-label={t('Books whose files were found')}>
        {found.map(book => <li key={book.id}>
          <label className={styles.row}>
            <input type="checkbox" checked={selected.has(book.id)} disabled={busy}
              onChange={() => setSelected(toggleOne(selected, book.id))} />
            <span className={styles.title}>
              {book.title}
              <span className={own.detail}>{t('Found in {folder}', { folder: book.folder ?? '' })}</span>
              {book.folder === book.recorded_folder &&
                <span className={own.detail}>{t('File name on disk: {name}', { name: [...new Set(Object.values(book.names))].join(', ') })}</span>}
              {book.lost.length > 0 &&
                <span className={own.detail}>{t('Not found: {formats}', { formats: book.lost.join(', ') })}</span>}
              {!book.certain &&
                <span className={own.detail}>{t('Matched by its number only. Check that the folder is this book.')}</span>}
            </span>
          </label>
        </li>)}
      </ul>
      <div className={styles.actions}>
        <Button type="button" disabled={busy || selected.size === 0}
          onClick={() => { setMessage(null); repair.mutate(found.filter(book => selected.has(book.id))); }}>
          {repair.isPending ? t('Repairing…') : t('Repair selected books')}
        </Button>
      </div>
    </div>}

    {others.length > 0 && <div className={own.results}>
      <h3 className={own.subheading}>{t("Can't be repaired here ({count})", { count: others.length })}</h3>
      <ul className={styles.list} aria-label={t('Books with missing files')} tabIndex={0}>
        {others.map(book => <li key={book.id} className={own.plain}>
          {book.title}
          <span className={own.detail}>{reason(book)}</span>
          <span className={own.detail}>{book.recorded_folder}</span>
        </li>)}
      </ul>
    </div>}

    {message && <p role={message.error ? 'alert' : 'status'}
      className={`${styles.message} ${message.error ? styles.error : ''}`}>{message.text}</p>}
  </section>;
}
