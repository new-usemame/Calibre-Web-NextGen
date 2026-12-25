import { Contents, EpubCFI } from 'epubjs';
// @ts-expect-error epub.js ships no types for its internals
import Mapping from 'epubjs/src/mapping';

/*
 * epub.js finds a page's first word by cutting the text at spaces, and shows a
 * saved place by measuring the character it points at. In a book with line
 * breaks in its source (every Project Gutenberg book) both go wrong: "out\nhad"
 * counts as one word, so a page that opens with "had" is saved as opening at
 * the break, and the break is drawn at the end of the page before. Reopening
 * the book then went back a page, every time. Text that begins with spaces had
 * its places shifted by as many characters.
 *
 * So: cut at any white space, and measure the first character that is not.
 */

/** Every word of a text node, where it really is in the node. */
export function words(text: string): [number, number][] {
  return [...text.matchAll(/\S+/g)].map((word) => [word.index, word.index + word[0].length]);
}

const splitText = Mapping.prototype.splitTextNodeIntoRanges;
Mapping.prototype.splitTextNodeIntoRanges = function split(node: Node, splitter?: string): Range[] {
  const found = node.nodeType === Node.TEXT_NODE ? words(node.textContent ?? '') : [];
  if (!found.length) return splitText.call(this, node, splitter);
  return found.map(([start, end]) => {
    const range = node.ownerDocument!.createRange();
    range.setStart(node, start);
    range.setEnd(node, end);
    return range;
  });
};

type Place = { left: number; top: number };
const contents = Contents.prototype as unknown as {
  document?: Document;
  locationOf(target: string, ignoreClass?: string): Place;
};
const locationOf = contents.locationOf;
contents.locationOf = function locate(target, ignoreClass) {
  return firstCharacter(this.document, target, ignoreClass) ?? locationOf.call(this, target, ignoreClass);
};

function firstCharacter(doc: Document | undefined, target: string, ignoreClass?: string): Place | null {
  if (!doc || typeof target !== 'string' || !target.startsWith('epubcfi(')) return null;
  try {
    const range = new EpubCFI(target).toRange(doc, ignoreClass);
    const node = range?.startContainer;
    if (node?.nodeType !== Node.TEXT_NODE) return null;
    const text = node.textContent ?? '';
    const skipped = text.slice(range.startOffset).search(/\S/);
    if (skipped < 0) return null;
    const at = range.startOffset + skipped;
    const character = doc.createRange();
    character.setStart(node, at);
    character.setEnd(node, at + String.fromCodePoint(text.codePointAt(at)!).length);
    const box = character.getBoundingClientRect();
    return box.width || box.height ? { left: box.left, top: box.top } : null;
  } catch {
    return null; // epub.js has its own answer for a place it can't find
  }
}
