import type { QueryClient } from '@tanstack/react-query';
import { apiPost } from './api';
import type { useT } from './i18n';

const AT_ONCE = 100;

/** What becomes of them on the e-readers. */
async function onEreaders(items: { annotation_id: string; book_id: number }[], t: ReturnType<typeof useT>): Promise<string> {
  const one = items.length === 1;
  try {
    const { staying, devices, shared } = await apiPost<{ staying: number; devices: string[]; shared: boolean }>('/api/v1/annotations/staying', { items });
    const undone = t('This can’t be undone.');
    if (staying) {
      const named = { n: staying, devices: devices.join(', ') };
      return `${undone} ${one ? t('It stays on {devices} until you delete it there too.', named)
        : t('{n} of them stay on {devices} until you delete them there too.', named)}`;
    }
    if (!shared) return undone;
    return `${undone} ${one ? t('Your e-readers that share highlights delete it too.') : t('Your e-readers that share highlights delete them too.')}`;
  } catch {
    return t('This can’t be undone. Highlights made on an e-reader can stay on that e-reader until you delete them there too.');
  }
}

/** Ask, then delete these highlights (annotation id → book id). Answers the ones
 *  that could not be deleted, or null when the person said no. */
export async function deleteHighlights(
  chosen: ReadonlyMap<string, number>, t: ReturnType<typeof useT>, client: QueryClient, onStart: () => void,
): Promise<Map<string, number> | null> {
  const question = chosen.size === 1 ? t('Delete this highlight or note?') : t('Delete {n} highlights and notes?', { n: chosen.size });
  const items = [...chosen].map(([annotation_id, book_id]) => ({ annotation_id, book_id }));
  if (!items.length || !window.confirm(`${question}\n\n${await onEreaders(items, t)}`)) return null;
  onStart();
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
