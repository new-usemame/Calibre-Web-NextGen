import { Bookmark, BookCheck, BookOpen, BookX, Pause, Pencil } from 'lucide-react';
import type { ReadingStatus } from '../lib/api';
import type { useSetReadingStatus } from '../lib/queries';
import { useT } from '../lib/i18n';
import styles from './ReadingStatusPill.module.css';

const ICONS = { unread: Bookmark, finished: BookCheck, in_progress: BookOpen, did_not_finish: BookX, on_hold: Pause };

interface Props {
  book: { read?: boolean; in_progress?: boolean; read_status?: ReadingStatus | null; kosync_progress?: number | null; web_progress?: number | null };
  /** Without it the pill only tells the status, and an unread book shows none. */
  change?: ReturnType<typeof useSetReadingStatus>;
}

/** The book's reading status in one pill. The select lies unseen over it, so a tap opens the device's own list (#3410). */
export function ReadingStatusPill({ book, change }: Props) {
  const t = useT();
  const status = book.read_status ?? (book.read ? 'finished' : book.in_progress ? 'in_progress' : 'unread');
  const labels: Record<ReadingStatus, string> = {
    unread: t('Unread'), finished: t('Finished'), in_progress: t('Currently reading'),
    did_not_finish: t('Did not finish'), on_hold: t('On hold'),
  };
  if (!change && status === 'unread') return null;
  // How far the reader is, or stopped: on a synced e-reader, else in the browser.
  const percent = status === 'unread' || status === 'finished' ? null : book.kosync_progress ?? book.web_progress;
  const Icon = ICONS[status];
  const pill = (
    <span className={styles.pill} data-status={status} data-testid="book-status-pill" aria-hidden={change ? true : undefined}>
      <Icon size={15} aria-hidden="true" focusable={false} />
      {labels[status]}
      {percent != null && ` · ${Math.round(percent)}%`}
      {change && <Pencil size={13} className={styles.edit} aria-hidden="true" focusable={false} />}
    </span>
  );
  if (!change) return <p className={styles.plain}>{pill}</p>;
  const keepsPlace = status === 'did_not_finish' || status === 'on_hold';
  return (
    <div className={styles.wrap}>
      <div className={styles.control}>
        {pill}
        <select id="reading-status" value={status} disabled={change.isPending} title={t('Reading status')}
          aria-label={t('Reading status')} aria-invalid={change.isError || undefined}
          aria-describedby={`reading-status-help${change.isError ? ' reading-status-error' : ''}`}
          onChange={(event) => change.mutate(event.target.value as ReadingStatus)}>
          {(Object.keys(labels) as ReadingStatus[]).map((id) => <option key={id} value={id}>{labels[id]}</option>)}
        </select>
      </div>
      <p id="reading-status-help" className={change.isSuccess && keepsPlace ? styles.note : 'sr-only'}>
        {t('Did not finish and On hold keep your reading position.')}
      </p>
      <p role="status" className={change.isPending ? styles.note : 'sr-only'}>
        {change.isPending ? t('Saving…') : change.isSuccess ? t('Reading status updated') : ''}
      </p>
      {change.isError && <p id="reading-status-error" role="alert" className={styles.error}>{t('Could not update reading status. Please try again.')}</p>}
    </div>
  );
}
