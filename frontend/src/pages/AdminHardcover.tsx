import { useState } from 'react';
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, ExternalLink, Link2, Search } from 'lucide-react';
import { Link } from 'wouter';
import { BookCover } from '../components/BookCover';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { Pager } from '../components/Pager';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiPost, ApiError } from '../lib/api';
import { formatAuthors } from '../lib/authors';
import { useT } from '../lib/i18n';
import styles from './AdminHardcover.module.css';

interface Candidate {
  id: string; title: string; authors: string[]; series: string; series_index: string;
  publisher: string; year: string; cover: string | null; url: string | null;
}
interface Match { id: number; candidates: Candidate[]; book: { id: number; title: string; authors: string[]; cover: string | null } }
interface Matches { matches: Match[]; waiting: number; ready: boolean }
type Kind = 'pending' | 'rejected' | 'skipped' | 'unmatched';
interface Missing { books: { id: number; title: string; authors: string; status: Kind }[]; total: number; counts: Record<Kind, number>; page: number; pages: number }

const ADDRESS = '/api/v1/admin/hardcover';

/** Which book on Hardcover is which of ours (cps/api/admin_hardcover.py). */
export function AdminHardcover() {
  const t = useT();
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey: ['admin-hardcover'], queryFn: () => apiGet<Matches>(ADDRESS), staleTime: 0 });
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string; undo?: number } | null>(null);

  const layout = { title: t('Books on Hardcover'), icon: Link2, back: { href: '/admin/tools', label: t('Tools') } } as const;
  if (error && !data) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the matches.')}
      onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const act = async (work: () => Promise<{ text: string; undo?: number }>) => {
    setBusy(true);
    setSaid(null);
    try {
      setSaid({ ok: true, ...await work() });
      void client.invalidateQueries({ queryKey: ['admin-hardcover-missing'] });
    } catch (reason) {
      setSaid({ ok: false, text: reason instanceof ApiError ? reason.message : t('That did not work. Try again.') });
    } finally { setBusy(false); }
  };
  const settle = (match: number, body: { take?: string | null; undo?: boolean }, text: string, undo?: number) => act(async () => {
    const at = data.matches.findIndex((one) => one.id === match);
    client.setQueryData(['admin-hardcover'], await apiPost<Matches>(`${ADDRESS}/matches/${match}`, body));
    // The card is gone: go on with the one that took its place.
    window.setTimeout(() => {
      const cards = document.querySelectorAll<HTMLElement>('#hardcover-matches article');
      (cards[Math.max(0, Math.min(at, cards.length - 1))] ?? document.getElementById('hardcover-choose'))?.focus();
    });
    return { text, undo };
  });

  return (
    <PageLayout {...layout}>
      <p role="status" className={said?.text ? (said.ok ? styles.good : styles.bad) : styles.empty}>
        {said?.text}{said?.undo !== undefined && <>{' '}
          <button type="button" disabled={busy} onClick={() => { void settle(said.undo!, { undo: true }, ''); }}>{t('Undo')}</button></>}
      </p>
      {!data.ready && <p className={styles.warning}>{t('Hardcover is switched off, or there is no key for it yet.')}{' '}
        <Link href="/admin/server#config_hardcover_token">{t('Basic settings')}</Link></p>}

      <section id="hardcover-matches" className={styles.section} aria-labelledby="hardcover-choose">
        <h2 id="hardcover-choose" tabIndex={-1}>{t('Is it the same book?')}</h2>
        {data.waiting === 0
          ? <p className={styles.about}>{t('There is nothing to check right now.')}</p>
          : <p className={styles.about}>{t('The search was not sure about these. Choose the right one, so that your progress and highlights reach it.')}</p>}
        {data.matches.map((match) => (
          <article key={match.id} tabIndex={-1} className={styles.match} aria-labelledby={`match-${match.id}`}>
            <div className={styles.ours}>
              <div className={styles.cover}><BookCover coverUrl={match.book.cover} title={match.book.title} thumbnail /></div>
              <div>
                <h3 id={`match-${match.id}`}><Link href={`/book/${match.book.id}`}>{match.book.title}</Link></h3>
                <p>{formatAuthors(match.book.authors)}</p>
              </div>
            </div>
            <ul>
              {match.candidates.map((found) => (
                <li key={found.id}>
                  <div className={styles.cover}>{found.cover && <img src={found.cover} alt="" loading="lazy" referrerPolicy="no-referrer" />}</div>
                  <div className={styles.found}>
                    <strong>{found.title}</strong>
                    <span>{formatAuthors(found.authors)}</span>
                    {found.series && <span>{found.series}{found.series_index && ` #${found.series_index}`}</span>}
                    {(found.publisher || found.year) && <span>{[found.publisher, found.year].filter(Boolean).join(', ')}</span>}
                    {found.url && <a href={found.url} target="_blank" rel="noreferrer">{t('See it on Hardcover')}
                      <ExternalLink size={13} aria-hidden="true" focusable={false} /></a>}
                    <Button variant="ghost" size="sm" disabled={busy} aria-label={t('This one: {title}', { title: found.title })}
                      onClick={() => { void settle(match.id, { take: found.id }, t('{title} is linked to Hardcover.', { title: match.book.title })); }}>
                      <Check size={14} aria-hidden="true" focusable={false} /> {t('This one')}</Button>
                  </div>
                </li>
              ))}
            </ul>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => {
              void settle(match.id, { take: null }, t('{title} will not be looked up again.', { title: match.book.title }), match.id);
            }}>{t('None of these')}</Button>
          </article>
        ))}
        {data.waiting > data.matches.length && <p className={styles.about}>{t('{count} more after these.', { count: data.waiting - data.matches.length })}</p>}
      </section>

      <WithoutId ready={data.ready} busy={busy} act={act} />
    </PageLayout>
  );
}

