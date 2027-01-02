/* Requests for a book nobody has picked a file for yet (#1785, #3495). */
import { useId, useState, type ReactNode } from 'react';
import { Check, Send, X } from 'lucide-react';
import { Link } from 'wouter';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { askForBook, getBookWishes, getRequestedBooks, withdrawBookWish, type BookWish } from '../lib/acquisition';
import { isRowPending } from '../lib/acquisitionViewState';
import { useAnnouncer } from '../lib/a11y/announcer';
import { ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { useMe } from '../lib/queries';
import styles from '../pages/FindBooks.module.css';

export const WISHES = ['acquisition', 'wishes'];
export const REQUESTED_BOOKS = ['acquisition', 'admin', 'wishes'];

export function useBookWishes() {
  return useQuery({ queryKey: WISHES, queryFn: getBookWishes, refetchInterval: 60_000 });
}

/** The wish named in the address, when this account may pick a file for it. */
export function useWishToFill(id: string | null, canAcquire: boolean) {
  const { data: me } = useMe();
  const admin = !!me?.role.admin;
  const own = useQuery({ queryKey: WISHES, queryFn: getBookWishes, enabled: !!id && canAcquire });
  const all = useQuery({ queryKey: REQUESTED_BOOKS, queryFn: getRequestedBooks, enabled: !!id && admin });
  if (!id) return { wish: undefined, missing: false };
  const wish = [...(canAcquire ? own.data?.wishes ?? [] : []), ...(all.data?.wishes ?? [])]
    .find((row) => row.id === id && row.state === 'open');
  return { wish, missing: !wish && (!canAcquire || own.isFetched) && (!admin || all.isFetched) && (canAcquire || admin) };
}

export function useAskForBook(onAsked?: () => void) {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: askForBook,
    onSuccess: () => { void queryClient.invalidateQueries({ queryKey: WISHES }); announce(t('Requested')); onAsked?.(); },
    onError: (error) => announce(error instanceof ApiError && error.status === 409
      ? t('You have 100 open requests. Cancel one first.') : t('The request could not be made.'), { assertive: true, show: true }),
  });
}

export function Asked() {
  const t = useT();
  return (
    <p className={styles.asked}>
      <Check size={15} aria-hidden="true" focusable={false} /> {t('Requested')}{' '}
      <button type="button" onClick={() => {
        const list = document.getElementById('acquisition-activity');
        list?.scrollIntoView({ block: 'start' }); list?.focus({ preventScroll: true });
      }}>{t('See your requests')}</button>
    </p>
  );
}

/** Below the results of a search: ask for a book that isn't among them. */
export function AskForBook({ title, author = '', canAcquire, startOpen }: {
  title: string; author?: string; canAcquire: boolean; startOpen?: boolean;
}) {
  const t = useT();
  const id = useId();
  const [open, setOpen] = useState(!!startOpen);
  const [draft, setDraft] = useState({ title, author });
  const ask = useAskForBook();
  if (ask.isSuccess) return <div className={styles.ask}><Asked /></div>;
  return (
    <div className={styles.ask}>
      {!startOpen && <button type="button" className={styles.secondary} aria-expanded={open} onClick={() => setOpen(!open)}>
        {t('Not in the list?')}
      </button>}
      {open && <form onSubmit={(event) => { event.preventDefault(); ask.mutate({ title: draft.title.trim(), author: draft.author.trim() }); }}>
        <p className={styles.muted}>{canAcquire
          ? t('CWNG can look for this book every day. When a source has it, you see it under “Your requests”.')
          : t('Say which book you want. An administrator sees your request, and CWNG looks for the book every day.')}</p>
        <label className={styles.field} htmlFor={`${id}-title`}><span>{t('Title')}</span>
          <input id={`${id}-title`} required maxLength={512} value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} /></label>
        <label className={styles.field} htmlFor={`${id}-author`}><span>{t('Author')}</span>
          <input id={`${id}-author`} maxLength={512} value={draft.author} onChange={(e) => setDraft({ ...draft, author: e.target.value })} /></label>
        <button type="submit" className={styles.primary} disabled={!draft.title.trim() || ask.isPending}>
          <Send size={15} aria-hidden="true" focusable={false} /> {canAcquire ? t('Look for it every day') : t('Request this book')}
        </button>
      </form>}
    </div>
  );
}

