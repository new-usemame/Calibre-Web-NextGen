import { useState, type ReactNode } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { BarChart3, Download } from 'lucide-react';
import { Link } from 'wouter';
import { BookCover } from '../components/BookCover';
import { ColumnChart, type Columns } from '../components/ColumnChart';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiUrl } from '../lib/api';
import { useT } from '../lib/i18n';
import styles from './AdminStatistics.module.css';

type Period = 'week' | 'month' | 'year' | 'all';
type Work = 'imported' | 'converted' | 'repaired' | 'written';
interface Person { id: number | null; name: string; last: string | null; events: Record<string, number> }
interface Statistics {
  accounts: { id: number; name: string }[];
  events: Record<string, number>;
  used: Columns;
  books: { id: number | null; title: string; cover_url: string | null; people: number; opened: number; downloads: number; sent: number }[];
  people: Person[];
  /** Only when no person is chosen. */
  library?: { books: number; formats: [string, number][]; added: Columns };
  server?: { key: Work; times: number; latest: { at: string | null; about: string[] }[] }[];
  failed?: { times: number; latest: { name: string; address: string; times: number; last: string | null }[] };
}

const language = () => document.documentElement.lang || undefined;
const number = (count: number) => count.toLocaleString(language());
const when = (moment: string | null) => moment
  ? new Date(moment).toLocaleString(language(), { dateStyle: 'medium', timeStyle: 'short' }) : '';
const total = (columns: Columns) => columns.points.reduce((sum, [, count]) => sum + count, 0);

/** What someone did, without the things they didn't do. */
function Counts({ of }: { of: [string, number | undefined][] }) {
  return <p className={styles.counts}>{of.filter(([, count]) => count).map(([label, count]) => (
    <span key={label}>{label}: <b>{number(count!)}</b></span>))}</p>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className={styles.section}><h2>{title}</h2>{children}</section>;
}

