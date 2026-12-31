import { memo, useId } from 'react';
import { Check, EyeOff, List, Star } from 'lucide-react';
import { Link } from 'wouter';
import type { Book, ListCustomColumnDefinition } from '../lib/api';
import { AuthorLinks } from './AuthorLinks';
import { formatAuthors } from '../lib/authors';
import { customFieldLines } from '../lib/customFieldLines';
import { useI18n, useT } from '../lib/i18n';
import { getPrimaryReadTarget } from '../lib/readerTarget';
import { BookCardActions } from './BookCardActions';
import { useMe } from '../lib/queries';
import { StarRating } from './StarRating';
import { BookCover } from './BookCover';
import { BookStatusBadge } from './BookStatusBadge';
import { useShelfDrag } from './ShelfDrag';
import card from './BookCard.module.css';
import styles from './BookListRow.module.css';

interface BookListRowProps {
  book: Book;
  /** On a series' own page: its name is the heading, so show only "Book 3". */
  inSeries: boolean;
  quickEdit: boolean;
  canRead: boolean;
  hideActions: boolean;
  hideReadingTags: boolean;
  hideShelfTags: boolean;
  customColumnDefinitions: ListCustomColumnDefinition[];
  selectable: boolean;
  selected: boolean;
  selectionDisabled: boolean;
  onToggleSelect: (book: Book, extend: boolean) => void;
  onRemove?: (book: Book) => void;
  removeLabel: string;
}

/** One book as a row: what BookCard shows, laid out for reading down a list. */
function BookListRowInner({
  book, inSeries, quickEdit, canRead, hideActions, hideReadingTags, hideShelfTags,
  customColumnDefinitions, selectable, selected, selectionDisabled, onToggleSelect,
  onRemove, removeLabel,
}: BookListRowProps) {
  const t = useT();
  const { locale } = useI18n();
  const aboutId = useId();
  const showRating = useMe().data?.preferences?.show_library_rating !== false;
  const shelfDrag = useShelfDrag();
  const draggable = !!shelfDrag?.available && !shelfDrag.busy && !selectionDisabled;
  const shelves = book.shelves ?? [];
  const fields = customFieldLines(book, customColumnDefinitions, locale);
  const hasStatus = !hideReadingTags && (book.read || book.in_progress || !!book.web_progress
    || book.read_status === 'did_not_finish' || book.read_status === 'on_hold');
  const shownShelves = hideShelfTags ? [] : shelves;

  let series: string | null = null;
  if (inSeries) {
    if (book.series_index != null) series = t('Book {number}', { number: String(book.series_index) });
  } else if (book.series) {
    series = book.series_index != null
      ? t('{series} #{n}', { series: book.series, n: String(book.series_index) })
      : book.series;
  }

  const content = (
    <>
      <span className={styles.cover}>
        <BookCover coverUrl={book.cover_url} title={book.title} authors={book.authors} thumbnail />
      </span>
      <span className={styles.info}>
        {selectable ? <strong dir="auto">{book.title}</strong> : (
          <Link href={`/book/${book.id}`} className={styles.open} dir="auto"
            aria-label={t('Open details for {title}', { title: book.title })}
            draggable={draggable}
            onDragStart={(event) => shelfDrag?.nativeStart(book, event)}
            onDragEnd={() => shelfDrag?.cancel()}>
            {book.title}
          </Link>
        )}
        <span id={aboutId} className={styles.info}>
          <span className={styles.line} dir="auto">{selectable ? formatAuthors(book.authors) : <AuthorLinks book={book} />}</span>
          {showRating && book.rating != null && <StarRating rating={book.rating * 2} size={12} muted />}
        </span>
        {fields.map((field) => (
          <span key={field.id} className={styles.line} dir="auto" title={field.text}>{field.text}</span>
        ))}
        {(hasStatus || book.hidden || book.favorited || shownShelves.length > 0) && (
          <span className={styles.badges}>
            {hasStatus && <BookStatusBadge book={book} />}
            {book.hidden && (
              <span className={card.hiddenBadge} role="img" aria-label={t('Hidden')}>
                <EyeOff size={12} aria-hidden="true" focusable={false} />
                <span className={card.badgeLabel}>{t('Hidden')}</span>
              </span>
            )}
            {book.favorited && (
              <span className={styles.favorite} role="img" aria-label={t('Favorite')}>
                <Star size={14} fill="currentColor" aria-hidden="true" focusable={false} />
              </span>
            )}
            {shownShelves.map((shelf) => (
              <span key={shelf.id} className={styles.shelf} role="img" title={shelf.name}
                aria-label={t('On shelf {name}', { name: shelf.name })}>
                <List size={11} strokeWidth={2.5} aria-hidden="true" focusable={false} />
                <span className={card.badgeLabel} dir="auto">{shelf.name}</span>
              </span>
            ))}
          </span>
        )}
      </span>
      {series && (!selectable && !inSeries && book.series_id != null ? (
        <Link href={`/series/${book.series_id}`} className={`${styles.series} ${styles.seriesLink}`}
          dir="auto" title={series} data-testid="book-row-series">{series}</Link>
      ) : (
        <span className={styles.series} dir="auto" title={series} data-testid="book-row-series">{series}</span>
      ))}
    </>
  );

  if (selectable) {
    return (
      <div role="listitem" data-book-id={book.id}>
        <button type="button" className={`${styles.row} ${selected ? styles.selected : ''}`}
          disabled={selectionDisabled} aria-pressed={selected}
          aria-describedby={aboutId}
          aria-label={selected
            ? t('Deselect {title}', { title: book.title })
            : t('Select {title}', { title: book.title })}
          // Shift+mousedown would otherwise select the text between two rows.
          onMouseDown={(event) => { if (event.shiftKey) event.preventDefault(); }}
          onClick={(event) => onToggleSelect(book, event.shiftKey)}>
          <span className={styles.check} aria-hidden="true">
            {selected && <Check size={14} strokeWidth={3} />}
          </span>
          {content}
        </button>
      </div>
    );
  }

  return (
    <div role="listitem" data-book-id={book.id} className={styles.row}>
      {content}
      {!hideActions && (
        <span className={styles.actions}>
          <BookCardActions book={book} readTarget={getPrimaryReadTarget(book.id, book.formats, canRead)}
            quickEdit={quickEdit} onRemove={onRemove} removeLabel={removeLabel}
            shelfNames={shelves.map((shelf) => shelf.name)} />
        </span>
      )}
    </div>
  );
}

export const BookListRow = memo(BookListRowInner);