function WithoutId({ ready, busy, act }: { ready: boolean; busy: boolean; act: (work: () => Promise<{ text: string }>) => Promise<void> }) {
  const t = useT();
  const [kind, setKind] = useState<'all' | Kind>('all');
  const [page, setPage] = useState(1);
  const { data, isFetching } = useQuery({
    queryKey: ['admin-hardcover-missing', kind, page], placeholderData: keepPreviousData, staleTime: 0,
    queryFn: () => apiGet<Missing>(`${ADDRESS}/missing?kind=${kind}&page=${page}`),
  });
  if (!data) return null;
  const KINDS: Record<Kind, string> = {
    unmatched: t('Not matched yet'), pending: t('Waiting for review'), skipped: t('Skipped'), rejected: t('Rejected'),
  };
  return (
    <section className={styles.section} aria-labelledby="hardcover-missing">
      <h2 id="hardcover-missing">{t('Books without a Hardcover ID ({count})', { count: data.total })}</h2>
      <p className={styles.about}>{t('Progress, read status and highlights of these books do not reach Hardcover.')}</p>
      {data.total > 0 && <>
        <div className={styles.bar}>
          <label>{t('Show')}{' '}
            <select value={kind} onChange={(event) => { setKind(event.target.value as 'all' | Kind); setPage(1); }}>
              <option value="all">{t('All')} ({data.total})</option>
              {(Object.keys(KINDS) as Kind[]).map((key) => <option key={key} value={key}>{KINDS[key]} ({data.counts[key]})</option>)}
            </select>
          </label>
          <Button variant="ghost" size="sm" disabled={busy || !ready} onClick={() => {
            void act(async () => { await apiPost(`${ADDRESS}/search`, {}); return { text: t('The search has started. Look under Tasks for how far it is.') }; });
          }}><Search size={14} aria-hidden="true" focusable={false} /> {t('Look them all up again')}</Button>
        </div>
        <ul className={styles.books}>
          {data.books.map((book) => (
            <li key={book.id}>
              <div><Link href={`/book/${book.id}`}>{book.title}</Link><span>{book.authors}</span></div>
              <span className={styles.kind}>{KINDS[book.status]}</span>
              {book.status === 'rejected'
                ? <Button variant="ghost" size="sm" disabled={busy} aria-label={t('Allow again: {title}', { title: book.title })} onClick={() => {
                  void act(async () => { await apiPost(`${ADDRESS}/search`, { book: book.id }); return { text: t('{title} takes part in the next search.', { title: book.title }) }; });
                }}>{t('Allow again')}</Button>
                : <Link href={`/book/${book.id}/edit`} aria-label={t('Look up by hand: {title}', { title: book.title })}>{t('Look up by hand')}</Link>}
            </li>
          ))}
        </ul>
        {data.books.length === 0 && <p className={styles.about}>{t('No books here.')}</p>}
        <Pager page={data.page} pages={data.pages} busy={isFetching} onPage={setPage} />
      </>}
    </section>
  );
}
