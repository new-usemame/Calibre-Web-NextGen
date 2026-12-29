import type { QueryClient } from '@tanstack/react-query';
import { apiPost } from './api';
import type { useT } from './i18n';

const AT_ONCE = 100;

/** Ask, then delete these highlights (annotation id → book id). Answers the ones
 *  that could not be deleted, or null when the person said no. */
export async function deleteHighlights(
  chosen: ReadonlyMap<string, number>, t: ReturnType<typeof useT>, client: QueryClient, onStart: () => void,
): Promise<Map<string, number> | null> {
  const question = chosen.size === 1 ? t('Delete this highlight or note?') : t('Delete {n} highlights and notes?', { n: chosen.size });
  if (!chosen.size || !window.confirm(`${question}\n\n${t('This can’t be undone. Highlights made on an e-reader can stay on that e-reader until you delete them there too.')}`)) return null;
  onStart();
  const items = [...chosen].map(([annotation_id, book_id]) => ({ annotation_id, book_id }));
  const failed = new Map<string, number>();
  for (let at = 0; at < items.length; at += AT_ONCE) {
    const batch = items.slice(at, at + AT_ONCE);
    let left = batch.map((item) => item.annotation_id);
    try { left = (await apiPost<{ failed: string[] }>('/api/v1/annotations/delete', { items: batch })).failed; } catch { /* all of them are left */ }
    left.forEach((id) => failed.set(id, chosen.get(id)!));
  }
  await Promise.all(['highlights-by-book', 'annotations', 'book'].map((key) => client.invalidateQueries({ queryKey: [key] })));
  return failed;
}
