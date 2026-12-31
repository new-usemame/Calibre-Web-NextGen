import { Link } from 'wouter';
import { BookOpen, Trash2 } from 'lucide-react';
import { useT } from '../lib/i18n';
import styles from './HighlightActions.module.css';

/** What a single highlight offers, the same on the Highlights page and a book's own (#628).
 *  On a phone "Open in book" is its icon alone. */
export function HighlightActions({ href, name, busy, onDelete }: {
  /** Where the highlight opens in the reader, when it can. */
  href?: string | null;
  /** The highlight's own words, to tell the buttons apart. */
  name: string;
  busy?: boolean;
  onDelete: () => void;
}) {
  const t = useT();
  return (
    <span className={styles.actions}>
      {href && (
        <Link className={styles.open} href={href} title={t('Open in book')} aria-label={`${t('Open in book')}: ${name}`}>
          <BookOpen size={16} aria-hidden="true" focusable={false} /><span>{t('Open in book')}</span>
        </Link>
      )}
      <button type="button" className={styles.trash} disabled={busy} title={t('Delete')}
        aria-label={t('Delete: {text}', { text: name })} onClick={onDelete}>
        <Trash2 size={16} aria-hidden="true" focusable={false} />
      </button>
    </span>
  );
}
