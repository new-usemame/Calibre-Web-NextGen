import { Fragment } from 'react';
import { Link } from 'wouter';
import type { Book } from '../lib/api';
import { AUTHOR_SEPARATOR, formatAuthors } from '../lib/authors';
import styles from './AuthorLinks.module.css';

/** A book's authors, each name opening that author's page (#3441). */
export function AuthorLinks({ book }: { book: Pick<Book, 'authors' | 'author_ids'> }) {
  const ids = book.author_ids ?? [];
  if (ids.length !== book.authors.length) return <>{formatAuthors(book.authors)}</>;
  return (
    <>
      {book.authors.map((name, index) => (
        <Fragment key={ids[index]}>
          {index > 0 && AUTHOR_SEPARATOR}
          <Link href={`/authors/${ids[index]}`} className={styles.link}>{name}</Link>
        </Fragment>
      ))}
    </>
  );
}
