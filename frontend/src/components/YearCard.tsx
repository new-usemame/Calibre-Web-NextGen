import { X } from 'lucide-react';
import { Link } from 'wouter';
import { resourceUrl } from '../lib/api';
import { useT } from '../lib/i18n';
import { useReadingYear, yearToLookBackOn } from '../lib/readingYear';
import { SPA_ROUTES } from '../lib/routes';
import { usePersistentBool } from '../lib/usePersistentBool';
import styles from './YearCard.module.css';

const ENOUGH_BOOKS = 3;

/** Around New Year the library points to the reader's year in books, until they close it. */
export function YearCard() {
  const year = yearToLookBackOn();
  return year ? <Card key={year} year={year} /> : null;
}

function Card({ year }: { year: number }) {
  const t = useT();
  const [closed, setClosed] = usePersistentBool(`cwng:year-card-closed-${year}`, false);
  const books = useReadingYear(year, !closed).data?.books ?? [];
  if (closed || books.length < ENOUGH_BOOKS) return null;
  return (
    <aside className={styles.card} aria-label={t('Your {year} in books', { year })}>
      <Link href={`${SPA_ROUTES.readingYear}?year=${year}`} className={styles.link}>
        <span className={styles.covers} aria-hidden="true">
          {books.filter((book) => book.cover_url).slice(-4).map((book) => (
            <img key={book.id} src={resourceUrl(book.cover_url!)} alt="" />
          ))}
        </span>
        <span><strong>{t('Your {year} in books', { year })}</strong>
          <span>{t('You finished {count} books. See them all.', { count: books.length })}</span></span>
      </Link>
      <button type="button" className={styles.close} aria-label={t('Close')} onClick={() => {
        setClosed(true);
        document.getElementById('main')?.focus();
      }}><X size={16} aria-hidden="true" focusable={false} /></button>
    </aside>
  );
}
