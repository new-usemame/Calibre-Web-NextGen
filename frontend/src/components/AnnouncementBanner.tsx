import { useEffect, useState, type MouseEvent as ReactMouseEvent, type ReactNode } from 'react';
import { Library, LifeBuoy, ArrowUpRight, X } from 'lucide-react';
import { useT, type TFunction } from '../lib/i18n';
import { prioritizeAnnouncements } from '../lib/announcementQueue';
import { useDismissMyLibraryIntro, useMe, useUpdateNamedPreferences } from '../lib/queries';
import type { Me } from '../lib/api';
import { showsProjectSupport } from '../lib/permissions';
import { KofiMark, SUPPORT_URL } from './KofiMark';
import styles from './HelpBanner.module.css';

const DISMISS_KEY_PREFIX = 'cwng_banner_dismissed:';
const SUPPORT_ID = 'kofi-support-v1';
const SUPPORT_PITCH = "You've used Calibre-Web NextGen for a while now. It's free, and you can help keep it going.";
const SUPPORT_LINK_LABEL = 'How to help →';

type AnnouncementVariant = 'help' | 'support';
type AnnouncementClickAction = 'open-url-and-dismiss';

interface Announcement {
  id: string;
  priority: number;
  channel?: string;
  content: (t: TFunction, me?: Me | null) => ReactNode;
  variant: AnnouncementVariant;
  dismissLabel: string;
  legacyDismissKey?: string;
  clickAction?: AnnouncementClickAction;
  url?: string;
  eligible?: (me?: Me | null) => boolean;
  serverDismiss?: boolean;
  surfaceClass?: string;
}

/** Add future top-slot announcements here.
 *
 * The queue shows the highest-priority eligible entry. Channel-less entries all
 * remain eligible exactly as declared. For a recurring series, set `channel` and
 * APPEND its new entry after every older entry in that channel: the last-declared
 * entry is deterministically the only one allowed into the queue, regardless of
 * whether an older entry was dismissed. Do not replace or reuse its `id`.
 * Dismissal remains per-id, so dismissing `kofi-support-v1` will NOT pre-dismiss a
 * later `kofi-support-v2`; the new ID gets its own fresh showing and queues at its
 * own priority. */
const ANNOUNCEMENTS: readonly Announcement[] = [
  {
    id: 'library-intro-v1',
    priority: 300,
    variant: 'help',
    dismissLabel: 'Dismiss library introduction',
    serverDismiss: true,
    surfaceClass: styles.introSurface,
    eligible: (me) => !!me?.id && !me.role?.anonymous
      && me.library_mode === 'personal_library' && me.show_my_library_intro === true,
    content: (t, me) => (
      <>
        <span className={styles.iconChip} aria-hidden="true"><Library size={16} focusable={false} /></span>
        <span className={styles.introText}>
          <strong className={styles.introTitle}>{t('New: My Library')}</strong>
          <span className={styles.introBody}>
            {me?.role?.browse_global
              ? t('The shared library holds every book once — My Library is your own selection. Nothing is gone: every book, new arrivals included, is under Global Library in the menu.')
              : t('The shared library holds every book once — My Library is your own selection. Nothing is gone: your administrator manages what enters it.')}
          </span>
        </span>
      </>
    ),
  },
  {
    id: SUPPORT_ID,
    priority: 100,
    channel: 'kofi',
    variant: 'support',
    dismissLabel: 'Dismiss support message',
    legacyDismissKey: 'cwng_kofi_banner_dismissed_v1',
    clickAction: 'open-url-and-dismiss',
    url: SUPPORT_URL,
    // Asked once, of whoever runs the server, after a month (support_ask_due on the server).
    eligible: (me) => showsProjectSupport(me) && me?.support?.ask === true,
    content: (t) => (
      <>
        <span className={styles.supportIconWrap}><KofiMark /></span>
        <span className={`${styles.text} ${styles.supportText}`}>
          <span className={styles.pitch}>{t(SUPPORT_PITCH)}</span>
          <span className={styles.supportLink}>{t(SUPPORT_LINK_LABEL)}</span>
        </span>
      </>
    ),
  },
  {
    id: 'help-announcement-v1',
    priority: 200,
    variant: 'help',
    dismissLabel: 'Dismiss help announcement',
    legacyDismissKey: 'cwng_help_banner_dismissed_v1',
    content: (t) => (
      <>
        <span className={styles.iconWrap}>
          <LifeBuoy size={17} aria-hidden="true" focusable={false} />
        </span>
        <span className={styles.text}>
          {t('Need to report an issue? Try the new')} <span className={styles.helpTarget}><strong>{t('Help menu')}</strong>
          {/* The nudge belongs on this wrapper, NOT on the icon: in Chrome a
              transform animation targeting an SVG element cannot be composited
              and runs on the main thread on every route. See HelpBanner.module.css
              `.arrow`, and frontend/tests/unit/iconAnimationCompositing.test.ts
              which fails if the class moves back onto the SVG. */}
          <span className={styles.arrow}>
            <ArrowUpRight size={15} aria-hidden="true" focusable={false} />
          </span></span>
        </span>
      </>
    ),
  },
];

