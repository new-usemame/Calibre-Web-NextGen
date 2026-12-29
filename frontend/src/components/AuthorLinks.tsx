import { Fragment } from 'react';
import { Link } from 'wouter';
import type { Book } from '../lib/api';
import { AUTHOR_SEPARATOR, formatAuthors } from '../lib/authors';
import styles from './AuthorLinks.module.css';

/** Where an author or series opens: their page in the caller's own library, or the
 *  same books in the global one for whoever is looking there (#3442). */
export function entityHref(kind: 'author' | 'series', id: number | string, global?: boolean): string {
  if (global) return `/global?${kind}=${id}`;
  return `/${kind === 'author' ? 'authors' : 'series'}/${id}`;
}

/** A book's authors, each name opening that author's page (#3441). */
export function AuthorLinks({ book, global }: { book: Pick<Book, 'authors' | 'author_ids'>; global?: boolean }) {
  const ids = book.author_ids ?? [];
  if (ids.length !== book.authors.length) return <>{formatAuthors(book.authors)}</>;
  return (
    <>
      {book.authors.map((name, index) => (
        <Fragment key={ids[index]}>
          {index > 0 && AUTHOR_SEPARATOR}
          <Link href={entityHref('author', ids[index], global)} className={styles.link}>{name}</Link>
        </Fragment>
      ))}
    </>
  );
}
