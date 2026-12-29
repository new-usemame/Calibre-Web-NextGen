import { useCallback, useState } from 'react';

export type BookListView = 'grid' | 'list';

const DEFAULT_KEY = 'cwng:book-list-view-default-v1';
/** Series kept its own key from before other pages had the choice. */
const keyFor = (kind: string) =>
  kind === 'series' ? 'cwng:series-presentation-v1' : `cwng:book-list-view-v1:${kind}`;

/** Holds the choice for this visit when the browser refuses storage. */
const memory = new Map<string, BookListView>();

function read(key: string): BookListView | null {
  let stored: string | null = null;
  try { stored = localStorage.getItem(key); } catch { /* storage can be disabled */ }
  return stored === 'grid' || stored === 'list' ? stored : memory.get(key) ?? null;
}

function write(key: string, value: BookListView | null) {
  if (value) memory.set(key, value); else memory.delete(key);
  try {
    if (value) localStorage.setItem(key, value); else localStorage.removeItem(key);
  } catch { /* storage can be disabled */ }
}

/** Grid or list, remembered separately for each kind of page ("author",
 * "tag", "library"…). A page nobody has chosen for follows the default. */
export function useBookListView(kind: string) {
  const [, changed] = useState(0);
  const defaultView = read(DEFAULT_KEY) ?? 'grid';
  const view = read(keyFor(kind)) ?? defaultView;
  const setView = useCallback((next: BookListView) => {
    write(keyFor(kind), next);
    changed((n) => n + 1);
  }, [kind]);
  // The page the default is chosen on follows it too, or choosing would seem
  // to do nothing there.
  const setDefaultView = useCallback((next: BookListView) => {
    write(DEFAULT_KEY, next);
    write(keyFor(kind), null);
    changed((n) => n + 1);
  }, [kind]);
  return { view, setView, defaultView, setDefaultView };
}