const PRIORITIZED_ANNOUNCEMENTS = prioritizeAnnouncements(ANNOUNCEMENTS);

function dismissalKey(id: string) {
  return `${DISMISS_KEY_PREFIX}${id}`;
}

function persistDismissal(id: string) {
  try { localStorage.setItem(dismissalKey(id), '1'); } catch { /* private mode */ }
}

function initialDismissals() {
  const dismissed = new Set<string>();

  for (const announcement of ANNOUNCEMENTS) {
    // Server-backed announcements deliberately ignore browser storage. The
    // account preference is the single source of truth across every device.
    if (announcement.serverDismiss) continue;
    try {
      const currentKeyDismissed = localStorage.getItem(dismissalKey(announcement.id)) === '1';
      const legacyKeyDismissed = announcement.legacyDismissKey
        ? localStorage.getItem(announcement.legacyDismissKey) === '1'
        : false;

      if (currentKeyDismissed || legacyKeyDismissed) {
        dismissed.add(announcement.id);
        if (!currentKeyDismissed && legacyKeyDismissed) persistDismissal(announcement.id);
      }
    } catch {
      // Storage can be unavailable in private mode; keep the in-memory queue usable.
    }
  }

  return dismissed;
}

export function AnnouncementBanner() {
  const t = useT();
  const me = useMe().data;
  const dismissIntro = useDismissMyLibraryIntro();
  const [dismissedIds, setDismissedIds] = useState(initialDismissals);
  const eligible = PRIORITIZED_ANNOUNCEMENTS.filter((item) => item.eligible?.(me) !== false);
  const announcement = eligible.find(({ id }) => !dismissedIds.has(id));

  // Closed here, now or in an earlier version: then it is closed for the account.
  const { mutate: savePreferences } = useUpdateNamedPreferences();
  const askClosed = me?.support?.ask === true && dismissedIds.has(SUPPORT_ID);
  useEffect(() => {
    if (askClosed) savePreferences({ support_ask_closed: true });
  }, [askClosed]);

  if (!announcement) return null;

  const dismiss = (restoreKeyboardFocus = false) => {
    const hasNextAnnouncement = eligible.some(
      ({ id }) => id !== announcement.id && !dismissedIds.has(id),
    );
    const finish = () => {
      if (!announcement.serverDismiss) persistDismissal(announcement.id);
      setDismissedIds((current) => new Set(current).add(announcement.id));
      if (restoreKeyboardFocus && !hasNextAnnouncement) {
        requestAnimationFrame(() => document.getElementById('main')?.focus());
      }
    };
    if (announcement.serverDismiss) {
      dismissIntro.mutate(undefined, { onSuccess: finish });
      return;
    }
    finish();
  };

  const activate = (event: ReactMouseEvent<HTMLAnchorElement>) => {
    if (announcement.clickAction !== 'open-url-and-dismiss' || !announcement.url) return;
    event.preventDefault();
    window.open(announcement.url, '_blank', 'noopener,noreferrer');
    dismiss(event.detail === 0);
  };

  const activateFromAuxClick = (event: ReactMouseEvent<HTMLAnchorElement>) => {
    if (event.button === 1) activate(event);
  };

  const content = announcement.content(t, me);
  const variantClass = announcement.variant === 'support' ? styles.supportBanner : '';
  const surfaceClass = announcement.surfaceClass ? ` ${announcement.surfaceClass}` : '';

  return (
    <div
      className={`${styles.banner} ${variantClass}`}
      role="status"
      data-announcement-id={announcement.id}
    >
      {announcement.clickAction === 'open-url-and-dismiss' && announcement.url ? (
        <a
          className={`${styles.bannerSurface}${surfaceClass} ${styles.clickableSurface}`}
          href={announcement.url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={activate}
          onAuxClick={activateFromAuxClick}
        >
          {content}
        </a>
      ) : (
        <div className={`${styles.bannerSurface}${surfaceClass}`}>{content}</div>
      )}
      <button
        type="button"
        className={styles.close}
        onClick={(event) => dismiss(event.detail === 0)}
        disabled={announcement.serverDismiss && dismissIntro.isPending}
        aria-label={t(announcement.dismissLabel)}
      >
        <X size={16} aria-hidden="true" focusable={false} />
      </button>
    </div>
  );
}
