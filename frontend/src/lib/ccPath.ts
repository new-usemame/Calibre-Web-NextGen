/** SPA URL for one node of a custom column's hierarchy.
 *
 *  `encodeURIComponent` is the whole point: hierarchy names contain spaces and
 *  reserved characters, and the browse page reads `path` as a query value.
 *  Shared by the tree and the book-detail breadcrumbs so the two cannot build
 *  the same destination differently. */
export function ccNodeHref(columnId: number | string, path: string): string {
  return `/cc/${columnId}?path=${encodeURIComponent(path)}`;
}
