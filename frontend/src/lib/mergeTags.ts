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

/** A result's tags in two groups: those the library already has, in its own
 *  spelling, and those that would be new to it (#1403). */
export function groupTags(fetched: string[], library: string[] = []) {
  const known = new Map(library.map((name) => [name.toLowerCase(), name]));
  const groups = { inLibrary: [] as string[], fresh: [] as string[] };
  const merged = mergeTags('', fetched);
  for (const tag of merged ? merged.split(', ') : []) {
    const name = known.get(tag.toLowerCase());
    if (name) groups.inLibrary.push(name);
    else groups.fresh.push(tag);
  }
  return groups;
}
