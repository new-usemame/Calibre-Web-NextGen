import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { arrayMove, shiftMap, slotForPoint } from './dragSort';

const SETTLE_MS = 220;
const SETTLE = `transform ${SETTLE_MS}ms cubic-bezier(0.22, 1, 0.36, 1)`;
const DRAG_THRESHOLD = 4; // px of travel before a press becomes a drag (vs a click)
const EDGE = 72; // px from the top or bottom of the window where a drag scrolls the page
const MAX_SCROLL = 14; // px per frame at the very edge

const reducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true;

interface Drag {
  id: number;
  ids: number[];
  from: number;
  target: number;
  pointerId: number;
  startX: number;
  startY: number;
  startScroll: number;
  maxScroll: number; // the page's own end: a card carried past it makes the page longer
  x: number;
  y: number;
  active: boolean;
  rects: DOMRect[]; // resting places, measured when the drag starts
  raf: number;
  stop: () => void;
}

/** Drag-to-reorder for a wrapping grid of cards, by mouse, pen, touch and
 *  arrow keys. The caller owns the order: `onReorder` gets the complete new id
 *  list, and the cards glide once `ids` changes to it.
 *
 *  A mouse can drag a card by any part that isn't a button; touch only by an
 *  element marked `data-drag-handle`, so a finger elsewhere still scrolls. */
