/* Global screen-reader announcer (WCAG 2.2 SC 4.1.3 Status Messages).
 *
 * The audit's single most-repeated gap: async status changes — login failure,
 * save banners, validation errors, result counts, load-more — never reached
 * screen readers because nothing was in an aria-live region. This provides ONE
 * app-wide pair of live regions and a `useAnnouncer()` hook so any component can
 * announce without adding its own region.
 *
 *   const announce = useAnnouncer();
 *   announce(t('Saved.'));                       // polite (default)
 *   announce(t('Login failed.'), { assertive: true });  // interrupts
 *   announce(t('Saved.'), { show: true });       // also on screen
 *
 * `show: 'next page'` keeps it through the change of page that follows.
 * Use `show` when nothing else on the page tells a sighted reader what happened,
 * above all when an action failed.
 *
 * See ~/.claude/skills/CWNG_a11y/references/patterns.md → "Live-region announce".
 */
import { X } from 'lucide-react';
import { useLocation } from 'wouter';
import { useT } from '../i18n';
import styles from './announcer.module.css';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react';

export type AnnounceFn = (message: string, opts?: { assertive?: boolean; show?: boolean | 'next page' }) => void;

interface Shown { text: string; error: boolean; next?: boolean }

const NoticeContext = createContext<{ shown: Shown | null; close: () => void; leave: () => void }>({
  shown: null, close: () => {}, leave: () => {},
});

const AnnouncerContext = createContext<AnnounceFn>(() => {});

export function AnnouncerProvider({ children }: { children: ReactNode }) {
  const [polite, setPolite] = useState('');
  const [assertive, setAssertive] = useState('');
  const [shown, setShown] = useState<Shown | null>(null);
  const shownTimer = useRef<number | undefined>(undefined);
  const politeTimer = useRef<number | undefined>(undefined);
  const assertiveTimer = useRef<number | undefined>(undefined);

  const announce = useCallback<AnnounceFn>((message, opts) => {
    const [set, timer] = opts?.assertive
      ? [setAssertive, assertiveTimer]
      : [setPolite, politeTimer];
    // Clear first, then set after a tick: an identical consecutive message is a
    // no-op to the DOM and would NOT be re-announced otherwise.
    set('');
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => set(message), 60);
    if (opts?.show) {
      window.clearTimeout(shownTimer.current);
      setShown({ text: message, error: !!opts.assertive, next: opts.show === 'next page' });
      // A failure stays until it is closed: it can name books to look at.
      if (!opts.assertive) shownTimer.current = window.setTimeout(() => setShown(null), 8000);
    }
  }, []);

  const close = useCallback(() => setShown(null), []);
  // Decided in the update: the new page can render before the message made with it is there.
  const leave = useCallback(() => setShown((now) => (now?.next ? { ...now, next: false } : null)), []);

  return (
    <AnnouncerContext.Provider value={announce}>
      <NoticeContext.Provider value={{ shown, close, leave }}>{children}</NoticeContext.Provider>
      {/* Two regions: polite waits for a pause, assertive interrupts. Both
          aria-atomic so the full message is read, not just the diff. */}
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {polite}
      </div>
      <div aria-live="assertive" aria-atomic="true" role="alert" className="sr-only">
        {assertive}
      </div>
    </AnnouncerContext.Provider>
  );
}

/** Announce a status message to screen readers via the app-wide live regions. */
export function useAnnouncer(): AnnounceFn {
  return useContext(AnnouncerContext);
}

/** The on-screen copy of an announcement made with `show`. It sits inside the
 *  translated tree, unlike the provider. */
export function Notice() {
  const t = useT();
  const { shown, close, leave } = useContext(NoticeContext);
  const [location] = useLocation();
  // It is about the page it appeared on.
  const page = useRef(location);
  useEffect(() => {
    if (page.current === location) return;
    page.current = location;
    leave();
  }, [location, leave]);
  if (!shown) return null;
  return (
    <div className={`${styles.notice} ${shown.error ? styles.error : ''}`} data-testid="notice">
      {/* The live regions already say this. */}
      <p aria-hidden="true">{shown.text}</p>
      <button type="button" onClick={close} aria-label={t('Close')}>
        <X size={16} aria-hidden="true" focusable={false} />
      </button>
    </div>
  );
}
