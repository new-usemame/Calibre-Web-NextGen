/** The tags field after adding fetched tags: what was there stays first and as it
 *  was written, and a tag already listed in any case isn't added again (#3132).
 *  The field separates tags with commas, so a fetched name holding one is split
 *  the same way the save would split it. */
export function mergeTags(field: string, fetched: string[]): string {
  const tags = new Map<string, string>();
  for (const tag of [field, ...fetched].join(',').split(',')) {
    const name = tag.trim();
    if (name && !tags.has(name.toLowerCase())) tags.set(name.toLowerCase(), name);
  }
  return [...tags.values()].join(', ');
}
