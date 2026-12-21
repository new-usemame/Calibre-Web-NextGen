/** Whether a bulk selection is one to add to the reader's library rather than
 *  act on: the reading actions only work on books already in it.
 *
 *  "Select all" can pick books that were never loaded, so nobody has said who
 *  owns them. The whole archive takes them as missing. A shared shelf does so
 *  only once a missing book has shown up, or everyone's own fully owned shelf
 *  would lose its usual actions (#2719). */
export function selectionNeedsAdding(
  ids: readonly number[],
  books: readonly { id: number; in_my_library?: boolean }[],
  sharedShelf = false,
): boolean {
  const ownership = new Map(books.map((book) => [book.id, book.in_my_library]));
  if (!books.some((book) => book.in_my_library !== undefined)) return false;
  const unloadedIsMissing = !sharedShelf || books.some((book) => book.in_my_library === false);
  return ids.some((id) => ownership.has(id) ? ownership.get(id) !== true : unloadedIsMissing);
}