const FEW = 6;

/** A whole author can be requested at once: what somebody can act on comes first, the rest unfolds. */
export function useFewRequests<T extends BookWish>(wishes: T[]): { shown: T[]; more: number; showAll: () => void } {
  const [all, setAll] = useState(false);
  const rank = (wish: T) => wish.state === 'open' ? (wish.found ? 0 : 2) : 1;
  const sorted = [...wishes].sort((a, b) => rank(a) - rank(b));
  const few = Math.max(FEW, sorted.filter((wish) => rank(wish) === 0).length);
  const fold = !all && sorted.length > few + 2;
  return { shown: fold ? sorted.slice(0, few) : sorted, more: fold ? sorted.length : 0, showAll: () => setAll(true) };
}

/** The rows of "Your requests" that have no file yet. */
export function WishRows({ wishes, canAcquire }: { wishes: BookWish[]; canAcquire: boolean }) {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const withdraw = useMutation({
    mutationFn: withdrawBookWish,
    onSuccess: () => announce(t('Request cancelled')),
    onError: () => announce(t('That request has already moved on and can no longer be stopped.'), { assertive: true, show: true }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: WISHES }),
  });
  const state = (wish: BookWish): { label: string; tone: string; detail?: ReactNode } => {
    if (wish.state === 'declined') return { label: t('Request rejected'), tone: 'muted' };
    if (wish.state === 'arrived') return { label: t('In your library'), tone: 'ok' };
    if (wish.found) return canAcquire ? { label: t('Found'), tone: 'ok' } : { label: t('Waiting for approval'), tone: 'muted' };
    if (wish.searched_at) return { label: t('Not found yet'), tone: 'muted', detail: t('CWNG looks again every day.') };
    return canAcquire ? { label: t('Looking for it'), tone: 'active' } : { label: t('Waiting for approval'), tone: 'muted' };
  };
  const { shown, more, showAll } = useFewRequests(wishes);
  return <>{shown.map((wish) => {
    const { label, tone, detail } = state(wish);
    return (
      <li key={wish.id} className={styles.job} data-state={wish.state}>
        <div className={styles.jobMain}>
          <p className={styles.jobTitle}>{wish.title}{wish.author && <span className={styles.jobAuthor}>{wish.author}</span>}</p>
          <p className={styles.jobMeta}>
            <span className={styles.pill} data-tone={tone}>{label}</span>
            {detail && <span className={styles.muted}>{detail}</span>}
          </p>
        </div>
        {wish.state === 'arrived' && wish.book_id && (
          <div className={styles.jobActions}>
            <Link href={`/book/${wish.book_id}`} className={styles.primaryLink}>{t('Open book')}</Link>
          </div>
        )}
        {wish.state === 'open' && (
          <div className={styles.jobActions}>
            {canAcquire && <Link href={`/find-books?wish=${wish.id}`} className={wish.found ? styles.primaryLink : styles.secondary}>
              {wish.found ? t('Choose a file') : t('Search now')}
            </Link>}
            <button type="button" className={styles.secondary} disabled={isRowPending(withdraw.isPending, withdraw.variables, wish.id)}
              onClick={() => withdraw.mutate(wish.id)}>
              <X size={14} aria-hidden="true" focusable={false} /><span>{t('Cancel')}</span>
            </button>
          </div>
        )}
      </li>
    );
  })}
  {more > 0 && <li><button type="button" className={styles.secondary} onClick={showAll}>{t('Show all {n}', { n: more })}</button></li>}</>;
}
