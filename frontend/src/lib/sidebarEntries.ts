// Single source of truth for the customizable sidebar entries (#585 v2), shared
// by Sidebar.tsx (live render) and SidebarCustomize.tsx (the editor). The stable
// `key` matches the server's visibility + order keys (cps/api/serializers.py:
// SIDEBAR_VISIBILITY_BITS / ORDERABLE_SIDEBAR_KEYS). Library / Upload / Admin /
// Table / Duplicates / Tasks / About are pinned and NOT here.
import { PAGE_ICONS } from './pageIcons';
import type { LucideIcon } from 'lucide-react';

export interface SidebarEntryDef {
  /** Stable key — matches server visibility/order keys. */
  key: string;
  href: string;
  /** English label; wrapped with t() at render time. */
  label: string;
  icon: LucideIcon;
  /** exact-match highlight (discovery views) vs prefix-match (browse-by lists,
   *  so /authors/5 still highlights Authors). Preserves pre-#585 behavior. */
  exact?: boolean;
  /** true when the entry is the Shelves block (header + shelf list), which is
   *  always visible (only movable) — no visibility toggle. */
  isShelvesBlock?: boolean;
}

export const ORDERABLE_ENTRIES: SidebarEntryDef[] = [
  { key: 'highlights', href: '/highlights', label: 'Highlights', icon: PAGE_ICONS.annotations, exact: true },
  { key: 'find_books', href: '/find-books', label: 'Find books', icon: PAGE_ICONS.findBooks, exact: true },
  { key: 'author', href: '/authors', label: 'Authors', icon: PAGE_ICONS.authors },
  { key: 'series', href: '/series', label: 'Series', icon: PAGE_ICONS.series },
  { key: 'category', href: '/tags', label: 'Tags', icon: PAGE_ICONS.tags },
  { key: 'publisher', href: '/publishers', label: 'Publishers', icon: PAGE_ICONS.publishers },
  { key: 'language', href: '/languages', label: 'Languages', icon: PAGE_ICONS.languages },
  { key: 'rating', href: '/ratings', label: 'Ratings', icon: PAGE_ICONS.ratings },
  { key: 'format', href: '/formats', label: 'Formats', icon: PAGE_ICONS.formats },
  { key: 'favorites', href: '/favorites', label: 'Favorites', icon: PAGE_ICONS.favorites, exact: true },
  { key: 'hot', href: '/hot', label: 'Hot', icon: PAGE_ICONS.hot, exact: true },
  { key: 'random', href: '/discover', label: 'Discover', icon: PAGE_ICONS.discover, exact: true },
  { key: 'best_rated', href: '/rated', label: 'Top Rated', icon: PAGE_ICONS.rated, exact: true },
  { key: 'archived', href: '/archived', label: 'Archived', icon: PAGE_ICONS.archived, exact: true },
  { key: 'shelves', href: '/shelves', label: 'Shelves', icon: PAGE_ICONS.shelves, exact: true, isShelvesBlock: true },
  { key: 'smart_shelves', href: '/magic', label: 'Smart shelves', icon: PAGE_ICONS.smartShelves, exact: true },
];

const ENTRY_BY_KEY = new Map(ORDERABLE_ENTRIES.map((e) => [e.key, e]));

/** Resolve the effective ordered entry list from a saved order: keep known keys
 *  in saved order, then append any entries missing from the saved order in their
 *  natural position (so a newly-added nav entry never vanishes for a user who
 *  saved an order before it existed). Ignores unknown keys defensively. */
export function resolveSidebarOrder(saved: string[] | undefined | null): SidebarEntryDef[] {
  const savedList = Array.isArray(saved) ? saved : [];
  const seen = new Set<string>();
  // These two were fixed at the top before they could be moved.
  const out: SidebarEntryDef[] = ORDERABLE_ENTRIES.filter((e) =>
    (e.key === 'highlights' || e.key === 'find_books') && !savedList.includes(e.key));
  for (const e of out) seen.add(e.key);
  for (const key of savedList) {
    const e = ENTRY_BY_KEY.get(key);
    if (e && !seen.has(key)) {
      out.push(e);
      seen.add(key);
    }
  }
  for (const e of ORDERABLE_ENTRIES) {
    if (seen.has(e.key)) continue;
    // Smart shelves moved along with Shelves until they got a place of their own.
    const at = e.key === 'smart_shelves' ? out.findIndex((x) => x.key === 'shelves') : -1;
    if (at >= 0) out.splice(at + 1, 0, e); else out.push(e);
  }
  return out;
}