export function useGridSort({ ids, onReorder, onPickUp }: {
  ids: number[];
  onReorder: (ids: number[], moved: number) => void;
  onPickUp: (id: number) => void;
}) {
  const nodes = useRef(new Map<number, HTMLElement>());
  const drag = useRef<Drag | null>(null);
  const flipFrom = useRef<Map<number, DOMRect> | null>(null);
  const refocus = useRef<number | null>(null);
  const [draggingId, setDraggingId] = useState<number | null>(null);
  const latest = useRef({ ids, onReorder, onPickUp });
  latest.current = { ids, onReorder, onPickUp };

  const reset = useCallback(() => {
    flipFrom.current = null;
    for (const node of nodes.current.values()) {
      node.style.transition = '';
      node.style.transform = '';
      node.style.zIndex = '';
    }
  }, []);

  const reorder = useCallback((next: number[], moved: number) => {
    flipFrom.current = new Map([...nodes.current].map(([id, node]) => [id, node.getBoundingClientRect()]));
    latest.current.onReorder(next, moved);
  }, []);

  // Once the new order is on the page, glide each card from where it was seen.
  const key = ids.join();
  useLayoutEffect(() => {
    drag.current?.stop(); // the list changed under a drag
    const from = flipFrom.current;
    reset();
    if (refocus.current !== null) {
      nodes.current.get(refocus.current)?.querySelector<HTMLElement>('[data-drag-handle]')?.focus();
      refocus.current = null;
    }
    if (!from || reducedMotion()) return;
    const moved: HTMLElement[] = [];
    for (const [id, node] of nodes.current) {
      const was = from.get(id);
      if (!was) continue;
      const now = node.getBoundingClientRect();
      const dx = was.left - now.left;
      const dy = was.top - now.top;
      if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) continue;
      node.style.transform = `translate(${dx}px, ${dy}px)`;
      moved.push(node);
    }
    const frame = requestAnimationFrame(() => {
      for (const node of moved) {
        node.style.transition = SETTLE;
        node.style.transform = '';
      }
    });
    const done = window.setTimeout(() => {
      for (const node of moved) node.style.transition = '';
    }, SETTLE_MS + 50);
    return () => { cancelAnimationFrame(frame); window.clearTimeout(done); };
  }, [key, reset]);

  useEffect(() => () => drag.current?.stop(), []);

  const paint = (d: Drag) => {
    const dx = d.x - d.startX;
    const dy = d.y - d.startY + window.scrollY - d.startScroll;
    const centers = d.rects.map((r) => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 }));
    d.target = slotForPoint(centers, centers[d.from].x + dx, centers[d.from].y + dy);
    const shifts = shiftMap(d.from, d.target);
    d.ids.forEach((id, i) => {
      const node = nodes.current.get(id);
      if (!node) return;
      if (i === d.from) {
        node.style.transition = 'none';
        node.style.transform = `translate(${dx}px, ${dy}px)`;
        return;
      }
      const to = d.rects[i + (shifts.get(i) ?? 0)];
      node.style.transition = reducedMotion() ? 'none' : SETTLE;
      node.style.transform = `translate(${to.left - d.rects[i].left}px, ${to.top - d.rects[i].top}px)`;
    });
  };

  // Runs every frame of a drag, so holding a card at the edge keeps scrolling.
  const tick = (d: Drag) => {
    const above = EDGE - d.y;
    const below = d.y - (window.innerHeight - EDGE);
    const push = above > 0 ? -above : below > 0 ? below : 0;
    if (push) {
      const step = Math.min(1, Math.abs(push) / EDGE) * MAX_SCROLL * Math.sign(push);
      const top = Math.min(window.scrollY + step, Math.max(d.maxScroll, window.scrollY));
      window.scrollTo({ top, behavior: 'instant' });
    }
    paint(d);
    d.raf = requestAnimationFrame(() => tick(d));
  };

  const onPointerDown = (event: React.PointerEvent<HTMLElement>, id: number) => {
    if (drag.current || event.button !== 0) return;
    const target = event.target as HTMLElement;
    const onHandle = !!target.closest('[data-drag-handle]');
    if (!onHandle && (event.pointerType !== 'mouse' || target.closest('button, [data-nodrag]'))) return;

    const move = (e: PointerEvent) => {
      if (e.pointerId !== d.pointerId) return;
      d.x = e.clientX;
      d.y = e.clientY;
      if (d.active || Math.hypot(d.x - d.startX, d.y - d.startY) < DRAG_THRESHOLD) return;
      const measured = d.ids.map((shelf) => nodes.current.get(shelf)?.getBoundingClientRect());
      if (measured.some((rect) => !rect)) { d.stop(); return; }
      d.rects = measured as DOMRect[];
      d.startScroll = window.scrollY;
      d.maxScroll = document.documentElement.scrollHeight - window.innerHeight;
      d.active = true;
      nodes.current.get(d.id)!.style.zIndex = '5';
      setDraggingId(d.id);
      latest.current.onPickUp(d.id);
      tick(d);
    };
    const end = (e: PointerEvent) => {
      if (e.pointerId !== d.pointerId) return;
      const dropped = d.active && e.type === 'pointerup';
      if (d.active) paint(d);
      if (dropped) swallowClick();
      if (dropped && d.target !== d.from) {
        drag.current = null; // so stop() leaves the cards where the layout effect picks them up
        d.stop();
        reorder(arrayMove(d.ids, d.from, d.target), d.id);
      } else {
        d.stop();
      }
    };
    const cancel = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || !d.active) return;
      swallowClickOnRelease();
      d.stop();
    };
    const d: Drag = {
      id, ids: latest.current.ids, from: latest.current.ids.indexOf(id), target: 0,
      pointerId: event.pointerId, startX: event.clientX, startY: event.clientY,
      startScroll: window.scrollY, maxScroll: 0, x: event.clientX, y: event.clientY,
      active: false, rects: [], raf: 0,
      stop: () => {
        cancelAnimationFrame(d.raf);
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', end);
        window.removeEventListener('pointercancel', end);
        window.removeEventListener('keydown', cancel);
        setDraggingId(null);
        if (drag.current !== d) return;
        drag.current = null;
        // Nothing was reordered: the lifted cards go back to their places.
        for (const node of nodes.current.values()) {
          node.style.transition = reducedMotion() ? '' : SETTLE;
          node.style.transform = '';
          node.style.zIndex = '';
        }
      },
    };
    drag.current = d;
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
    window.addEventListener('keydown', cancel);
  };

  const onHandleKeyDown = (event: React.KeyboardEvent<HTMLElement>, id: number) => {
    const rtl = getComputedStyle(event.currentTarget).direction === 'rtl';
    const step = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: rtl ? 1 : -1, ArrowRight: rtl ? -1 : 1 }[event.key];
    if (!step || drag.current?.active) return;
    event.preventDefault();
    const from = ids.indexOf(id);
    const to = from + step;
    if (to < 0 || to >= ids.length) return;
    refocus.current = id;
    reorder(arrayMove(ids, from, to), id);
  };

  return {
    draggingId,
    /** Drop leftover drag styling when a reorder was refused before it showed. */
    reset,
    itemProps: (id: number) => ({
      ref: (node: HTMLElement | null) => {
        if (node) nodes.current.set(id, node); else nodes.current.delete(id);
      },
      onPointerDown: (event: React.PointerEvent<HTMLElement>) => onPointerDown(event, id),
    }),
    handleProps: (id: number) => ({
      'data-drag-handle': true,
      onKeyDown: (event: React.KeyboardEvent<HTMLElement>) => onHandleKeyDown(event, id),
    }),
  };
}

/** The mouse button comes up over the dragged card's link; that is a drop, not a click. */
function swallowClick() {
  const stop = (event: MouseEvent) => { event.preventDefault(); event.stopPropagation(); };
  window.addEventListener('click', stop, { capture: true, once: true });
  window.setTimeout(() => window.removeEventListener('click', stop, { capture: true }), 0);
}

/** After Escape the button is still down, and comes up whenever the reader lets go. */
function swallowClickOnRelease() {
  const release = (event: PointerEvent) => {
    for (const type of ['pointerup', 'pointercancel', 'pointerdown'] as const) {
      window.removeEventListener(type, release, { capture: true });
    }
    if (event.type === 'pointerup') swallowClick();
  };
  for (const type of ['pointerup', 'pointercancel', 'pointerdown'] as const) {
    window.addEventListener(type, release, { capture: true });
  }
}
