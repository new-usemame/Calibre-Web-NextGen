/** A sentence of the book, and where it stands. `text` has a character for each one in the page. */
export interface Passage { text: string; lang: string; range: (from?: number) => Range }

// Not part of the sentence they stand in: note marks, print page numbers, ruby.
const SKIP = [
  'script', 'style', 'noscript', 'template', 'rt', 'rp', 'math annotation', '[hidden]', '[aria-hidden="true"]',
  '[role="doc-noteref"]', '[role="doc-pagebreak"]', '[epub\\:type~="noteref"]', '[epub\\:type~="pagebreak"]',
].join(',');
const NOTE_MARK = /^[\s[(]*(?:\d+|[*†‡§]+)[\s\])]*$/;

// "Mr. Bennet" is one sentence, and so is "J. R. R. Tolkien".
const ABBREVIATION = /(?:^|[\s("“‘'])(?:\p{Lu}|Mr|Mrs|Ms|Dr|St|Prof|Rev|Gen|Col|Capt|Sr|Jr|Mme|Mlle|Hr|Fr|No|Nr|Vol|vs|cf|e\.g|i\.e|z\.B|d\.h)\.\s*$/u;

// Some voices give up on a request after a quarter of a minute.
const LONGEST = 250;

function skipped(node: Node, doc: Document): boolean {
  const element = node.parentElement;
  if (!element) return true;
  if (element.closest(SKIP) || NOTE_MARK.test(element.closest('a[href]')?.textContent ?? '')) return true;
  const style = doc.defaultView?.getComputedStyle(element);
  return style?.display === 'none' || style?.visibility === 'hidden';
}

function blockOf(node: Node, doc: Document): Element {
  let element = node.parentElement!;
  while (element !== doc.body && element.parentElement
    && /^(inline|ruby|contents)/.test(doc.defaultView?.getComputedStyle(element).display ?? 'block')) {
    element = element.parentElement;
  }
  return element;
}

/** Cuts a long sentence where a reader would take a breath. */
function breaths(text: string): string[] {
  const parts: string[] = [];
  let rest = text;
  while (rest.length > LONGEST) {
    const head = rest.slice(0, LONGEST);
    const comma = Math.max(...[...head.matchAll(/[,;:–—，、；：]\s*/g)].map((m) => m.index + m[0].length), 0);
    const cut = comma > 80 ? comma : head.lastIndexOf(' ') + 1 || LONGEST;
    parts.push(rest.slice(0, cut));
    rest = rest.slice(cut);
  }
  return [...parts, rest];
}

function sentences(text: string, lang: string): string[] {
  let found: string[];
  try {
    found = [...new Intl.Segmenter(lang || undefined, { granularity: 'sentence' }).segment(text)].map((s) => s.segment);
  } catch {
    found = text.match(/[^.!?…。！？]+[.!?…。！？]*["'”’»)]*\s*/gu) ?? [text];
  }
  const whole: string[] = [];
  for (const sentence of found) {
    if (whole.length && ABBREVIATION.test(whole[whole.length - 1])) whole[whole.length - 1] += sentence;
    else whole.push(sentence);
  }
  return whole.flatMap(breaths);
}

/** Everything there is to read aloud in one file of the book, in order. */
export function passagesOf(doc: Document, bookLanguage: string): Passage[] {
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT);
  const blocks: { element: Element; nodes: Text[] }[] = [];
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (!node.data || skipped(node, doc)) continue;
    const element = blockOf(node, doc);
    const last = blocks[blocks.length - 1];
    if (last?.element === element) last.nodes.push(node);
    else blocks.push({ element, nodes: [node] });
  }

  const passages: Passage[] = [];
  for (const { element, nodes } of blocks) {
    const text = nodes.map((node) => node.data).join('').replace(/\s/g, ' ');
    if (!/[\p{L}\p{N}]/u.test(text)) continue;
    const lang = element.closest('[lang]')?.getAttribute('lang') || bookLanguage;
    const place = (offset: number): [Text, number] => {
      let left = offset;
      for (const node of nodes) {
        if (left < node.length) return [node, left];
        left -= node.length;
      }
      return [nodes[nodes.length - 1], nodes[nodes.length - 1].length];
    };
    let at = 0;
    for (const sentence of sentences(text, lang)) {
      const start = at + (sentence.length - sentence.trimStart().length);
      const end = at + sentence.trimEnd().length;
      at += sentence.length;
      if (!/[\p{L}\p{N}]/u.test(sentence)) continue;
      passages.push({
        text: text.slice(start, end),
        lang,
        range: (from = 0) => {
          const range = doc.createRange();
          const [startNode, startAt] = place(Math.min(start + from, end - 1));
          const [endNode, endAt] = place(end - 1);
          range.setStart(startNode, startAt);
          range.setEnd(endNode, endAt + 1);
          return range;
        },
      });
    }
  }
  return passages;
}
