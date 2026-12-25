import { useDeferredValue, useRef, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Copy, Download, FileText, RefreshCw, Search, ShieldCheck } from 'lucide-react';
import { Link } from 'wouter';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiUrl, ApiError } from '../lib/api';
import { copyText } from '../lib/clipboard';
import { useT } from '../lib/i18n';
import settings from '../components/ServerSettings.module.css';
import styles from './AdminLogs.module.css';

interface Entry { time: string; level: string; source: string; text: string }
interface Logs { files: { key: string; name: string }[]; file: string; level: string; entries: Entry[]; more: boolean }

const PROBLEM = new Set(['ERROR', 'CRIT', 'CRITICAL']);

function LogEntry({ entry }: { entry: Entry }) {
  const [first, ...rest] = entry.text.split('\n');
  const tone = PROBLEM.has(entry.level) ? styles.error : entry.level.startsWith('WARN') ? styles.warning : '';
  return (
    <li className={`${styles.entry} ${tone}`}>
      {entry.level && <p className={styles.meta}>
        <strong>{entry.level}</strong> <span>{entry.time.split(',')[0]}</span> <span>{entry.source}</span>
      </p>}
      <p className={styles.text}>{first}</p>
      {/* The last line of a traceback names the error; the rest is one tap away. */}
      {rest.length > 0 && <details>
        <summary className={styles.text}>{rest[rest.length - 1].trim() || '…'}</summary>
        <pre className={styles.text}>{rest.join('\n')}</pre>
      </details>}
    </li>
  );
}

/** The server's log, newest first (cps/api/admin_logs.py). */
export function AdminLogs() {
  const t = useT();
  const [file, setFile] = useState('app');
  const [problems, setProblems] = useState(false);
  const [search, setSearch] = useState('');
  const [report, setReport] = useState<{ text: string; note: string } | null>(null);
  const [preparing, setPreparing] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  const words = useDeferredValue(search.trim());
  const address = `/api/v1/admin/logs?${new URLSearchParams({ file, level: problems ? 'problems' : '', q: words })}`;
  const { data, error, isFetching, refetch } = useQuery({
    queryKey: ['admin-logs', address], queryFn: () => apiGet<Logs>(address), placeholderData: keepPreviousData, staleTime: 0,
  });

  const layout = { title: t('Logs'), icon: FileText, back: { href: '/admin', label: t('Admin') } } as const;
  if (error) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the log.')}
      onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const prepare = async () => {
    setPreparing(true);
    try {
      setReport({ text: (await apiGet<{ text: string }>(`${address}&clean=1`)).text, note: '' });
      window.setTimeout(() => box.current?.focus(), 0);
    } catch (reason) {
      setReport({ text: '', note: reason instanceof ApiError ? reason.message : t('Could not load the log.') });
    } finally { setPreparing(false); }
  };
  const copy = async () => {
    if (!report) return;
    try {
      await copyText(report.text);
      setReport({ ...report, note: t('Copied to clipboard.') });
    } catch {
      box.current?.select();
      setReport({ ...report, note: t('Your browser did not allow copying. The text is selected, so you can copy it yourself.') });
    }
  };

  if (data.files.length === 0) {
    return <PageLayout {...layout}><EmptyState icon={FileText}
      message={t('The server writes its log to the console instead of a file. Read it there, for example with “docker logs”, or change it under Basic settings.')}>
      <Link href="/admin/server#config_logfile" className={styles.link}>{t('Basic settings')}</Link>
    </EmptyState></PageLayout>;
  }

  return (
    <PageLayout {...layout}
      hint={<>{t('The newest entries come first.')} {t('Log level: {level}.', { level: data.level })}{' '}
        <Link href="/admin/server#config_log_level">{t('Change it')}</Link></>}
      actions={<Button variant="ghost" size="sm" disabled={isFetching} onClick={() => { void refetch(); }}>
        <RefreshCw size={15} aria-hidden="true" focusable={false} /> {t('Refresh')}</Button>}>
      <div className={settings.search} role="search">
        <Search size={16} aria-hidden="true" focusable={false} />
        <input type="search" value={search} placeholder={t('Search the log')} aria-label={t('Search the log')}
          onChange={(event) => { setSearch(event.target.value); setReport(null); }} />
      </div>
      <div className={styles.tools}>
        <div className={styles.choice} role="group" aria-label={t('Show')}>
          <button type="button" aria-pressed={!problems} onClick={() => { setProblems(false); setReport(null); }}>{t('Everything')}</button>
          <button type="button" aria-pressed={problems} onClick={() => { setProblems(true); setReport(null); }}>{t('Warnings and errors')}</button>
        </div>
        {data.files.length > 1 && <select value={file} aria-label={t('Log file')} className={styles.file}
          onChange={(event) => { setFile(event.target.value); setReport(null); }}>
          {data.files.map(({ key, name }) => <option key={key} value={key}>{name}</option>)}
        </select>}
        <span className={styles.gap} />
        <Button variant="ghost" size="sm" disabled={preparing || data.entries.length === 0} onClick={() => { void prepare(); }}>
          <ShieldCheck size={15} aria-hidden="true" focusable={false} /> {t('For a bug report')}</Button>
        <a className={styles.link} href={apiUrl(`/admin/logdownload/${data.file === 'access' ? 1 : 0}`)} download>
          <Download size={15} aria-hidden="true" focusable={false} /> {t('Download')}</a>
      </div>
      {report && <section className={styles.report} aria-label={t('For a bug report')}>
        {report.text && <>
          <p>{t('These are the entries below without the names of your accounts, email and network addresses, and sign-in tokens. Book titles stay. Have a look before you post it.')}</p>
          <textarea ref={box} readOnly rows={10} value={report.text} aria-label={t('Text for a bug report')} />
        </>}
        <div className={styles.tools}>
          {report.text && <Button size="sm" onClick={() => { void copy(); }}><Copy size={15} aria-hidden="true" focusable={false} /> {t('Copy')}</Button>}
          <Button variant="ghost" size="sm" onClick={() => setReport(null)}>{t('Close')}</Button>
          <span role="status">{report.note}</span>
        </div>
      </section>}
      {data.entries.length === 0
        ? <p role="status">{words || problems ? t('Nothing in the log matches.') : t('The log is empty.')}</p>
        : <ol className={styles.entries} aria-busy={isFetching}>
          {data.entries.map((entry, index) => <LogEntry key={`${entry.time}-${data.entries.length - index}`} entry={entry} />)}
        </ol>}
      {data.more && <p className={styles.end}>{t('Older entries are in the file you can download.')}</p>}
    </PageLayout>
  );
}
