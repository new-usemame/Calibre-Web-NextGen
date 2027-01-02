import { User } from 'lucide-react';
import type { Book } from '../lib/api';
import { useT } from '../lib/i18n';
import { useMe } from '../lib/queries';
import { StarRating } from './StarRating';
import styles from './CardRatings.module.css';

/** Whether this account's own ratings are part of its book lists (#3490). */
export function useOwnRatingShown() {
  const { data: me } = useMe();
  return !!me && !me.role.anonymous && me.preferences?.own_rating_in_lists_hidden !== true
    && me.preferences?.show_personal_rating_and_review !== false;
}

/** A book's library rating and, set apart by colour and a person, the reader's own. */
export function CardRatings({ book }: { book: Book }) {
  const t = useT();
  const library = useMe().data?.preferences?.show_library_rating !== false && !!book.rating;
  const own = useOwnRatingShown() && !!book.personal_rating;
  if (!library && !own) return null;
  return (
    <span className={styles.ratings}>
      {library && <StarRating rating={book.rating! * 2} size={12} muted />}
      {own && (
        <span className={styles.own} title={t('Your rating')}>
          <User size={12} role="img" aria-label={t('Your rating')} />
          <StarRating rating={book.personal_rating!} size={12} />
        </span>
      )}
    </span>
  );
}
