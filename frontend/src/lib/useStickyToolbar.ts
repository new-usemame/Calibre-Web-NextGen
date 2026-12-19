import { useCallback, useEffect, useRef } from 'react';

/** Measures a CSS-sticky toolbar whose controls wrap into rows (#1486).
 *
 * Only the row holding the `[data-sticky-from]` control, and the rows below it,
 * stay on screen. The height above that row goes into `--catalog-toolbar-skip`,
 * and the height that stays into `--catalog-toolbar-h` on the page, so focus and
 * anchor scrolling clear it. `data-stuck` is set once the toolbar has left its
 * own place. Everything is written to the elements directly, so scrolling a
 * large library never re-renders it.
 *
 * Put `markerRef` on an empty element right before the toolbar and `listRef` on
 * one right before the list. */
export function useStickyToolbar() {
  const markerRef = useRef<HTMLDivElement>(null);
  const toolbarRef = useRef<HTMLDivElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const marker = markerRef.current;
    const toolbar = toolbarRef.current;
    if (!marker || !toolbar) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const from = toolbar.querySelector<HTMLElement>(':scope > [data-sticky-from]');
      let skip = 0;
      if (from) {
        const bottom = from.offsetTop + from.offsetHeight;
        const row = ([...toolbar.children] as HTMLElement[])
          .filter((item) => item.offsetTop < bottom && item.offsetTop + item.offsetHeight > from.offsetTop);
        skip = Math.min(...row.map((item) => item.offsetTop));
      }
      toolbar.style.setProperty('--catalog-toolbar-skip', `${skip}px`);
      toolbar.parentElement?.style.setProperty('--catalog-toolbar-h', `${toolbar.offsetHeight - skip}px`);
      toolbar.toggleAttribute('data-stuck',
        marker.getBoundingClientRect().top < parseFloat(getComputedStyle(toolbar).top));
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };

    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(schedule);
    observer?.observe(toolbar);
    // Rows can also change without the toolbar's own size changing.
    const mutations = typeof MutationObserver === 'undefined' ? null : new MutationObserver(schedule);
    mutations?.observe(toolbar, { childList: true });
    update();
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    return () => {
      cancelAnimationFrame(frame);
      observer?.disconnect();
      mutations?.disconnect();
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
    };
  }, []);

  /** After a new order or filter the list starts over, so go to its start. */
  const scrollToListStart = useCallback(() => {
    const toolbar = toolbarRef.current;
    const list = listRef.current;
    if (!list || !toolbar?.hasAttribute('data-stuck')) return;
    // From its resting place: near the end of the page the toolbar is pushed up.
    const above = list.getBoundingClientRect().top
      - parseFloat(getComputedStyle(toolbar).top) - toolbar.offsetHeight;
    if (above < 0) window.scrollBy(0, above - 16);
  }, []);

  /** Call right before a change that alters the height of every card, such as
   * turning Select on. The rows above the screen change height too. Chromium and
   * Firefox hold the visible books in place by themselves, Safari doesn't. */
  const keepPlace = useCallback(() => {
    const toolbar = toolbarRef.current;
    const page = toolbar?.parentElement;
    if (!page || !toolbar.hasAttribute('data-stuck')) return;
    const covered = toolbar.getBoundingClientRect().bottom;
    // Direct children only: on a phone Discover sits inside a row with its own cards.
    const card = [...page.querySelectorAll<HTMLElement>('[data-virtual-grid-row] > [data-book-id]')]
      .find((item) => listRef.current
        && listRef.current.compareDocumentPosition(item) & Node.DOCUMENT_POSITION_FOLLOWING
        && item.getBoundingClientRect().top >= covered);
    if (!card) return;
    const selector = `[data-virtual-grid-row] > [data-book-id="${card.dataset.bookId}"]`;
    const top = card.getBoundingClientRect().top;
    const until = performance.now() + 600;
    const stop = new AbortController();
    for (const input of ['wheel', 'touchmove', 'keydown', 'mousedown']) {
      window.addEventListener(input, () => stop.abort(), { passive: true, signal: stop.signal });
    }
    const hold = () => {
      const current = page.isConnected && !stop.signal.aborted && page.querySelector(selector);
      if (!current || performance.now() > until) { stop.abort(); return; }
      const moved = current.getBoundingClientRect().top - top;
      if (Math.abs(moved) > 1) window.scrollBy(0, moved);
      requestAnimationFrame(hold);
    };
    requestAnimationFrame(hold);
  }, []);

  return { markerRef, toolbarRef, listRef, scrollToListStart, keepPlace };
}
