import { samePart } from './searchUi';
import type { TocItem } from './toc';

/** A chapter and how far into the book it begins, from 0 to 1. */
export interface ChapterStart { label: string; href: string; at: number }

/** Where every entry of the contents begins. One file of the book is open at a time, as in searchBook. */
export async function chapterStarts(book: any, entries: TocItem[]): Promise<ChapterStart[]> {
  const starts: ChapterStart[] = [];
  for (const section of book?.spine?.spineItems ?? []) {
    const here = entries.filter(({ label, href }) => label && samePart(section.href, href));
    if (!here.length) continue;
    try {
      await section.load(book.load.bind(book));
      for (const { label, href } of here) {
        const begins = section.document.getElementById(href.split('#')[1] ?? '') ?? section.document.body;
        starts.push({ label, href, at: book.locations.percentageFromCfi(section.cfiFromElement(begins)) });
      }
    } catch { /* this file's chapters go unnamed */ }
    finally { section.unload(); }
  }
  return starts.sort((a, b) => a.at - b.at);
}

export const chapterAt = (starts: ChapterStart[], at: number): string =>
  starts.filter((start) => start.at <= at).pop()?.label ?? '';
