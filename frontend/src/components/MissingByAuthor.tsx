import { useState } from 'react';
import { BookOpen, Check, Send } from 'lucide-react';
import { Link } from 'wouter';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { askForBooks, getMissingByAuthor, missingCoverUrl, type MissingBook } from '../lib/acquisition';
import { useAnnouncer } from '../lib/a11y/announcer';
import { ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import { WISHES } from './BookWishes';
import { Spinner } from './Spinner';
import styles from './MissingByAuthor.module.css';

function Cover({ id }: { id: number | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className={styles.cover} aria-hidden="true">
      {id && !failed ? <img src={missingCoverUrl(id)} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
        : <BookOpen size={24} focusable={false} />}
    </span>
  );
}

/** Books by this author that the library doesn't have (#3495). Asked for only when somebody wants to know. */
export function MissingByAuthor({ authorId }: { authorId: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const client = useQueryClient();
  const key = ['acquisition', 'missing', authorId];
  const [open, setOpen] = useState(() => client.getQueryData(key) !== undefined);
  const list = useQuery({ queryKey: key, queryFn: () => getMissingByAuthor(authorId), enabled: open, retry: false, staleTime: 600_000 });
  const ask = useMutation({
    mutationFn: (books: MissingBook[]) => askForBooks(books.map(({ title }) => ({ title, author: list.data!.author }))),
    onSuccess: (_wishes, books) => {
      const asked = new Set(books.map((book) => book.work));
      client.setQueryData(key, (old: typeof list.data) => old && ({ ...old,
        books: old.books.map((book) => asked.has(book.work) ? { ...book, requested: true } : book) }));
      void client.invalidateQueries({ queryKey: WISHES });
      announce(t('Requested'));
    },
    onError: (error) => announce(error instanceof ApiError && error.status === 409
      ? t('You have 100 open requests. Cancel one first.') : t('The request could not be made.'), { assertive: true, show: true }),
  });
  const books = list.data?.books ?? [];
  const left = books.filter((book) => !book.requested);
  return (
    <section className={styles.section} aria-labelledby="missing-by-author">
      <div className={styles.head}>
        <h2 id="missing-by-author">{t('Not in your library')}</h2>
        {left.length > 1 && <Button type="button" size="sm" variant="ghost" disabled={ask.isPending} onClick={() => ask.mutate(left)}>
          {t('Request all {count}', { count: left.length })}</Button>}
      </div>
      {!open ? (
        <>
          <p className={styles.hint}>{t('Open Library knows what else this author has written. Only the author’s name is sent there.')}</p>
          <Button type="button" size="sm" onClick={() => setOpen(true)}>{t('Show missing books')}</Button>
        </>
      ) : list.isLoading ? <p className={styles.loading} role="status"><Spinner size={16} /> {t('Asking Open Library…')}</p>
        : list.isError ? (
          <div role="alert"><p className={styles.hint}>{t('Open Library didn’t answer.')}</p>
            <Button type="button" size="sm" disabled={list.isFetching} onClick={() => void list.refetch()}>{t('Try again')}</Button></div>
        ) : !books.length ? <p className={styles.hint} role="status">{t('You have every book Open Library lists.')}</p> : (
          <>
            <p className={styles.hint}>{t('CWNG looks for requested books every day.')}{' '}
              {books.length > left.length && <Link href="/find-books#acquisition-activity">{t('See your requests')}</Link>}</p>
            <ul className={styles.grid} role="list">
              {books.map((book) => (
                <li key={book.work}>
                  <Cover id={book.cover_id} />
                  <span className={styles.name}>{book.title}</span>
                  <span className={styles.year}>{book.year}</span>
                  {book.requested ? <span className={styles.asked}><Check size={14} aria-hidden="true" focusable={false} /> {t('Requested')}</span>
                    : <Button type="button" size="sm" variant="ghost" disabled={ask.isPending} onClick={() => ask.mutate([book])}
                      aria-label={t('Request {title}', { title: book.title })}><Send size={14} aria-hidden="true" focusable={false} /> {t('Request')}</Button>}
                </li>
              ))}
            </ul>
          </>
        )}
    </section>
  );
}
