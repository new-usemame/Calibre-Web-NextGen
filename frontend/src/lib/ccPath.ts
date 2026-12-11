/** SPA URL for one node of a custom column's hierarchy.
 *
 *  `encodeURIComponent` is the whole point: hierarchy names contain spaces and
 *  reserved characters, and the browse page reads `path` as a query value.
 *  Shared by the tree and the book-detail breadcrumbs so the two cannot build
 *  the same destination differently. */
export function ccNodeHref(columnId: number | string, path: string): string {
  return `/cc/${columnId}?path=${encodeURIComponent(path)}`;
}

/** The node's URL, or null when this user cannot browse the column.
 *
 *  Fail closed on purpose: only an explicit `true` from the server yields a
 *  link. A missing field (older server) or an unresolved permission must not
 *  turn into a clickable link to a page the user cannot open. */
export function ccNodeHrefIfBrowsable(
  columnId: number | string,
  path: string,
  browsable: boolean | undefined,
): string | null {
  return browsable === true ? ccNodeHref(columnId, path) : null;
}
