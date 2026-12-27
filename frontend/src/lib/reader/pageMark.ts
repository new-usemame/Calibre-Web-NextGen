export type PageMark = 'readAloud' | 'picked' | 'found';

const COLOURS: Record<PageMark, string> = { readAloud: '#ffc400', picked: '#3b8cff', found: '#ff9500' };
const attribute = { readAloud: 'data-read-aloud', picked: 'data-picked', found: 'data-found' } as const;

/*
 * Laid over the page beside the chapter's frame. Safari on an iPhone leaves old CSS highlights
 * behind and paints only part of a new one, and never shows a selection a script has made.
 */
export function markPage(range: Range | null, kind: PageMark) {
  const host = range?.startContainer.ownerDocument?.defaultView?.frameElement?.parentElement;
  if (!range || !host) return;
  const layer = host.ownerDocument.createElement('div');
  layer.setAttribute(attribute[kind], range.toString());
  layer.setAttribute('aria-hidden', 'true');
  // See-through as a whole, so that boxes on top of each other don't get darker.
  layer.style.cssText = 'position:absolute;inset:0;pointer-events:none;opacity:.32';
  for (const { left, top, width, height } of range.getClientRects()) {
    if (!width || !height) continue;
    const box = host.ownerDocument.createElement('div');
    box.style.cssText = `position:absolute;left:${left}px;top:${top}px;width:${width}px;height:${height}px;background:${COLOURS[kind]}`;
    layer.append(box);
  }
  unmarkPage(host.parentElement, kind);
  host.append(layer);
}

export function unmarkPage(pages: HTMLElement | null | undefined, kind: PageMark) {
  pages?.querySelectorAll(`[${attribute[kind]}]`).forEach((layer) => layer.remove());
}
