import { Link } from 'wouter';
import { relativeWhen } from '../lib/relativeTime';
import { useT } from '../lib/i18n';
import { BookCover } from './BookCover';
import styles from './DeviceBook.module.css';

/** A book and how far a device has read in it. */
export function DeviceBook({ book, note, openAt }: {
  book: { book_id: number; title: string | null; cover_url?: string | null; progress_percent: number | null; read_at: string | null };
  note?: string;
  /** The reader, opened at this device's place. */
  openAt?: string;
}) {
  const t = useT();
  const percent = book.progress_percent == null ? null : Math.min(100, Math.max(0, book.progress_percent));
  const title = book.title || t('Book {id}', { id: book.book_id });
  return (
    <div className={styles.book}>
      <Link href={`/book/${book.book_id}`} className={styles.cover} tabIndex={-1} aria-hidden="true">
        <BookCover coverUrl={book.cover_url} title={title} thumbnail />
      </Link>
      <div className={styles.what}>
        <Link href={`/book/${book.book_id}`} className={styles.title}>{title}</Link>
        {percent !== null && <span className={styles.track} aria-hidden="true"><span style={{ width: `${percent}%` }} /></span>}
        <p className={styles.meta}>
          <span>{percent === null ? t('Position recorded') : t('{percent}% read', { percent: Math.round(percent) })}</span>
          {book.read_at && <span>{relativeWhen(book.read_at)}</span>}
          {note && <span>{note}</span>}
        </p>
      </div>
      {openAt && <Link href={openAt} className={styles.open}>{t('Continue reading')}</Link>}
    </div>
  );
}
