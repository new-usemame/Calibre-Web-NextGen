import { Contents, EpubCFI } from 'epubjs';
// @ts-expect-error epub.js ships no types for its internals
import Mapping from 'epubjs/src/mapping';
// @ts-expect-error nor for these
import Layout from 'epubjs/src/layout';
// @ts-expect-error nor for these
import Manager from 'epubjs/src/managers/default';
// @ts-expect-error nor for these
import View from 'epubjs/src/managers/views/iframe';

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

/** Extra room between two pages side by side. The margin alone left them reading as one. */
export const BETWEEN_PAGES = 48;
const calculate = Layout.prototype.calculate;
Layout.prototype.calculate = function columns(width: number, height: number, gap?: number) {
  const two = this._spread && this._flow === 'paginated' && width >= this._minSpreadWidth;
  return calculate.call(this, width, height, two && gap !== undefined ? gap + BETWEEN_PAGES : gap);
};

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

/*
 * A word too wide for its column, in a large heading on a phone, sticks out into
 * the next page. epub.js then takes that heading for the text the page opens
 * with, finds none of its words there and names its first one: a page back.
 */
const findStart = Mapping.prototype.findStart;
Mapping.prototype.findStart = function pageStart(root: Node, start: number, end: number): Range {
  const found: Range = findStart.call(this, root, start, end);
  const rtl = this.horizontal && this.direction === 'rtl';
  const before = (box: DOMRect) => (rtl ? box.right > end : (this.horizontal ? box.left : box.top) < start);
  const after = (box: DOMRect) => (rtl ? box.right < start : (this.horizontal ? box.left : box.top) > end);
  if (!before(found.getBoundingClientRect())) return found;
  const texts = root.ownerDocument!.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  texts.currentNode = found.startContainer;
  for (let node = texts.nextNode(); node; node = texts.nextNode()) {
    if (!node.textContent?.trim()) continue;
    const range: Range = this.findTextStartRange(node, start, end);
    const box = range.getBoundingClientRect();
    if (after(box)) break; // no text on this page at all
    if (!before(box)) return range;
  }
  return found;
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

/*
 * When the book scrolls, a place shown exactly at the edge counts as scrolled
 * past, by a fraction of a pixel. A few pixels lower it is the first on screen.
 */
const moveTo = Manager.prototype.moveTo;
Manager.prototype.moveTo = function show(offset: Place, width: number) {
  moveTo.call(this, this.isPaginated ? offset : { ...offset, top: Math.max(0, offset.top - 4) }, width);
};

/*
 * With several chapters under each other a place is that much further down, which epub.js forgets.
 */
const placeIn = View.prototype.locationOf;
View.prototype.locationOf = function locate(target: string): Place {
  const place: Place = placeIn.call(this, target);
  return this.layout._flow === 'scrolled' ? { ...place, top: place.top + this.element.offsetTop } : place;
};

/*
 * epub.js measures a chapter as soon as it is there. A font or a split word that came later
 * moved the text, while highlights and the number of pages stayed as measured. So the
 * reader's own styles go in first, and the fonts they ask for get a moment to arrive.
 */
const FONTS_MS = 1500;
export const chapterStyles: { set: ((contents: any) => void) | null } = { set: null };
const load = View.prototype.load;
View.prototype.load = async function loadStyled(markup: string) {
  const contents = await load.call(this, markup);
  const page: Document = contents.document;
  if (!chapterStyles.set || !page.body || !page.fonts) return contents;
  chapterStyles.set(contents);
  void page.body.offsetHeight; // a browser asks for a font once text is laid out in it
  let late = false;
  const ready = page.fonts.ready.then(() => {
    if (!late || !this.displayed || this.contents !== contents) return;
    this.expand();
    this.pane?.render();
  });
  await Promise.race([ready, new Promise((resolve) => { setTimeout(resolve, FONTS_MS); })]);
  late = true;
  return contents;
};
