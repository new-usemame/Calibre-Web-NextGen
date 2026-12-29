import { useState } from 'react';
import type { ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleAlert, CircleCheck, Play, Power, RotateCcw, Square, Unplug, Wrench } from 'lucide-react';
import { Link } from 'wouter';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { ReproduceMode } from '../components/ReproduceMode';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiPost, apiUrl, ApiError } from '../lib/api';
import { useI18n, useT } from '../lib/i18n';
import { serverIsBack } from '../lib/serverIsBack';
import styles from './AdminTools.module.css';

interface Job { key: string; running: boolean; log: string; at: string | null; current: number; total: number }
interface Tools { jobs: Job[]; format: string; keeps_repaired: boolean; backup: boolean; hardcover: boolean }
interface Services { import: boolean | null; metadata: boolean | null }

const ADDRESS = '/api/v1/admin/tools';

/** Jobs that go through the whole library, and what an administrator does to the
 *  server itself (cps/api/admin_tools.py). */
export function AdminTools() {
  const t = useT();
  const { locale } = useI18n();
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({
    queryKey: ['admin-tools'], queryFn: () => apiGet<Tools>(ADDRESS), staleTime: 0,
    refetchInterval: (query) => (query.state.data?.jobs.some((job) => job.running) ? 2000 : false),
  });
  const services = useQuery({ queryKey: ['admin-tools', 'services'], queryFn: () => apiGet<Services>(`${ADDRESS}/services`), staleTime: 0 }).data;
  const [busy, setBusy] = useState<string | null>(null);
  const [said, setSaid] = useState<{ at: string; ok: boolean; text: string } | null>(null);

  const layout = { title: t('Tools'), icon: Wrench, back: { href: '/admin', label: t('Admin') } } as const;
  if (error && !data && !busy) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the tools.')}
      onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  /** Runs one button and says beside it what came of it. */
  const act = async (at: string, work: () => Promise<string>) => {
    setBusy(at);
    setSaid(null);
    try {
      setSaid({ at, ok: true, text: await work() });
    } catch (reason) {
      setSaid({ at, ok: false, text: reason instanceof ApiError ? reason.message : t('That did not work. Check the log.') });
    } finally { setBusy(null); }
  };
  const note = (at: string) => <p role="status" className={said?.at === at && !said.ok ? styles.bad : styles.note}>{said?.at === at ? said.text : ''}</p>;

  const run = (job: Job, cancel: boolean) => {
    if (!cancel && !window.confirm(`${JOBS[job.key].asks}\n\n${t('On a large library this can take hours.')}`)) return;
    void act(job.key, async () => {
      client.setQueryData(['admin-tools'], await apiPost<Tools>(`${ADDRESS}/${job.key}`, { cancel }));
      return cancel ? t('Stopping…') : '';
    });
  };
  /** The classic page's addresses answer with a sentence. */
  const classic = (at: string, address: string, body: unknown = {}) => act(at, async () => {
    const answer = await apiPost<{ text?: string; message?: string; success?: boolean }>(address, body);
    if (answer.success === false) throw new ApiError(500, answer.message ?? '');
    return answer.text ?? answer.message ?? '';
  });
  const restart = () => {
    if (!window.confirm(t('Restart the server? Everyone has to wait for about a minute.'))) return;
    void act('server', async () => {
      await apiPost('/shutdown', { parameter: 0 });
      setSaid({ at: 'server', ok: true, text: t('The server is restarting…') });
      if (!await serverIsBack(ADDRESS)) throw new ApiError(504, t('The server has not come back yet. Check its log.'));
      void client.invalidateQueries();
      return t('The server is back.');
    });
  };
  const stop = () => {
    if (window.confirm(t('Shut the server down? Nobody can use it until you start it again where it is installed.'))) {
      void classic('server', '/shutdown', { parameter: 1 });
    }
  };

  const JOBS: Record<string, { title: string; about: ReactNode; asks: string }> = {
    convert: {
      title: t('Convert the library to {format}', { format: data.format }),
      about: <>{t('Adds {format} to every book that does not have it yet.', { format: data.format })}{' '}
        <Link href="/admin/automation#auto_convert_target_format">{t('Choose another format')}</Link></>,
      asks: t('Add {format} to every book that does not have it? The files you have now stay.', { format: data.format }),
    },
    repair: {
      title: t('Repair EPUB files'),
      about: t('Fixes faults that make a Kindle refuse a book or show it wrong.'),
      asks: data.keeps_repaired
        ? t('Repair the EPUB files of every book? Files with a fault are rewritten. A copy of each one is kept first.')
        : t('Repair the EPUB files of every book? Files with a fault are rewritten, and no copy is kept: backups of repaired files are off.'),
    },
    embed: {
      title: t('Write covers and details into the files'),
      about: t('Puts the cover, title, author and the rest, as you see them here, into the files of every book.'),
      asks: t('Write covers and details into every EPUB, KEPUB and AZW3 file? The files are rewritten, and no copy is kept.'),
    },
  };
  const down = [
    services?.import === false && t('The import is not running: new files in the import folder stay there.'),
    services?.metadata === false && t('Changes to a book are not written into its files: the service for it is not running.'),
  ].filter((text): text is string => !!text);

  return (
    <PageLayout {...layout}>
      <section className={styles.section} aria-labelledby="tools-library">
        <h2 id="tools-library">{t('The whole library')}</h2>
        {data.jobs.map((job) => {
          const { title, about } = JOBS[job.key];
          const counted = job.running && job.total > 0 && job.current <= job.total;
          return (
            <article key={job.key} className={styles.tool} aria-labelledby={`tool-${job.key}`}>
              <div className={styles.what}>
                <h3 id={`tool-${job.key}`}>{title}</h3>
                <p>{about}</p>
              </div>
              {job.running
                ? <Button variant="ghost" size="sm" disabled={busy === job.key} onClick={() => run(job, true)}>
                  <Square size={14} aria-hidden="true" focusable={false} /> {t('Stop')}</Button>
                : <Button variant="ghost" size="sm" disabled={busy === job.key} onClick={() => run(job, false)}>
                  <Play size={14} aria-hidden="true" focusable={false} /> {t('Start')}</Button>}
              {job.running && <div className={styles.progress}>
                <progress aria-label={title} {...(counted ? { value: job.current, max: job.total } : {})} />
                <span>{counted ? t('{n} of {total} books', { n: job.current, total: job.total }) : t('Running…')}</span>
              </div>}
              {note(job.key)}
              {job.log && <details className={styles.log}>
                <summary>{job.running || !job.at ? t('What it is doing')
                  : t('Last run: {date}', { date: new Date(job.at).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' }) })}</summary>
                {/* The newest lines are the last ones: start there. */}
                <pre tabIndex={0} ref={(box) => { if (box) box.scrollTop = box.scrollHeight; }}>{job.log}</pre>
              </details>}
            </article>
          );
        })}
        <Tool title={t('Make the cover thumbnails again')} about={t('For covers that look blurred, or are not the ones you chose.')}
          note={note('thumbnails')} button={<Button variant="ghost" size="sm" disabled={busy === 'thumbnails'}
            onClick={() => { void classic('thumbnails', '/ajax/updateThumbnails'); }}>
            <Play size={14} aria-hidden="true" focusable={false} /> {t('Start')}</Button>} />
        <Tool title={t('Restore missing covers')} about={t('Finds books that show no cover although the file is there.')}
          button={<Link className={styles.open} href="/admin#cover-flag-repair" aria-label={`${t('Open')}: ${t('Restore missing covers')}`}>{t('Open')}</Link>} />
        <Tool title={t('Find moved book files')} about={t('For books that do not open because their files are no longer where the library expects them.')}
          button={<Link className={styles.open} href="/admin#moved-files" aria-label={`${t('Open')}: ${t('Find moved book files')}`}>{t('Open')}</Link>} />
        {data.backup && <Tool title={t('Back up the details of every book')} about={t('Writes a metadata.opf next to each book, as Calibre does.')}
          note={note('backup')} button={<Button variant="ghost" size="sm" disabled={busy === 'backup'}
            onClick={() => { void classic('backup', '/metadata_backup'); }}>
            <Play size={14} aria-hidden="true" focusable={false} /> {t('Start')}</Button>} />}
        {data.hardcover && <Tool title={t('Find books on Hardcover')} about={<>{t('Looks up the Hardcover ID of books that have none.')}{' '}
          <Link href="/admin/hardcover">{t('Check uncertain matches')}</Link></>}
          note={note('hardcover')} button={<Button variant="ghost" size="sm" disabled={busy === 'hardcover'}
            onClick={() => { void classic('hardcover', '/hardcover_auto_fetch'); }}>
            <Play size={14} aria-hidden="true" focusable={false} /> {t('Start')}</Button>} />}
      </section>

      <section className={styles.section} aria-labelledby="tools-server">
        <h2 id="tools-server">{t('The server')}</h2>
        {services?.import != null && <ul className={styles.health}>
          {down.length === 0
            ? <li><CircleCheck size={16} className={styles.good} aria-hidden="true" focusable={false} /> {t('The import and the service that updates book files are running.')}</li>
            : down.map((text) => <li key={text}><CircleAlert size={16} className={styles.bad} aria-hidden="true" focusable={false} /> {text}</li>)}
        </ul>}
        <div className={styles.buttons}>
          <Button variant="ghost" size="sm" disabled={busy === 'server'} onClick={() => { void classic('server', '/shutdown', { parameter: 2 }); }}>
            <Unplug size={15} aria-hidden="true" focusable={false} /> {t('Reconnect the library')}</Button>
          <Button variant="ghost" size="sm" disabled={busy === 'server'} onClick={restart}>
            <RotateCcw size={15} aria-hidden="true" focusable={false} /> {t('Restart')}</Button>
          <Button variant="ghost" size="sm" disabled={busy === 'server'} onClick={stop}>
            <Power size={15} aria-hidden="true" focusable={false} /> {t('Shut down')}</Button>
        </div>
        {note('server')}
        <p className={styles.note}>{t('Reconnect when the library was changed or replaced from outside and the change does not show here.')}</p>
      </section>

      <section className={styles.section} aria-labelledby="tools-report">
        <h2 id="tools-report">{t('Report a problem')}</h2>
        <ReproduceMode />
        <Tool title={t('Support pack')}
          about={t('It holds the log and the settings without passwords, names and addresses. Making it can take a minute.')}
          button={<a className={styles.open} href={apiUrl('/admin/debug/support-pack')} download
            aria-label={`${t('Download')}: ${t('Support pack')}`}>{t('Download')}</a>} />
      </section>
    </PageLayout>
  );
}

function Tool({ title, about, button, note }: { title: string; about: ReactNode; button: ReactNode; note?: ReactNode }) {
  return (
    <article className={styles.tool}>
      <div className={styles.what}><h3>{title}</h3><p>{about}</p></div>
      {button}
      {note}
    </article>
  );
}
