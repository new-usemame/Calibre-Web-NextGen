import type { TocItem } from './toc';

/** Where the open page sits in its chapter. `left` is null when it can't be counted. */
export interface ChapterPlace { title: string; href?: string; left: number | null }

/** What the counting needs to know about the open book. Pages count from 1 within a file. */
export interface OpenPage {
  file: number;
  start: number;
  end: number;
  total: number;
  lastFile: number;
  /** The file a contents entry points into, or -1. */
  fileOf: (href: string) => number;
  /** The page a place in the open file is on, or null when it can't be measured. */
  pageOf: (fragment: string) => number | null;
  /** Whether nothing comes before this place in its file. */
  opensFile: (file: number, fragment: string) => Promise<boolean>;
}

/**
 * The chapter on the open page and the pages left in it.
 *
 * A chapter is often one file, but a file can also hold several chapters and a
 * chapter can run over several files. Only the open file is laid out, so the
 * pages of any other file are unknown: then there is a title and no count.
 */
export async function chapterPlace(entries: TocItem[], at: OpenPage): Promise<ChapterPlace> {
  let complete = true;
  const points = entries.map(({ label, href }) => {
    const fragment = href.split('#')[1] ?? '';
    const file = at.fileOf(href);
    const page = file !== at.file || !fragment ? 1 : at.pageOf(fragment);
    if (file < 0 || page === null) complete = false;
    return { label, href, fragment, file, page: page ?? 1 };
  }).filter((point) => point.file >= 0);

  const begun = (point: typeof points[number]) =>
    point.file < at.file || (point.file === at.file && point.page <= at.start);
  const chapter = points.filter(begun).pop();
  const title = chapter?.label ?? '';
  const next = points.find((point) => !begun(point));

  let last: number | null = null;
  if (next ? next.file === at.file : at.file === at.lastFile) last = next ? next.page - 1 : at.total;
  else if (next?.file === at.file + 1 && (!next.fragment || await at.opensFile(next.file, next.fragment))) last = at.total;
  return { title, href: chapter?.href, left: complete && title && last !== null ? Math.max(0, last - at.end) : null };
}

/** Whether `fragment` is the first thing with text or a picture in the document. */
export function opensDocument(doc: Document, fragment: string): boolean {
  const target = doc.getElementById(fragment);
  if (!target || !doc.body) return false;
  const before = doc.createRange();
  before.setStart(doc.body, 0);
  before.setEndBefore(target);
  const content = before.cloneContents();
  return !content.textContent?.trim() && !content.querySelector('img, svg, image');
}
