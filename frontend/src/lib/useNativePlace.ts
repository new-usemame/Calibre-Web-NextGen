import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, apiGet, apiPost } from './api';
import { useAnnouncer } from './a11y/announcer';
import { useT } from './i18n';
import { useMe, useRecordReaderOpen } from './queries';

const SAVE_AFTER_MS = 800;

/** What the server keeps for a format: `bookmark` is the reader's own locator
 *  (page index, seconds, share of the text), `percentage` is how far that is. */
export interface NativePlace { bookmark: string; percentage: number }

// Closing a book sends its last place; opening it again must not read past that.
let lastSave: Promise<unknown> = Promise.resolve();

/** The reader's place in a comic, text file or audiobook, kept in their account
 *  (#3315). The EPUB reader and the PDF viewer keep their own.
 *
 *  `saved` is undefined until it is known, and null when there is none. */
export function useNativePlace(id: string, format: string, { active, share }: {
  /** False for a format that saves by itself, and for a look without saving. */
  active: boolean;
  /** False keeps the place in the browser instead of telling the e-readers. */
  share: boolean;
}) {
  const me = useMe().data;
  const keeps = active && !!me?.id && !me.role?.anonymous;
  const t = useT();
  const announce = useAnnouncer();
  const { mutate: recordOpen } = useRecordReaderOpen(id);
  const [saved, setSaved] = useState<string | null | undefined>(undefined);
  const next = useRef<NativePlace | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const failed = useRef(false);
  const shareRef = useRef(share);
  shareRef.current = share;

  const signedIn = !!me?.id && !me.role?.anonymous;
  useEffect(() => {
    setSaved(undefined);
    if (!signedIn) { setSaved(null); return; }
    let alive = true;
    lastSave
      .then(() => apiGet<{ bookmark: string | null }>(`/api/v1/books/${id}/bookmark?format=${encodeURIComponent(format)}`))
      .then((place) => { if (alive) setSaved(place.bookmark ?? null); })
      .catch(() => { if (alive) setSaved(null); });
    return () => { alive = false; };
  }, [id, format, signedIn]);

  useEffect(() => { if (keeps) recordOpen(format); }, [id, format, keeps, recordOpen]);

  const send = useCallback((leaving = false) => {
    if (timer.current) { clearTimeout(timer.current); timer.current = null; }
    const place = next.current;
    if (!place) return;
    next.current = null;
    const post = () => apiPost(`/api/v1/books/${id}/bookmark`,
      { format, ...place, share_with_devices: shareRef.current }, { keepalive: true });
    // One at a time and in order, so an older place never lands last. A page
    // that is going away can't wait for the one before it.
    lastSave = (leaving ? post() : lastSave.then(post)).then(
      () => { failed.current = false; },
      (error: unknown) => {
        // Keep it for the next page turn, unless asking again can't help.
        if (!(error instanceof ApiError && error.status < 500)) next.current ??= place;
        if (!failed.current) announce(t('Could not save your reading position.'), { assertive: true });
        failed.current = true;
      });
  }, [announce, format, id, t]);
  const sendRef = useRef(send);
  sendRef.current = send;

  const save = useCallback((place: NativePlace) => {
    if (!keeps) return;
    next.current = place;
    timer.current ??= setTimeout(() => sendRef.current(), SAVE_AFTER_MS);
  }, [keeps]);

  useEffect(() => {
    const leave = () => sendRef.current(true);
    window.addEventListener('pagehide', leave);
    return () => {
      window.removeEventListener('pagehide', leave);
      sendRef.current();
    };
  }, [id, format]);

  return { saved, save };
}
