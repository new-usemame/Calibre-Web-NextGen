import { useEffect, useRef, useState } from 'react';

interface UseIntersectionObserverProps {
  onIntersect: () => void;
  enabled: boolean;
  threshold?: number;
  rootMargin?: string;
}

/** Attach the browser observer; return the effect's cleanup function. */
export function observeIntersection(
  sentinel: HTMLDivElement, onIntersect: () => void, threshold: number, rootMargin: string,
) {
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => { if (entry.isIntersecting) onIntersect(); });
  }, { threshold, rootMargin });
  observer.observe(sentinel);
  return () => observer.disconnect();
}

/*
 * Observe a sentinel element and call onIntersect when it scrolls into view —
 * the auto-load half of every paged list (library, shelf, table, magic shelf,
 * advanced search).
 *
 * The sentinel is tracked as STATE, not a ref, and that is load-bearing. The
 * previous version read `sentinelRef.current` at the moment the effect ran,
 * with deps of [enabled, onIntersect, threshold, rootMargin] — none of which
 * change when the sentinel element itself mounts. Every one of these pages
 * renders its sentinel only after results arrive, so whenever `enabled` had
 * already turned true while the list was still empty, the observer attached to
 * nothing and never looked again: scrolling silently stopped loading and only
 * the "Load more" button still worked. A state setter used as the ref callback
 * re-runs the effect when the element actually appears (and again with null
 * when it goes away), so the observer always tracks what is rendered (#1144).
 */
export function useIntersectionObserver({
  onIntersect,
  enabled,
  threshold = 0.1,
  // One screen ahead, so the next books are there before you reach them (#628).
  rootMargin = '100% 0px',
}: UseIntersectionObserverProps) {
  const [sentinel, setSentinel] = useState<HTMLDivElement | null>(null);

  // Held in a ref so the observer is not rebuilt when the handler's identity
  // changes. Four of the five callers pass an inline arrow, so onIntersect is a
  // new function every render; with it in the dependency list the observer was
  // disconnected and re-observed on each one. IntersectionObserver invokes its
  // callback with the target's CURRENT state on observe, so re-observing an
  // already-visible sentinel fires it again — each firing advancing the page and
  // causing the next render, bounded only by `enabled` going false while a fetch
  // is in flight. Reading the latest handler through the ref keeps the observer
  // tied to the target and options alone.
  const onIntersectRef = useRef(onIntersect);
  onIntersectRef.current = onIntersect;

  useEffect(() => {
    if (!enabled || !sentinel) return;

    return observeIntersection(sentinel, () => onIntersectRef.current(), threshold, rootMargin);
  }, [sentinel, enabled, threshold, rootMargin]);

  return setSentinel;
}
