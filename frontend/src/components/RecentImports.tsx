import { Link } from 'wouter';
import { CheckCircle2, Info } from 'lucide-react';
import { useIngestResults, useMe } from '../lib/queries';
import { useI18n } from '../lib/i18n';
import { browserLocale } from '../lib/locale';
import styles from './RecentImports.module.css';

/** What became of each uploaded or dropped file. Without this, a file the
 *  library turned away simply disappeared (#2802). */
export function RecentImports() {
  const { t, locale } = useI18n();
  const isAdmin = !!useMe().data?.role?.admin;
  const { data } = useIngestResults();
  const items = data?.items ?? [];
  // Someone who has never uploaded anything has no use for an empty list.
  if (!data || (items.length === 0 && !isAdmin)) return null;

  const when = (iso: string) => {
    const date = new Date(iso);
    return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(browserLocale(locale), {
      dateStyle: 'medium', timeStyle: 'short',
    });
  };

  return (
    <section className={styles.section} aria-labelledby="recent-imports">
      <h2 id="recent-imports" className={styles.title}>{t('Recent imports')}</h2>
      {items.length === 0 ? (
        <p className={styles.empty}>{t('Files that are uploaded or put in the ingest folder will be listed here.')}</p>
      ) : (
        <ul className={styles.list}>
          {items.map((item) => (
            <li key={item.id} className={styles.item}>
              <span className={item.added ? styles.added : styles.notAdded}>
                {item.added
                  ? <CheckCircle2 size={18} aria-hidden="true" focusable={false} />
                  : <Info size={18} aria-hidden="true" focusable={false} />}
              </span>
              <div className={styles.text}>
                <p className={styles.filename}>{item.filename}</p>
                <p className={styles.message}>
                  {item.message}
                  {item.book && <>{' '}<Link href={`/book/${item.book.id}`}>{item.book.title}</Link></>}
                </p>
                {item.saved_to && (
                  <p className={styles.extra}>{t('Copy:')} <code>{item.saved_to}</code></p>
                )}
                {item.detail && <p className={styles.extra}>{item.detail}</p>}
              </div>
              <time className={styles.time} dateTime={item.time}>{when(item.time)}</time>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
