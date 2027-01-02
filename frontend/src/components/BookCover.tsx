import { resourceUrl } from '../lib/api';
import { useMe } from '../lib/queries';
import styles from './BookCover.module.css';

interface BookCoverProps {
  coverUrl?: string | null;
  title: string;
  authors?: string[];
  /** Thumbnail beside the book's title: too small for the placeholder's words. */
  thumbnail?: boolean;
}

export function BookCover({ coverUrl, title, authors, thumbnail = false }: BookCoverProps) {
  const sameSize = useMe().data?.preferences?.covers_same_size === true;
  if (coverUrl) {
    return (
      <div className={styles.wrap}>
        <img
          src={resourceUrl(coverUrl)}
          alt={title}
          loading="lazy"
          className={sameSize ? `${styles.img} ${styles.stretched}` : styles.img}
        />
      </div>
    );
  }

  if (thumbnail) {
    return <div className={styles.wrap}><div className={styles.fallback} aria-hidden="true" /></div>;
  }

  return (
    <div className={styles.wrap}>
      <div className={styles.fallback} aria-label={title}>
        <span className={styles.fallbackTitle}>{title}</span>
        {authors?.[0] && <span className={styles.fallbackAuthor}>{authors[0]}</span>}
        <span className={styles.fallbackMark} aria-hidden="true">NextGen</span>
      </div>
    </div>
  );
}
