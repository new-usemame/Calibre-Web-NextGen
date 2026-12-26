import { Link } from 'wouter';
import { PageLayout } from '../components/PageLayout';
import { EmptyState } from '../components/EmptyState';
import { useAnnouncer } from '../lib/a11y/announcer';
import { resourceUrl } from '../lib/api';
import { formatAuthors } from '../lib/authors';
import { useOffline } from '../lib/connection';
import { useT } from '../lib/i18n';
import { canKeepBooks, removeBook, useKeptBooks } from '../lib/keptBooks';
import { PAGE_ICONS } from '../lib/pageIcons';
import { formatBytes } from '../lib/formatBytes';
import styles from './KeptBooks.module.css';

/** The books on this device. Without a connection this is all of the library there is. */
export function KeptBooks() {
  const t = useT();
  const announce = useAnnouncer();
  const offline = useOffline();
  const books = useKeptBooks();
  const size = books.reduce((sum, book) => sum + book.size, 0);
  return (
    <PageLayout width="text" title={t('Books on this device')} icon={PAGE_ICONS.keptBooks} count={books.length || undefined}
      hint={offline
        ? t("Your library can't be reached right now. You can read these, and your place is saved to your account once it can.")
        : t('You can read these in this browser without a connection. Signing out removes them.')}>
      {books.length === 0 ? (
        <EmptyState message={canKeepBooks()
          ? t('Nothing here yet. Open a book and choose “Keep on this device” under Files.')
          : t('Browsers only allow this when the library has an https address.')} />
      ) : (
        <ul className={styles.list}>
          {books.map((book) => (
            <li key={book.id} className={styles.row}>
              <Link href={`/read/${book.id}`} className={styles.book}>
                <img src={resourceUrl(`/cover/${book.id}/sm`)} alt="" className={styles.cover} />
                <span className={styles.what}>
                  <span className={styles.name}>{book.title}</span>
                  <span className={styles.meta}>{formatAuthors(book.authors)}</span>
                </span>
              </Link>
              <button type="button" className={styles.remove}
                aria-label={t('Remove {title} from this device', { title: book.title })}
                onClick={() => {
                  void removeBook(book.id).then(() => announce(t('Removed from this device.')));
                  document.getElementById('main')?.focus();
                }}>{t('Remove')}</button>
            </li>
          ))}
        </ul>
      )}
      {size > 0 && <p className={styles.note}>{t('{size} in all', { size: formatBytes(size) })}</p>}
    </PageLayout>
  );
}
