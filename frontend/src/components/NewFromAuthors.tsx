import { useState } from 'react';
import { BookOpen, Sparkles, X } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useAnnouncer } from '../lib/a11y/announcer';
import { apiGet, apiPost, resourceUrl } from '../lib/api';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import styles from './NewFromAuthors.module.css';

export interface NewBook { id: number; title: string; author: string; author_id: number; year: number; cover_url: string | null }
interface NewBooks { enabled: boolean; can_enable: boolean; looking: boolean; last_error: string | null; books: NewBook[] }

const PATH = '/api/v1/acquisition/new-from-authors';
const KEY = ['acquisition', 'new-from-authors'] as const;
const NOT_NOW = 'cwng-new-from-authors-not-now';

function Cover({ url }: { url: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className={styles.cover} aria-hidden="true">
      {url && !failed ? <img src={resourceUrl(url)} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} />
        : <BookOpen size={24} focusable={false} />}
    </span>
  );
}

/** Recent and coming books by authors the library already has (discussion 3423).
 *  Pressing one looks for it in the connected book sources. */
export function NewFromAuthors({ onPick }: { onPick: (book: NewBook) => void }) {
  const t = useT();
  const announce = useAnnouncer();
  const client = useQueryClient();
  const [notNow, setNotNow] = useState(() => localStorage.getItem(NOT_NOW) === '1');
  const { data } = useQuery({
    queryKey: KEY, queryFn: () => apiGet<NewBooks>(PATH), retry: false,
    refetchInterval: (query) => query.state.data?.looking ? 15_000 : false,
  });
  const turn = useMutation({
    mutationFn: (enabled: boolean) => apiPost(PATH, { enabled }),
    onSuccess: (_answer, enabled) => {
      announce(enabled ? t('Turned on.') : t('Turned off.'));
      void client.invalidateQueries({ queryKey: KEY });
    },
    onError: () => announce(t('Could not save.'), { assertive: true }),
  });
  if (!data) return null;

  if (!data.enabled) {
    if (!data.can_enable || notNow) return null;
    return (
      <section className={styles.offer} aria-labelledby="new-from-authors">
        <div>
          <h2 id="new-from-authors" className={styles.title}><Sparkles size={16} aria-hidden="true" focusable={false} /> {t('See new books by authors in your library')}</h2>
          <p className={styles.hint}>{t('Once a week, this server asks openlibrary.org what is new. It sends the names of your authors and nothing else. Everyone who can use this page sees the result.')}</p>
          <Button type="button" size="sm" disabled={turn.isPending} onClick={() => turn.mutate(true)}>{t('Turn on')}</Button>
        </div>
        <button type="button" className={styles.close} aria-label={t('Not now')} title={t('Not now')}
          onClick={() => { localStorage.setItem(NOT_NOW, '1'); setNotNow(true); }}>
          <X size={16} aria-hidden="true" focusable={false} />
        </button>
      </section>
    );
  }

  // Only an admin can do something about an empty one.
  if (!data.books.length && !data.can_enable) return null;
  return (
    <section className={styles.section} aria-labelledby="new-from-authors">
      <div className={styles.head}>
        <h2 id="new-from-authors" className={styles.title}><Sparkles size={16} aria-hidden="true" focusable={false} /> {t('New by authors in your library')}</h2>
        {data.can_enable && (
          <button type="button" className={styles.off} disabled={turn.isPending} onClick={() => turn.mutate(false)}
            aria-label={t('Turn off new books by authors in your library')}>{t('Turn off')}</button>
        )}
      </div>
      {!data.books.length && (
        <p className={styles.hint} role="status">{data.looking ? t('Looking for new books. This takes a few minutes.')
          : data.last_error ? t("Open Library couldn't be reached. It will be tried again tomorrow.") : t('Nothing new right now.')}</p>
      )}
      {data.books.length > 0 && (
        <ul className={styles.strip} role="list">
          {data.books.map((book) => (
            <li key={book.id}>
              <button type="button" className={styles.book} onClick={() => onPick(book)}
                aria-label={t('Find {title} by {author}', { title: book.title, author: book.author })}>
                <Cover url={book.cover_url} />
                <span className={styles.name}>{book.title}</span>
                <span className={styles.meta}>{book.author}</span>
                <span className={styles.meta}>{book.year}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
