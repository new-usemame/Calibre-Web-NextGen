import { EpubCFI } from 'epubjs';
import type { PageBookmark } from '../queries';

/** The first and last place on the page (or spread) that is showing. */
export interface PageRange { start: string; end: string }

const order = new EpubCFI();

function compare(a: string, b: string): number {
  try {
    return order.compare(a, b);
  } catch {
    return Number.NaN; // Not a place this book has; it is on no page.
  }
}

/**
 * The bookmarks on the open page. A bookmark is a place in the text, not a page
 * number, so it stays with its words when the font or the window changes.
 */
export function bookmarksOnPage(bookmarks: PageBookmark[], page: PageRange | null): PageBookmark[] {
  if (!page) return [];
  return bookmarks.filter(({ cfi }) => cfi === page.start
    || (compare(cfi, page.start) >= 0 && compare(cfi, page.end) < 0));
}

/** In reading order, whatever order they were made in. */
export function inReadingOrder(bookmarks: PageBookmark[]): PageBookmark[] {
  return [...bookmarks].sort((a, b) => compare(a.cfi, b.cfi) || a.id - b.id);
}

/** The first words on the page, for the list. Empty for a page of pictures. */
export function pageExcerpt(start: Range | null | undefined, end: Range | null | undefined): string {
  if (!start) return '';
  const doc = start.startContainer.ownerDocument;
  if (!doc?.body) return '';
  const page = doc.createRange();
  page.setStart(start.startContainer, start.startOffset);
  if (end && end.startContainer.ownerDocument === doc) page.setEnd(end.startContainer, end.startOffset);
  else page.setEndAfter(doc.body.lastChild ?? doc.body);
  const text = page.toString().replace(/\s+/g, ' ').trim();
  return text.length > 140 ? `${text.slice(0, 140).replace(/\s+\S*$/, '')}…` : text;
}