/** Who uses the server and what it did (cps/api/admin_statistics.py). */
export function AdminStatistics() {
  const t = useT();
  const [period, setPeriod] = useState<Period>('month');
  const [person, setPerson] = useState('');
  const asked = new URLSearchParams({ period, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, ...(person && { user: person }) });
  const { data, error, isPlaceholderData, refetch } = useQuery({
    queryKey: ['admin-statistics', period, person], queryFn: () => apiGet<Statistics>(`/api/v1/admin/statistics?${asked}`),
    placeholderData: keepPreviousData, staleTime: 0,
  });

  const layout = { title: t('Statistics'), icon: BarChart3, back: { href: '/admin', label: t('Admin') } } as const;
  if (error) {
    return <PageLayout {...layout}><SectionError message={t('Could not load the statistics.')} onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const periods: [Period, string][] = [['week', t('Last 7 days')], ['month', t('Last 30 days')], ['year', t('Last 12 months')], ['all', t('All time')]];
  const work: Record<Work, string> = {
    imported: t('Files imported'), converted: t('Files converted'), repaired: t('EPUB files repaired'),
    written: t('Covers and details written into files'),
  };
  const { events, library, server, failed } = data;
  const figures: [string, number][] = [
    ...(library ? [[t('Active people'), data.people.length] as [string, number]] : []),
    [t('Books opened'), events.READ ?? 0], [t('Downloads'), events.DOWNLOAD ?? 0], [t('Sent to e-readers'), events.EMAIL ?? 0],
    [t('Searches'), events.SEARCH ?? 0], ...(library ? [[t('Books added'), total(library.added)] as [string, number]] : []),
  ];
  const most = library?.formats[0]?.[1] ?? 1;
  return (
    <PageLayout {...layout}>
      <div className={styles.filters}>
        <div className={styles.periods} role="group" aria-label={t('Period')}>
          {periods.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={key === period} onClick={() => setPeriod(key)}>{label}</button>
          ))}
        </div>
        <select aria-label={t('Person')} value={person} onChange={(event) => setPerson(event.target.value)}>
          <option value="">{t('Everyone')}</option>
          {data.accounts.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select>
        <a href={apiUrl(`/api/v1/admin/statistics/activity.csv?${asked}`)} download>
          <Download size={16} aria-hidden="true" /> {t('Save as a spreadsheet')}
        </a>
      </div>

      <div className={styles.all} aria-busy={isPlaceholderData}>
        <dl className={styles.figures}>
          {figures.map(([label, count]) => <div key={label}><dd>{number(count)}</dd><dt>{label}</dt></div>)}
        </dl>
        {total(data.used) > 0
          ? <ColumnChart title={t('Books opened, downloaded or sent')} data={data.used} />
          : <p className={styles.none}>{t('No books were opened, downloaded or sent in this time.')}</p>}

        <div className={styles.pair}>
          {data.books.length > 0 && <Section title={t('Most used books')}>
            <ol className={styles.rows}>{data.books.map((book, index) => (
              <li key={book.id ?? `gone-${index}`}>
                <div className={styles.cover}><BookCover coverUrl={book.cover_url} title={book.title} thumbnail /></div>
                <div>
                  {book.id ? <Link href={`/book/${book.id}`}>{book.title}</Link> : <span>{book.title}</span>}
                  <Counts of={[[t('People'), library && book.people], [t('Opened'), book.opened], [t('Downloads'), book.downloads], [t('Sent'), book.sent]]} />
                </div>
              </li>))}</ol>
          </Section>}
          {data.people.length > 0 && <Section title={t('People')}>
            <ul className={styles.rows}>{data.people.map((one) => (
              <li key={one.id ?? one.name}><div>
                {one.id ? <Link href={`/admin/users/${one.id}`}>{one.name}</Link> : <span>{one.name}</span>}
                <span className={styles.last}>{t('Last active: {date}', { date: when(one.last) })}</span>
                <Counts of={[[t('Opened'), one.events.READ], [t('Downloads'), one.events.DOWNLOAD], [t('Sent'), one.events.EMAIL],
                  [t('Searches'), one.events.SEARCH], [t('Kobo syncs'), one.events.KOBO_SYNC], [t('Visits from OPDS apps'), one.events.OPDS_ACCESS]]} />
              </div></li>))}</ul>
          </Section>}
        </div>

        {library && <Section title={t('Library')}>
          <div className={styles.pair}>
            <ColumnChart title={t('Books added')} data={library.added} />
            <div className={styles.formats}>
              <p>{library.books === 1 ? t('{count} book', { count: 1 }) : t('{count} books', { count: number(library.books) })}</p>
              <dl>{library.formats.map(([name, count]) => (
                <div key={name}><dt>{name}</dt><dd><i style={{ width: `${(count / most) * 100}%` }} />{number(count)}</dd></div>))}</dl>
            </div>
          </div>
        </Section>}

        {server && <Section title={t('What the server did')}>
          <div className={styles.work}>{server.map(({ key, times, latest }) => times === 0
            ? <p key={key}>{work[key]} <b>0</b></p>
            : <details key={key}>
              <summary>{work[key]} <b>{number(times)}</b></summary>
              {times > latest.length && <p>{t('The latest {count}:', { count: latest.length })}</p>}
              <ul>{latest.map(({ at, about }, index) => <li key={index}>{about.join(' · ')} <span>{when(at)}</span></li>)}</ul>
            </details>)}</div>
        </Section>}

        {failed && <Section title={t('Failed sign-ins')}>
          {failed.times === 0 ? <p className={styles.none}>{t('No failed sign-ins in this time.')}</p>
            : <ul className={styles.rows}>{failed.latest.map((one) => (
              <li key={`${one.name} ${one.address}`}><div>
                <span>{one.name || t('No name')}</span>
                <span className={styles.last}>{t('Last try: {date}', { date: when(one.last) })}</span>
                <p className={styles.counts}><span>{t('Tries')}: <b>{number(one.times)}</b></span><span>{t('IP address')}: <b>{one.address || '?'}</b></span></p>
              </div></li>))}</ul>}
        </Section>}
      </div>
    </PageLayout>
  );
}
