/**
 * The order this browser's reader picked for one smart shelf, or null to open
 * it in the shelf's own order (#2790).
 *
 * The older key was also written when nobody had touched the menu, always with
 * "new", so that value there says nothing about what the reader wants.
 */
const chosenKey = (id: string) => `cwng:magic-shelf-order:${id}`;
const olderKey = (id: string) => `cwng:magic-shelf-sort:${id}`;

export function savedShelfOrder(id: string): string | null {
  try {
    const older = localStorage.getItem(olderKey(id));
    return localStorage.getItem(chosenKey(id)) || (older === 'new' ? null : older) || null;
  } catch {
    return null; // Private browsing and hardened browsers may disable storage.
  }
}

export function saveShelfOrder(id: string, order: string | null) {
  try {
    localStorage.removeItem(olderKey(id));
    if (order) localStorage.setItem(chosenKey(id), order);
    else localStorage.removeItem(chosenKey(id));
  } catch { /* see above: the choice then lasts as long as the page */ }
}
