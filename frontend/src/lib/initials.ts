/** Up to two letters that stand in for a name where only an icon's width is
 *  free: the first letters of the first two words, or the first two letters of
 *  a single word. Array.from splits by code point, so an emoji stays whole, and
 *  it works in every browser the side menu has to load in. */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean).map((word) => Array.from(word));
  if (words.length > 1) return words.slice(0, 2).map((word) => word[0]).join('').toUpperCase();
  return (words[0] ?? []).slice(0, 2).join('');
}
