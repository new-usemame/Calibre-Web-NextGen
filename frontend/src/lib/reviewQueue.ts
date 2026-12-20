/** The books picked for "Fetch metadata" one after another (#2382).
 *
 *  Each book is the ordinary edit page with `?review` on its address, so a
 *  reload or the browser's own Back keeps working. The list itself lives in the
 *  tab's session storage: it has no meaning in another tab or after it closes. */
export type ReviewOutcome = 'saved' | 'skipped';
export interface ReviewQueue {
  ids: number[];
  outcomes: Record<number, ReviewOutcome>;
  /** Where the selection was made, to go back to. */
  returnTo: string;
}
type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

const KEY = 'cwng-metadata-review';
export const reviewHref = (id: number) => `/book/${id}/edit?review`;

export function startReview(ids: number[], returnTo: string, store: Store = sessionStorage): string {
  store.setItem(KEY, JSON.stringify({ ids, outcomes: {}, returnTo } satisfies ReviewQueue));
  return reviewHref(ids[0]);
}

/** The queue, if `id` is one of its books. */
export function readReview(id: number, store: Store = sessionStorage): ReviewQueue | null {
  try {
    const queue = JSON.parse(store.getItem(KEY) ?? 'null') as ReviewQueue | null;
    return queue?.ids.includes(id) ? queue : null;
  } catch {
    return null;
  }
}

/** Record what became of `id`. Skipping a book saved earlier leaves it saved. */
export function recordOutcome(id: number, outcome: ReviewOutcome, store: Store = sessionStorage): ReviewQueue | null {
  const queue = readReview(id, store);
  if (!queue) return null;
  if (queue.outcomes[id] !== 'saved') queue.outcomes[id] = outcome;
  store.setItem(KEY, JSON.stringify(queue));
  return queue;
}

export function endReview(store: Store = sessionStorage) { store.removeItem(KEY); }

export function neighbours(queue: ReviewQueue, id: number) {
  const at = queue.ids.indexOf(id);
  return { position: at + 1, previous: queue.ids[at - 1] as number | undefined, next: queue.ids[at + 1] as number | undefined };
}

export function tally(queue: ReviewQueue) {
  const saved = Object.values(queue.outcomes).filter((outcome) => outcome === 'saved').length;
  return { saved, skipped: queue.ids.length - saved };
}
