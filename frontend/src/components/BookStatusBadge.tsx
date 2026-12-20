import { BookOpen, BookX, Check, Pause } from 'lucide-react';
import type { Book } from '../lib/api';
import { useT } from '../lib/i18n';
import styles from './BookCard.module.css';

/** Read, Reading, On hold or Did not finish; nothing for an unread book. */
export function BookStatusBadge({ book }: { book: Book }) {
  const t = useT();
  if (book.read_status === 'did_not_finish' || book.read_status === 'on_hold') {
    const Icon = book.read_status === 'did_not_finish' ? BookX : Pause;
    const label = book.read_status === 'did_not_finish' ? t('Did not finish') : t('On hold');
    return (
      <span className={styles.readingBadge} role="img" aria-label={label}>
        <Icon size={13} strokeWidth={2.5} aria-hidden="true" focusable={false} />
        <span className={styles.badgeLabel}>{label}</span>
      </span>
    );
  }
  if (book.in_progress) {
    return (
      <span className={styles.readingBadge} role="img" aria-label={t('Reading')} data-testid="reading-badge">
        <BookOpen size={13} strokeWidth={2.5} aria-hidden="true" focusable={false} />
        <span className={styles.badgeLabel}>{t('Reading')}</span>
      </span>
    );
  }
  if (book.read) {
    return (
      <span className={styles.readBadge} role="img" aria-label={t('Read')} data-testid="read-badge">
        <Check size={13} strokeWidth={3} aria-hidden="true" focusable={false} />
        <span className={styles.badgeLabel}>{t('Read')}</span>
      </span>
    );
  }
  return null;
}
