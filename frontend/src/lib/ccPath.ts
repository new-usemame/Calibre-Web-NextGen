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

interface NamedNode { name: string; path: string; children: NamedNode[] }

/** A node's place in the tree as a reader would write it: `Fiction › Horror`,
 *  where the stored value is `Fiction.Horror`. The names come from the tree
 *  the server sent, so nothing here splits on dots: a flat value such as
 *  `778.9` has no parent and stays as it is, and so does a path the tree
 *  doesn't have. */
export function ccPathLabel(nodes: NamedNode[], path: string): string {
  const trail = (level: NamedNode[]): string[] | null => {
    for (const node of level) {
      if (node.path === path) return [node.name];
      const below = trail(node.children);
      if (below) return [node.name, ...below];
    }
    return null;
  };
  return trail(nodes)?.join(' › ') ?? path;
}
