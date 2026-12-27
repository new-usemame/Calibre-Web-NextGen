import { BookReview } from '../components/BookReview';
import { PersonalRating } from '../components/PersonalRating';
import { useState, useEffect, useLayoutEffect, useRef, useCallback, Fragment } from 'react';
import { Link, useParams, useLocation } from 'wouter';
import {
  Copy, Download, Pencil, Star, Archive, EyeOff, Eye, Send, Highlighter, Image as ImageIcon,
  Plus, X, BookOpen, BookCheck, BookPlus, BookX, RotateCcw, Glasses, Trash2, RefreshCw,
  TabletSmartphone, Usb, Check, Settings, Upload as UploadIcon, ChevronDown, Wrench, UserPlus,
} from 'lucide-react';
import {
  useBook, useToggleRead, useStopReading, useClearReadingPosition, useSetReadingStatus, useToggleFavorite, useToggleArchived, useToggleHidden,
  useSendToEreader, useMe, useAccount, useUpdateMetadata, useDeleteBook, useReloadMetadata,
  useBookShelves, useShelves, useKoboTwoWayAnnotations, selectKoboTwoWayBook,
  useAddToMyLibrary, useMyLibraryRemovalImpact, useRemoveFromMyLibrary,
  useActiveDeliveryDevices, useQueueDeviceDelivery, useOtherEreaders,
  useDeleteFormat, useConvertFormat, useAddFormat, useConversionTask, useAdminUsers, useChangeManagedLibrary,
} from '../lib/queries';
import { useDevices, useDeviceSources } from '../lib/device';
import { authorityLabel, opaqueLabel } from '../lib/koboTwoWay';
import { MetadataTypeahead } from '../components/MetadataTypeahead';
import { Pill } from '../components/Pill';
import { AddToShelf } from '../components/AddToShelf';
import { Menu, type MenuSectionDef } from '../components/Menu';
import { StarRating } from '../components/StarRating';
import { MoreByAuthor } from '../components/MoreByAuthor';
import { HierarchicalMetadataValue } from '../components/HierarchicalMetadataValue';
import { AUTHOR_SEPARATOR } from '../lib/authors';
import { SpinnerCentered, Spinner } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import type { ReadingStatus, CustomColumn, CustomColumnValue, EntityRef, DeliveryDevice, OtherEreader } from '../lib/api';
import { apiGet, ApiError, apiPost, resourceUrl, resourceSrcSet, TASK_FAILED, TASK_FINISHED, TASK_ENDED, TASK_CANCELLED } from '../lib/api';
import { useT, useI18n } from '../lib/i18n';
import { formatCustomColumnDate, formatPublishedDate } from '../lib/customColumnDisplay';
import { getPrimaryReadTarget, getReadTargets, withLookupMode } from '../lib/readerTarget';
import { hasRecipients, splitAddresses, toggleRecipients } from '../lib/sendRecipients';
import {
  canDeleteBooks, canDownloadBooks, canEditBookCover, canReadBooks, canUploadBooks,
} from '../lib/permissions';
import { PageLayout } from '../components/PageLayout';
import { KeepOnDevice, KeptNote, useKeepOnDevice } from '../components/KeepOnDevice';
import { formatBytes } from '../lib/formatBytes';
import styles from './BookDetail.module.css';
import { useCardActionsHidden } from '../lib/useCardActionsHidden';
import { useReadingTagsHidden } from '../lib/useReadingTagsHidden';
import { useShelfBadgesHidden } from '../lib/useShelfBadgesHidden';
import { BookUserNotices } from '../components/UserNotices';
import { backTarget } from '../lib/backLink';
import { useAnnouncer } from '../lib/a11y/announcer';
import { managedLibraryFailureReason, managedLibrarySummary } from '../lib/bulkRemoval';
import { useMediaQuery } from '../lib/useMediaQuery';
import { copyText } from '../lib/clipboard';

/* `fetchpriority` is a plain DOM attribute. react-dom 18.3 has no knowledge of
   it, so the camelCase `fetchPriority` that @types/react declares would trip its
   "React does not recognize the prop" development warning — it still renders,
   because setAttribute lowercases the name, but the warning is noise. Spelling
   it the way the DOM does avoids that. It is declared with its own type rather
   than asserted to be ImgHTMLAttributes, because it demonstrably is NOT one of
   those attributes in these typings — that is the whole reason this exists.
   Spreading a typed variable (not an inline literal) is what keeps TS happy.
   Drop the indirection on the React 19 upgrade, which knows the attribute. */
type LowercaseFetchPriority = { fetchpriority: 'high' | 'low' | 'auto' };
const COVER_PRIORITY: LowercaseFetchPriority = { fetchpriority: 'high' };
const BOOK_DETAIL_NARROW_QUERY = '(max-width: 700px)';

function formatDate(date: string): string {
  const d = new Date(date);
  if (!isNaN(d.getTime())) {
    return d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
  }
  return date;
}

function formatCustomValue(column: CustomColumn, entry: CustomColumnValue, yes: string, no: string, locale: string): string {
  const value = entry.value;
  if (value === null || value === undefined) return '';
  if (column.datatype === 'bool') return value ? yes : no;
  if (column.datatype === 'datetime' && typeof value === 'string') return formatCustomColumnDate(value, locale, { year: 'numeric', month: 'long', day: 'numeric' });
  if (column.datatype === 'rating' && typeof value === 'number') return `${value / 2}/5`;
  if ((column.datatype === 'int' || column.datatype === 'float') && typeof value === 'number') {
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: column.datatype === 'float' ? 2 : 0 }).format(value);
  }
  return String(value);
}

// Formats the in-browser reader can open. EPUB/KEPUB use the SPA's epub.js
// reader; the rest (PDF, comics, plain text, DjVu, audiobooks) open in the
// server's format-specific reader at read_url — so every readable format the
// library supports is reachable from the SPA, not just EPUB.
interface SendPanelProps {
  formats: string[];
  pending: boolean;
  banner: { ok: boolean; text: string } | null;
  /** User's saved e-reader address, used to prefill the recipient field (#715). */
  defaultEmail: string;
  /** Other users' eReaders an admin can add to the recipients (#2296). */
  otherEreaders: OtherEreader[];
  onSend: (format: string, convert: boolean, emails: string) => void;
  onClose: () => void;
}

/** Compact send-to-e-reader form: pick a format, optionally convert, optionally
 *  override the recipient(s). The recipient field is prefilled with the user's
 *  saved e-reader address (#715 — previously the field was blank with only a
 *  "blank = your e-reader email" hint, so users thought the address was lost).
 *  Empty recipient still falls back to the saved address server-side. */
function SendPanel({ formats, pending, banner, defaultEmail, otherEreaders, onSend, onClose }: SendPanelProps) {
  const t = useT();
  const [format, setFormat] = useState(formats[0] ?? '');
  const [convert, setConvert] = useState(false);
  const [emails, setEmails] = useState(defaultEmail);
  const dirty = useRef(false);
  // Several saved addresses get a tickbox each (#1763), all ticked to start so
  // the default is still "send to everything saved". With one address the
  // field alone is enough, as before.
  const savedAddresses = splitAddresses(defaultEmail);
  const manySaved = savedAddresses.length > 1;
  // The account query (which serves kindle_mail) may resolve after the panel
  // first mounts; keep seeding the saved address until the user edits the field.
  useEffect(() => {
    if (!dirty.current && defaultEmail) setEmails(defaultEmail);
  }, [defaultEmail]);
  return (
    <div id="book-send-ereader" className={styles.sendPanel} onKeyDown={(event) => {
      if (event.key === 'Escape') { event.stopPropagation(); onClose(); }
    }}>
      <div className={styles.sendRow}>
        <label className={styles.sendField}>
          <span>{t('Format')}</span>
          <select value={format} onChange={(e) => setFormat(e.target.value)}>
            {formats.map((f) => <option key={f} value={f}>{f.toUpperCase()}</option>)}
          </select>
        </label>
        <label className={styles.sendField}>
          <span>{t('Recipient(s)')}</span>
          <input
            type="text" value={emails}
            placeholder={defaultEmail || 'a@kindle.com, b@kindle.com'}
            onChange={(e) => { dirty.current = true; setEmails(e.target.value); }}
          />
          {defaultEmail && (
            <small className={styles.sendHint}>
              {t('Your saved e-reader address is shown — change it for this send only.')}
            </small>
          )}
        </label>
      </div>
      {/* Each saved address as a tickbox, editing the recipient field above
          (#1763); type into the field to also send to an address not saved. */}
      {manySaved && (
        <fieldset className={styles.sendOthers} data-testid="send-saved-ereaders">
          <legend>{t('Saved e-reader addresses:')}</legend>
          {savedAddresses.map((address) => (
            <label key={address} className={styles.sendConvert}>
              <input
                type="checkbox"
                checked={hasRecipients(emails, [address])}
                onChange={(e) => {
                  dirty.current = true;
                  setEmails(toggleRecipients(emails, [address], e.target.checked));
                }}
              />
              <span className={styles.sendAddress}>{address}</span>
            </label>
          ))}
        </fieldset>
      )}
      {/* Admin-only (the server lists nobody for anyone else): tick another
          user's eReader to add it to the recipients above (#2296, fork #276). */}
      {otherEreaders.length > 0 && (
        <fieldset className={styles.sendOthers} data-testid="send-other-ereaders">
          <legend>{t("Other users' eReaders:")}</legend>
          {otherEreaders.map((other) => (
            <label key={other.id} className={styles.sendConvert}>
              <input
                type="checkbox"
                checked={hasRecipients(emails, other.emails)}
                onChange={(e) => {
                  dirty.current = true;
                  setEmails(toggleRecipients(emails, other.emails, e.target.checked));
                }}
              />
              {other.name} <span className={styles.sendHint}>({other.emails.join(', ')})</span>
            </label>
          ))}
        </fieldset>
      )}
      <div className={styles.sendActions}>
        <label className={styles.sendConvert}>
          <input type="checkbox" checked={convert} onChange={(e) => setConvert(e.target.checked)} />
          {t('Convert before sending')}
        </label>
        <button
          className={styles.actionPrimary}
          // An empty field means "your saved address" to the server, which with
          // several saved would send to all of them — not what unticking every
          // box means, so nothing to send until one is ticked or typed.
          disabled={pending || !format || (manySaved && !emails.trim())}
          onClick={() => onSend(format, convert, emails.trim())}
        >
          {pending ? t('Sending…') : t('Send')}
        </button>
      </div>
      <p className={banner ? (banner.ok ? styles.sendOk : styles.sendErr) : undefined} role="status">{banner?.text}</p>
    </div>
  );
}

interface DeviceSendPanelProps {
  devices: DeliveryDevice[];
  pending: boolean;
  banner: { ok: boolean; text: string } | null;
  onSend: (device: string) => void;
}

/** Pull delivery is intentionally separate from e-mail sending: the selected
 * reader collects this queue on its own next sync, even through a reverse proxy. */
function DeviceSendPanel({ devices, pending, banner, onSend }: DeviceSendPanelProps) {
  const t = useT();
  const [device, setDevice] = useState(devices[0]?.public_id ?? '');
  const hintId = 'device-delivery-hint';
  useEffect(() => {
    if (!devices.some((item) => item.public_id === device)) {
      setDevice(devices[0]?.public_id ?? '');
    }
  }, [devices, device]);
  return (
    <div id="device-send-panel" className={styles.sendPanel} data-testid="device-send-panel">
      <label className={styles.sendField}>
        <span>{t('Device')}</span>
        <select value={device} aria-describedby={hintId}
          onChange={(event) => setDevice(event.target.value)}>
          <option value="" disabled>{t('Choose a device')}</option>
          {devices.map((item) => (
            <option key={item.public_id} value={item.public_id}>{item.label}</option>
          ))}
        </select>
      </label>
      <p id={hintId} className={styles.sendHint}>{t("Collects on the device's next sync.")}</p>
      <div className={styles.sendActions}>
        <button type="button" className={`${styles.actionPrimary} ${styles.deviceSendButton}`}
          disabled={pending || !device} onClick={() => onSend(device)}>
          {pending ? t('Queueing…') : t('Send to device')}
        </button>
      </div>
      <p className={banner ? (banner.ok ? styles.sendOk : styles.sendErr) : undefined}
        role="status" aria-live="polite">{banner?.text}</p>
    </div>
  );
}

/** Inline tag add/remove on the book page (fork #572), so you can tweak a book's
 *  tags without opening the full editor and hand-editing a comma-separated string.
 *  The /metadata endpoint has replace semantics for `tags`, so each change rebuilds
 *  the whole comma-separated string from the book's current tags. Non-editors see
 *  the original read-only linked pills. */
function TagEditor({ bookId, tags, canEdit }:
  { bookId: number; tags: EntityRef[]; canEdit: boolean }) {
  const t = useT();
  const update = useUpdateMetadata(bookId);
  const [adding, setAdding] = useState(false);
  const [input, setInput] = useState('');
  const [expanded, setExpanded] = useState(false);
  const narrowLayout = useMediaQuery(BOOK_DETAIL_NARROW_QUERY);
  const collapsedTagLimit = narrowLayout ? 8 : 20;
  const hasMore = tags.length - collapsedTagLimit >= 3;
  const visibleTags = expanded || !hasMore ? tags : tags.slice(0, collapsedTagLimit);

  const names = tags.map((tg) => tg.name);
  const apply = (next: string[]) => update.mutate({ tags: next.join(', ') });
  const removeTag = (name: string) => apply(names.filter((n) => n !== name));
  const addTag = () => {
    const v = input.trim();
    if (!v) { setAdding(false); return; }
    // Case-insensitive dedupe — don't re-add an existing tag.
    if (!names.some((n) => n.toLowerCase() === v.toLowerCase())) apply([...names, v]);
    setInput('');
    setAdding(false);
  };

  if (!canEdit) {
    if (tags.length === 0) return null;
    return (
      <div className={styles.tags} id="book-tags">
        {visibleTags.map((tag) => (
          <Link key={tag.id} href={`/tags/${tag.id}`} className={styles.tagLink}>
            <Pill>{tag.name}</Pill>
          </Link>
        ))}
        {hasMore && (
          <button type="button" className={styles.tagsDisclosure}
            aria-expanded={expanded} aria-controls="book-tags"
            onClick={() => setExpanded((value) => !value)}>
            {expanded ? t('Show fewer tags') : t('Show all {count} tags', { count: tags.length })}
          </button>
        )}
      </div>
    );
  }

  return (
    <div className={styles.tags} id="book-tags">
      {visibleTags.map((tag) => (
        <span key={tag.id} className={styles.tagChip}>
          <Link href={`/tags/${tag.id}`} className={styles.tagChipLink}>{tag.name}</Link>
          <button
            type="button"
            className={styles.tagRemove}
            aria-label={t('Remove tag {name}', { name: tag.name })}
            title={t('Remove tag')}
            disabled={update.isPending}
            onClick={() => removeTag(tag.name)}
          >
            <X size={12} strokeWidth={2.5} />
          </button>
        </span>
      ))}
      {hasMore && (
        <button type="button" className={styles.tagsDisclosure}
          aria-expanded={expanded} aria-controls="book-tags"
          onClick={() => setExpanded((value) => !value)}>
          {expanded ? t('Show fewer tags') : t('Show all {count} tags', { count: tags.length })}
        </button>
      )}
      {adding ? (
        <span className={styles.tagAddRow}>
          {/* Suggests tags the library already has, so quick-add stops minting
              near-duplicates from typos (#741, #572). The full editor got this
              in #741; this field was left on a bare input, which is what both
              reporters came back about. Enter/Escape stay ours — the combobox
              hands on any key it did not consume, so arrow-key navigation
              through the suggestions still works. */}
          <MetadataTypeahead
            field="tags"
            multi={false}
            value={input}
            onChange={setInput}
            excludeValues={names}
            inputClassName={styles.tagAddInput}
            placeholder={t('New tag')}
            aria-label={t('Add tag')}
            autoFocus
            disabled={update.isPending}
            onKeyDown={(e) => {
              if (e.key === 'Enter') { e.preventDefault(); addTag(); }
              else if (e.key === 'Escape') { setInput(''); setAdding(false); }
            }}
            onBlur={addTag}
          />
          {update.isPending && <Spinner size={13} />}
        </span>
      ) : (
        <button
          type="button"
          className={styles.tagAddBtn}
          disabled={update.isPending}
          onClick={() => setAdding(true)}
        >
          <Plus size={13} strokeWidth={2.5} /> {t('Add tag')}
        </button>
      )}
    </div>
  );
}

/** The long-form description: clamped to ~5 lines with a bottom fade when the
 *  text actually overflows, with a quiet Show more/Show less toggle directly
 *  under it. The HTML keeps the existing sanitised render path; the clamp is
 *  just line-clamp on the container. Expansion is session-local state — it
 *  never persists, and resets when the page switches books. */
function DescriptionBlock({ html, bookId }: { html: string; bookId: number }) {
  const t = useT();
  const ref = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [clampable, setClampable] = useState(false);

  useEffect(() => { setExpanded(false); }, [bookId]);

  /* line-clamp truncates the box itself, so on a clamped element scrollHeight
     === clientHeight and "does it overflow?" is unanswerable from the outside.
     Measure with the clamp removed instead, inside one synchronous block — no
     paint can intervene. Runs before first paint (layout effect) and on every
     resize (a width change can re-wrap text across the five-line mark either
     way, so the button appears and disappears honestly). */
  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const line = parseFloat(getComputedStyle(el).lineHeight);
    if (!line || Number.isNaN(line)) return;
    const wasClamped = el.classList.contains(styles.descriptionClamped);
    if (wasClamped) el.classList.remove(styles.descriptionClamped);
    const overflows = el.scrollHeight > line * 5 + 2;
    if (wasClamped) el.classList.add(styles.descriptionClamped);
    setClampable(overflows);
  }, []);

  useLayoutEffect(measure, [measure, html]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [measure]);

  const clamped = clampable && !expanded;
  return (
    <div className={styles.descriptionBlock}>
      <div
        ref={ref}
        className={clamped ? `${styles.description} ${styles.descriptionClamped}` : styles.description}
        dir="auto"
        data-testid="book-description"
        // description_html is sanitized server-side in serialize_book_detail
        // (cps/clean_html.clean_string — bleach/nh3 allowlist, same as the
        // legacy templates), so it is safe to render here.
        // eslint-disable-next-line react/no-danger
        dangerouslySetInnerHTML={{ __html: html }}
      />
      {clampable && (
        <button
          type="button"
          className={styles.showMore}
          aria-expanded={expanded}
          data-testid="description-toggle"
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded ? t('Show less') : t('Show more')}
        </button>
      )}
    </div>
  );
}

function CopyBookUuid({ uuid }: { uuid: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const [status, setStatus] = useState<'idle' | 'copied' | 'error'>('idle');
  const copy = async () => {
    setStatus('idle');
    try {
      await copyText(uuid);
      setStatus('copied');
      announce(t('Copied to clipboard.'));
    } catch {
      setStatus('error');
    }
  };
  return (
    <dd className={`${styles.metaValue} ${styles.uuid}`}>
      <code className={styles.uuidValue}>{uuid}</code>
      <button type="button" className={styles.fileAction} onClick={() => void copy()}>
        <Copy size={16} aria-hidden="true" focusable={false} />
        {status === 'copied' ? t('Copied') : t('Copy UUID')}
      </button>
      {status === 'error' && <span role="alert">{t('Could not copy. Select the UUID and copy it manually.')}</span>}
    </dd>
  );
}

export function BookDetail() {
  const [cardActionsHidden] = useCardActionsHidden();
  const [readingTagsHidden] = useReadingTagsHidden();
  const [shelfBadgesHidden] = useShelfBadgesHidden();
  const t = useT();
  const announce = useAnnouncer();
  const { locale } = useI18n();
  const params = useParams<{ id: string }>();
  const id = params.id;

  const { data: book, isLoading, error } = useBook(id);
  const me = useMe().data;
  const isAdmin = !!me?.role?.admin;
  const managedUsers = (useAdminUsers(isAdmin).data?.items ?? [])
    .filter((user) => isAdmin && user.library_mode === 'personal_library' && user.id !== me?.id);
  const changeManaged = useChangeManagedLibrary();
  const selectionMode = me?.library_mode === 'personal_library';
  const inLibrary = !!book && (!selectionMode || book.in_my_library !== false);
  // A book on a public shelf can be read and downloaded, and carries the
  // reader's own notes and progress, without personal membership. Membership
  // actions (shelves, favorites, archive, removal) still require inLibrary.
  const canAccessBook = inLibrary || book?.accessible_via_public_shelf === true;
  const keep = useKeepOnDevice(book?.id ?? 0);
  // The cover editor needs the library cover (editors) or a private cover the
  // server keeps for this book; a public shelf alone grants neither.
  const canEditCover = canEditBookCover(me, inLibrary);
  const toggleRead = useToggleRead(id);
  const stopReading = useStopReading(id);
  const clearPosition = useClearReadingPosition(id);
  const setReadingStatus = useSetReadingStatus(id);
  const resetReadingStatus = setReadingStatus.reset;
  useEffect(() => { resetReadingStatus(); }, [id, resetReadingStatus]);
  const toggleFavorite = useToggleFavorite(id);
  const toggleArchived = useToggleArchived(id);
  const toggleHidden = useToggleHidden(id);
  const sendToEreader = useSendToEreader(id);
  const queueDeviceDelivery = useQueueDeviceDelivery(id);
  const deleteBook = useDeleteBook(id);
  const reloadMetadata = useReloadMetadata(id);
  const addToLibrary = useAddToMyLibrary();
  const removalImpact = useMyLibraryRemovalImpact();
  const removeFromLibrary = useRemoveFromMyLibrary();
  const [location, navigate] = useLocation();
  const deliveryDevices = useActiveDeliveryDevices(
    inLibrary && !!me && !me.role?.anonymous && !!me.role?.download,
  );
  /* Stage 0 two-way sync state (read-only; manage it on Account). Renders as a
     row in the metadata list below. */
  const twoWay = useKoboTwoWayAnnotations({
    enabled: inLibrary && !!me && !me.role?.anonymous && !!me.features?.kobo_two_way_annotations,
  });
  const bookBackTarget = backTarget(location);
  // The send-to-e-reader button only renders when mail is configured + the user
  // can download, so defer the account fetch (which carries the saved e-reader
  // address used to prefill the recipient field, #715) until that's possible.
  const canSend = inLibrary && !!me?.features?.mail_configured && !!me?.role?.download &&
    !me?.role?.anonymous && (book?.formats.length ?? 0) > 0;
  const savedEreader = useAccount({ enabled: canSend }).data?.kindle_mail ?? '';
  const formatsKey = JSON.stringify(book?.formats.map((format) => format.format) ?? []);
  const [sendSession, setSendSession] = useState<{ bookId: string; userId: number; formatsKey: string } | null>(null);
  const sendOpen = canSend && sendSession?.bookId === id && sendSession.userId === me?.id && sendSession.formatsKey === formatsKey;
  // A draft and its async results belong to the book/account that opened it.
  // A disabled query still retains cached data, so gate recipient data too.
  const activeSendSession = useRef(sendSession);
  activeSendSession.current = sendOpen ? sendSession : null;
  const otherEreadersData = useOtherEreaders(sendOpen && !!me?.role?.admin).data;
  const otherEreaders = sendOpen && me?.role?.admin ? otherEreadersData?.others ?? [] : [];
  const [sendBanner, setSendBanner] = useState<{ ok: boolean; text: string } | null>(null);
  const sendTriggerRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (sendSession && !sendOpen) { setSendSession(null); setSendBanner(null); }
  }, [sendSession, sendOpen]);
  const toggleSendPanel = () => {
    if (!canSend || !me) return;
    setSendSession(sendOpen ? null : { bookId: id, userId: me.id, formatsKey });
    setSendBanner(null);
  };
  const [deviceSendOpen, setDeviceSendOpen] = useState(false);
  const [deviceSendBanner, setDeviceSendBanner] = useState<{ ok: boolean; text: string } | null>(null);
  // Send the book to a device plugged in over USB. The connections and the lists of what is on each
  // device live in the app shell, so this page only asks "is it there?" and "send it".
  const devices = useDevices();
  // A kind with nothing connected yet still gets a button: it opens the browser's device chooser.
  const unconnectedSources = useDeviceSources().filter((s) => !devices.some((d) => d.kind === s.kind));
  const [usbSending, setUsbSending] = useState<{ key: string; label: string } | null>(null);
  const [usbBanner, setUsbBanner] = useState<{ ok: boolean; text: string } | null>(null);
  const usbPhaseLabels: Record<string, string> = {
    connecting: t('Connecting…'), preparing: t('Preparing…'), downloading: t('Downloading…'), sending: t('Sending…'),
  };
  /** `key` names the button that is working; `go` connects the device when needed and sends to it. */
  const sendOverUsb = async (
    key: string,
    go: (phase: (key: string) => void) => Promise<{ name: string; format: string } | null>,
    describe: (err: unknown) => string | null,
  ) => {
    if (!book) return;
    setUsbBanner(null);
    const phase = (step: string) => setUsbSending({ key, label: usbPhaseLabels[step] ?? step });
    try {
      const result = await go(phase);
      if (!result) return; // closed the device chooser
      setUsbBanner({
        ok: true,
        text: t('Sent to {name} as {format}. Eject it here, then unplug it to see the book.', result),
      });
    } catch (err) {
      const message = describe(err);
      if (message === null) return; // closing the device chooser is a choice, not a failure
      setUsbBanner({ ok: false, text: err instanceof ApiError ? err.message : message || t('Could not send to the device.') });
    } finally {
      setUsbSending(null);
    }
  };
  /* Panels opened from the gear menu need a scroll nudge: the menu item's click
     doesn't pull the page to the row the way the old in-row button's click did,
     so a panel could open under the sticky TopBar or below the fold. 'nearest'
     scrolls only when the panel isn't already fully visible. */
  const sendPanelWrapRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!sendOpen && !deviceSendOpen) return;
    sendPanelWrapRef.current?.scrollIntoView({ block: 'nearest' });
  }, [sendOpen, deviceSendOpen]);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [reloadMessage, setReloadMessage] = useState('');
  // Shelf membership for the metadata list (#1254). Both queries are already
  // in flight for the always-rendered AddToShelf popover below and share its
  // cache keys, so reading them here costs no extra request.
  const shelfMembership = useBookShelves(id, { enabled: inLibrary }).data;
  const visibleShelves = useShelves({ enabled: inLibrary }).data;

  // The title belongs to the cover here, so the page brings its own.
  const layout = { ownTitle: true, back: {
    href: bookBackTarget.href, label: bookBackTarget.isOrigin ? t('← Back') : t('← Library'), chevron: false,
  } } as const;
  if (isLoading) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  if (error || !book) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={error instanceof Error ? error.message : t('Book not found.')} />
      </PageLayout>
    );
  }

  const readLabel = !book.web_progress || book.read ? t('Read now')
    : `${t('Continue reading')} · ${Math.max(1, Math.round(book.web_progress))}%`;
  // Every format the browser can open. With more than one, "Read now" becomes
  // a split button: the main part keeps opening the default target and the
  // chevron lists the others. With one, the plain button below stays as is.
  const readable = canReadBooks(me);
  const formats = book.formats.map((file) => file.format);
  const primaryReadTarget = getPrimaryReadTarget(book.id, formats, readable);
  const readTargets = getReadTargets(book.id, formats, readable);
  const hasOtherReadTarget = readTargets.some((target) => target.href !== primaryReadTarget);

  const readFormatSections: MenuSectionDef[] = [{
    id: 'read-formats',
    items: readTargets.map((target) => ({
      id: `read-${target.format}`,
      label: target.format.toUpperCase(),
      to: target.href,
      testId: `read-format-${target.format}`,
    })),
  }];

  // The membership endpoint returns ids only, and both it and the shelf list
  // apply the same server-side visibility filter (own shelves + public ones),
  // so every id here resolves to a name the caller is allowed to see.
  const onShelfIds = new Set(shelfMembership?.shelf_ids ?? []);
  const bookShelves = (visibleShelves?.items ?? []).filter((s) => onShelfIds.has(s.id));

  const requestDeleteBook = () => {
    if (deleteBook.isPending) return;
    if (!window.confirm(
      t('Delete "{title}" from the global library? The book and all its files are permanently erased for every member. This cannot be undone.', { title: book.title })
    )) return;
    setDeleteError(null);
    deleteBook.mutate(undefined, {
      onSuccess: (result) => {
        if (result?.warning) window.alert(result.warning.message);
        navigate('/');
      },
      onError: (err) =>
        setDeleteError(err instanceof ApiError ? err.message : t('Could not delete this book.')),
    });
  };

  const removeMembership = () => {
    removalImpact.mutate(book.id, {
      onSuccess: (impact) => {
        const lines = [t('Remove "{title}" from your library?', { title: book.title }), '',
          t('It leaves your library and your OPDS feed.'),
          t("If you use Kobo's built-in sync, it also leaves your Kobo at its next sync. Other e-readers keep downloaded copies, and KOReader progress sync keeps working.")];
        if (impact.affected_shelves.length) lines.push(t('It also leaves these shelves: {shelves}.', { shelves: impact.affected_shelves.join(', ') }));
        lines.push(t('Nothing is deleted: the book stays in the global library, and your highlights, notes and reading progress are kept.'));
        lines.push(me?.role?.browse_global ? t('You can add it back any time from the global library.') : t('Only an administrator can add it back.'));
        if (!window.confirm(lines.join('\n'))) return;
        removeFromLibrary.mutate(book.id, {
          onSuccess: () => announce(t('Removed from your library')),
          onError: () => announce(t('Could not remove the book. Please try again.'), { assertive: true }),
        });
      },
      onError: () => announce(t('Could not remove the book. Please try again.'), { assertive: true }),
    });
  };

  const requestReloadMetadata = () => {
    if (reloadMetadata.isPending) return;
    // Destructive: reload overwrites whatever the user curated here with what
    // the file on disk says, and there is no undo. Every other destructive
    // action in the SPA confirms first (#1496, @JamesHACS).
    if (!window.confirm(
      t('Reload metadata for "{title}" from the file on disk? Any title, author or series you edited here is replaced by what the file contains. This cannot be undone.', { title: book.title })
    )) return;
    setReloadMessage('');
    reloadMetadata.mutate(undefined, {
      onSuccess: (result) => setReloadMessage(result.message),
      onError: (err) => setReloadMessage(err instanceof ApiError ? err.message : t('Could not reload metadata')),
    });
  };

  /* The "More actions" gear menu — every book action that is not one of the
     visible controls (Read now, Open without saving progress, Add to shelf, favorite, personal membership
     removal, and the gear itself). Edit metadata and Edit cover stay listed
     even though one of them is also the row's visible edit action.
     Labels name the ACTION performed (state-aware), per the cleanup brief:
     today's "In your library" state chip becomes "Remove from library". */
  const menuItems: MenuSectionDef['items'] = [];
  if (canAccessBook && book.in_progress && !me?.role?.anonymous) {
    menuItems.push({
      id: 'stop-reading', label: t('Remove from Currently Reading'),
      icon: <BookX size={15} />, disabled: stopReading.isPending,
      onSelect: () => stopReading.mutate(undefined, {
        onSuccess: () => announce(t('Removed from Currently Reading.')),
        onError: () => announce(t('Could not remove this book from Currently Reading.'), { assertive: true }),
      }), testId: 'menu-stop-reading',
    });
  }
  if (canAccessBook && !me?.role?.anonymous) {
    menuItems.push({
      id: 'clear-position', label: t('Clear reading position'),
      icon: <RotateCcw size={15} />, disabled: clearPosition.isPending,
      onSelect: () => {
        if (!window.confirm(t('Clear your saved reading position for "{title}" in the web reader, on your Kobo and in KOReader? Your read status is not changed. A device that still holds its own position can send it back the next time it syncs.', { title: book.title }))) return;
        clearPosition.mutate(undefined, {
          onSuccess: () => announce(t('Reading position cleared.')),
          onError: () => announce(t('Could not clear the reading position.'), { assertive: true }),
        });
      }, testId: 'menu-clear-position',
    });
  }
  if (inLibrary && !me?.role?.anonymous) {
    menuItems.push({
      id: 'read-toggle',
      label: book.read ? t('Mark as unread') : t('Mark as read'),
      icon: book.read ? <BookOpen size={15} /> : <BookCheck size={15} />,
      disabled: toggleRead.isPending,
      onSelect: () => toggleRead.mutate(!book.read),
      testId: 'menu-read-toggle',
    });
    menuItems.push({
      id: 'archive-toggle',
      label: book.archived ? t('Unarchive') : t('Archive'),
      icon: <Archive size={15} />,
      disabled: toggleArchived.isPending,
      onSelect: () => toggleArchived.mutate(),
      testId: 'archive-book-toggle',
    });
    /* Personal action, deliberately outside the delete-role gate. Guest sessions
       cannot own hidden state, so never offer them a control that returns 401. */
    if (!me?.role?.anonymous && (me?.features?.hide_books || book.hidden)) {
      menuItems.push({
        id: 'hide-toggle',
        label: book.hidden ? t('Unhide') : t('Hide'),
        icon: book.hidden ? <Eye size={15} /> : <EyeOff size={15} />,
        disabled: toggleHidden.isPending,
        onSelect: () => toggleHidden.mutate(!book.hidden),
        testId: 'hide-book-toggle',
      });
    }
  }
  if (canSend && book.formats.length > 0) {
    menuItems.push({
      id: 'send-ereader',
      label: t('Send to e-reader'),
      icon: <Send size={15} />,
      onSelect: toggleSendPanel,
    });
  }
  if (inLibrary && me?.role?.download && book.formats.length > 0 && (deliveryDevices.data?.devices.length ?? 0) > 0) {
    menuItems.push({
      id: 'send-device',
      label: t('Send to device'),
      icon: <TabletSmartphone size={15} />,
      onSelect: () => { setDeviceSendOpen((v) => !v); setDeviceSendBanner(null); },
    });
  }
  if (keep && canAccessBook && canDownloadBooks(me) && formats.some((format) => format.toLowerCase() === 'epub')) {
    menuItems.push({
      id: 'keep-on-device', label: keep.label, icon: keep.icon, disabled: keep.busy, onSelect: () => { void keep.change(); },
    });
  }
  for (const device of devices) {
    const matches = device.entries.filter((entry) => entry.book?.id === book.id);
    if (matches.length !== 1) continue;
    const [entry] = matches;
    const name = device.name || device.label;
    menuItems.push({
      id: `remove-from-${device.id}`,
      label: t('Remove from {name}', { name }),
      icon: <Usb size={15} />,
      danger: true,
      disabled: usbSending !== null || device.busy !== null,
      onSelect: () => {
        const file = entry.folder ? `${entry.folder}/${entry.name}` : entry.name;
        if (!window.confirm(t('Permanently delete "{file}" from {name}?', { file, name }))) return;
        setUsbBanner(null);
        device.remove(entry).then(
          () => announce(t('Removed from {name}.', { name })),
          (err) => {
            const message = device.describeError(err);
            if (message !== null) setUsbBanner({ ok: false, text: message || t('Could not remove this book from the device.') });
          },
        );
      },
      testId: `menu-remove-from-${device.kind}`,
    });
  }
  if (me?.role?.edit) {
    menuItems.push({
      id: 'reload-metadata',
      label: reloadMetadata.isPending ? t('Reloading…') : t('Reload metadata from disk'),
      icon: <RefreshCw size={15} />,
      disabled: reloadMetadata.isPending,
      onSelect: requestReloadMetadata,
    });
  }
  if (selectionMode) {
    if (!inLibrary && me?.role?.browse_global) {
      menuItems.push({
        id: 'add-to-library',
        label: t('Add to library'),
        icon: <BookPlus size={15} />,
        disabled: addToLibrary.isPending,
        onSelect: () => addToLibrary.mutate(book.id, {
          onSuccess: () => announce(t('Added to your library')),
          onError: () => announce(t('Could not add the book. Please try again.'), { assertive: true }),
        }),
        testId: 'menu-add-to-library',
      });
    } else if (!inLibrary) {
      // Not addable by this user: show the current state, disabled. A book
      // already in the library needs no entry here; its removal is the
      // visible "Remove from my library" button.
      menuItems.push({ id: 'not-in-library', label: t('Not in your library'), icon: <BookPlus size={15} />, disabled: true });
    }
  }
  if (canAccessBook) {
    const annotationCount = book.annotation_count ?? 0;
    menuItems.push({
      id: 'highlights',
      label: t('View highlights'),
      icon: <Highlighter size={15} />,
      to: `/book/${book.id}/annotations`,
      ariaLabel: annotationCount > 0
        ? t('View highlights, {count} saved annotations', { count: annotationCount })
        : undefined,
      trailing: annotationCount > 0 ? (
        <span className={styles.highlightCount} data-testid="highlight-count" aria-hidden="true">
          {annotationCount}
        </span>
      ) : undefined,
    });
  }
  if (me?.role?.edit) {
    menuItems.push({
      id: 'edit-metadata',
      label: t('Edit metadata'),
      icon: <Pencil size={15} />,
      to: `/book/${book.id}/edit`,
    });
  }
  if (canEditCover) {
    menuItems.push({
      id: 'edit-cover',
      label: t('Edit cover…'),
      icon: <ImageIcon size={15} />,
      to: `/book/${book.id}/cover`,
    });
  }
  const menuSections: MenuSectionDef[] = [{ id: 'actions', items: menuItems }];
  if (managedUsers.length > 0) {
    menuSections.push({
      id: 'user-library',
      label: t("Add to a user's library"),
      items: managedUsers.map((user) => ({
        id: `add-to-user-${user.id}`,
        label: user.name,
        icon: <UserPlus size={15} />,
        disabled: changeManaged.isPending,
        onSelect: () => changeManaged.mutate({ userId: user.id, operation: 'add', ids: [book.id] }, {
          onSuccess: ({ succeededIds, failureDetails }) => announce(failureDetails.length
            ? managedLibraryFailureReason(failureDetails[0], t)
            : managedLibrarySummary(t, 'add', user.name, succeededIds.length, 0), { assertive: failureDetails.length > 0, show: true }),
          onError: () => announce(t('Could not add the book. Please try again.'), { assertive: true, show: true }),
        }),
      })),
    });
  }
  // Whole-book deletion is admin-only in the SPA (operator instruction): the
  // server keeps its own delete+edit check, so this gate is the
  // discoverability layer, not the enforcement.
  if (me?.role?.admin) {
    menuSections.push({
      id: 'destructive',
      label: t('Admin only'),
      danger: true,
      items: [{
        id: 'delete-book',
        label: deleteBook.isPending ? t('Deleting…') : t('Delete from the global library'),
        icon: <Trash2 size={15} />,
        danger: true,
        disabled: deleteBook.isPending,
        onSelect: requestDeleteBook,
        testId: 'menu-delete-book',
      }],
    });
  }

  return (
    <PageLayout {...layout}>

      {/* The action row is deliberately ordered by the reader's next likely
          step: read, send, edit, organise, then compact personal state.
          The flexible group is the spacer before the gear, which pins Settings
          to the far edge without letting it become an orphaned mobile row. */}
      <div className={styles.actions} data-testid="book-actions">
        <div className={styles.actionsGroup}>
          {canAccessBook && primaryReadTarget ? (
            hasOtherReadTarget ? (
              <div className={styles.readSplit} data-testid="read-split">
                <Link href={primaryReadTarget} className={`${styles.actionPrimary} ${styles.readSplitMain}`}>
                  {readLabel}
                </Link>
                <Menu
                  label={t('Choose a format to read')}
                  title={t('Choose a format to read')}
                  icon={<ChevronDown size={16} aria-hidden="true" focusable={false} />}
                  sections={readFormatSections}
                  inline
                  triggerClassName={styles.readSplitToggle}
                  triggerTestId="read-format-menu"
                  menuTestId="read-format-menu-list"
                />
              </div>
            ) : (
              <Link href={primaryReadTarget} className={styles.actionPrimary}>
                {readLabel}
              </Link>
            )
          ) : null}

          {/* Lookup reading sits beside Read now, not in the gear menu: people
              who use it open books this way often (#2223). */}
          {canAccessBook && primaryReadTarget && (
            <Link href={withLookupMode(primaryReadTarget, true)} className={styles.actionIcon}
              aria-label={t('Open without saving progress')}
              title={t('Open without saving progress')}
              data-testid="open-lookup-action">
              <Glasses size={17} aria-hidden="true" focusable={false} />
            </Link>
          )}

          {canSend && <button type="button" className={`${styles.actionSecondary} ${styles.phoneIcon}`}
            title={t('Send to e-reader')} ref={sendTriggerRef} onClick={toggleSendPanel}
            aria-expanded={sendOpen} aria-controls="book-send-ereader">
            <Send size={15} aria-hidden="true" focusable={false} />
            <span>{t('Send to e-reader')}</span>
          </button>}

          {inLibrary && !!me?.role?.download && !me.role.anonymous && book.formats.length > 0 && (
            <>
              {devices.map((device) => {
                const entry = device.onDevice(book.id);
                const name = device.name || device.label;
                return (
                  <button key={device.id} type="button" className={styles.actionSecondary}
                    data-testid={`send-to-device-${device.id}`}
                    disabled={usbSending !== null || device.status === 'connecting' || !!entry}
                    onClick={() => {
                      void sendOverUsb(device.id, async (phase) => {
                        const r = await device.send(book.id, phase);
                        return { name: device.name || device.label, format: r.format };
                      }, device.describeError);
                    }}
                    title={entry
                      ? t('This book is already on {name}.', { name })
                      : t('Copy this book to a device connected by USB')}>
                    {entry ? (
                      <><Check size={15} aria-hidden="true" focusable={false} />{t('Already on device')}</>
                    ) : (
                      <><Usb size={15} aria-hidden="true" focusable={false} />
                        {usbSending?.key === device.id ? usbSending.label
                          : devices.length > 1 ? t('Send to {name}', { name }) : t('Send to device')}</>
                    )}
                  </button>
                );
              })}
              {unconnectedSources.map((source) => {
                const key = `source:${source.kind}`;
                return (
                  <button key={key} type="button" className={styles.actionSecondary}
                    data-testid={`send-to-device-${source.kind}`}
                    disabled={usbSending !== null}
                    onClick={() => {
                      void sendOverUsb(key, async (phase) => {
                        phase('connecting');
                        const device = await source.connect();
                        if (!device) return null;
                        const r = await device.send(book.id, phase);
                        return { name: device.name || device.label, format: r.format };
                      }, source.describeError);
                    }}
                    title={t('Copy this book to a device connected by USB')}>
                    <Usb size={15} aria-hidden="true" focusable={false} />
                    {usbSending?.key === key ? usbSending.label
                      : devices.length + unconnectedSources.length > 1
                        ? t('Send to {name}', { name: source.label }) : t('Send to device')}
                  </button>
                );
              })}
            </>
          )}

          {/* One visible edit action: Edit metadata for anyone allowed to edit
              the book, since that is the edit people reach for most (#2338).
              A reader whose only edit is their own cover keeps Edit cover
              here. Both stay in the gear menu, and the metadata editor links
              to the cover editor too. */}
          {me?.role?.edit ? (
            <Link href={`/book/${book.id}/edit`} className={`${styles.actionSecondary} ${styles.phoneIcon}`}
              title={t('Edit metadata')} data-testid="edit-metadata-action">
              <Pencil size={15} aria-hidden="true" focusable={false} />
              <span>{t('Edit metadata')}</span>
            </Link>
          ) : canEditCover && (
            <Link href={`/book/${book.id}/cover`} className={`${styles.actionSecondary} ${styles.phoneIcon}`}
              title={t('Edit cover')} data-testid="edit-cover-action">
              <ImageIcon size={15} aria-hidden="true" focusable={false} />
              <span>{t('Edit cover')}</span>
            </Link>
          )}

          {/* Only a book that has highlights gets the square. It stands before the wide shelf button,
              so on a phone it stays in the top row (#882). */}
          {canAccessBook && !!book.annotation_count && (
            <Link href={`/book/${book.id}/annotations`} className={`${styles.actionIcon} ${styles.highlights}`}
              aria-label={t('View highlights, {count} saved annotations', { count: book.annotation_count })}
              title={t('View highlights')} data-testid="highlights-action">
              <Highlighter size={17} aria-hidden="true" focusable={false} />
              <span aria-hidden="true">{book.annotation_count}</span>
            </Link>
          )}

          {inLibrary && (
            <AddToShelf bookId={book.id} inLibrary={inLibrary} />
          )}

          {/* Favorite is compact because the star carries the familiar state;
              the accessible name and title always say exactly what it does. */}
          {inLibrary && <button
            className={book.favorited ? styles.actionIconOn : styles.actionIcon}
            onClick={() => toggleFavorite.mutate()}
            disabled={toggleFavorite.isPending}
            aria-label={book.favorited ? t('Remove from favorites') : t('Add to favorites')}
            aria-pressed={book.favorited}
            title={book.favorited ? t('Remove from favorites') : t('Add to favorites')}
          >
            <Star size={17} aria-hidden="true" focusable={false} fill={book.favorited ? 'currentColor' : 'none'} />
          </button>}

          {selectionMode && inLibrary && (
            <button type="button" className={styles.actionIcon}
              onClick={removeMembership}
              disabled={removalImpact.isPending || removeFromLibrary.isPending}
              aria-label={t('Remove from my library')}
              title={t('Remove from my library')}
              data-testid="remove-from-my-library">
              <BookX size={17} aria-hidden="true" focusable={false} />
            </button>
          )}
        </div>

        {menuItems.length > 0 && (
          <div className={styles.gearWrap}>
            <Menu
              label={t('Settings')}
              title={t('Settings')}
              icon={<Settings size={17} aria-hidden="true" focusable={false} />}
              sections={menuSections}
              triggerTestId="book-actions-menu"
              menuTestId="book-actions-menu-list"
            />
          </div>
        )}
      </div>
      <p className={reloadMessage ? styles.actionStatus : undefined} role="status">{reloadMessage}</p>

      {/* The delete error surfaces beside the row regardless of viewport —
          the destructive control itself lives in the gear menu. */}
      {deleteError && <p className={styles.deleteErr} role="alert">{deleteError}</p>}

      {/* Send-to-e-reader / send-to-device panels (opened from the action row),
          directly under the row that opens them. */}
      <div ref={sendPanelWrapRef} className={styles.sendPanelWrap}>
        {usbBanner && (
          <p className={usbBanner.ok ? styles.sendOk : styles.sendErr} role="status" data-testid="send-to-device-status">
            {usbBanner.text}
          </p>
        )}
        {sendOpen && (
        <SendPanel
          key={`${id}:${me?.id}:${formatsKey}`}
          formats={book.formats.map((f) => f.format)}
          pending={sendToEreader.isPending}
          banner={sendBanner}
          defaultEmail={savedEreader}
          otherEreaders={otherEreaders}
          onClose={() => {
            setSendSession(null); setSendBanner(null); sendTriggerRef.current?.focus();
          }}
          onSend={(format, convert, emails) => {
            const session = activeSendSession.current;
            if (!session) return;
            setSendBanner(null);
            sendToEreader.mutate(
              { format, convert, emails: emails || undefined },
              {
                onSuccess: (r) => {
                  if (activeSendSession.current === session) setSendBanner({ ok: true, text: r.message });
                },
                onError: (err) => {
                  if (activeSendSession.current === session) setSendBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Send failed.') });
                },
              },
            );
          }}
        />
      )}

      {deviceSendOpen && (
        <DeviceSendPanel
          devices={deliveryDevices.data?.devices ?? []}
          pending={queueDeviceDelivery.isPending}
          banner={deviceSendBanner}
          onSend={(device) => {
            setDeviceSendBanner(null);
            queueDeviceDelivery.mutate(device, {
              onSuccess: (result) => setDeviceSendBanner({ ok: true, text: result.message }),
              onError: (err) => setDeviceSendBanner({
                ok: false,
                text: err instanceof ApiError
                  ? err.message : t('Could not queue this book for the device.'),
              }),
            });
          }}
        />
      )}
      </div>

      <BookUserNotices bookId={book.id} />

      <div className={styles.layout}>
        {/* LEFT: cover */}
        <div className={styles.coverCol}>
          <div className={styles.coverWrap}>
            {/* This cover is the page's largest paint, and the SPA builds it in
                JS — the preload scanner never sees it, so it starts at the
                browser's default (low) image priority. COVER_PRIORITY lifts it.
                `decoding="async"` is a HINT, not a guarantee: it allows the
                browser to present the rest of the page before this image's
                decode completes — it does not promise a particular thread, and
                the browser may also choose to present the image later. The srcset offers sm at 1x and md at 2x —
                the resolution constants ARE density multipliers (1/2/4) and the
                column is a fixed 280px, so md suits 2x while lg would usually be
                the unresized original again (its 4x target height exceeds most
                covers, and the thumbnailer only downscales). */}
            {book.cover_url ? (
              <img
                src={resourceUrl(book.cover_url)}
                srcSet={book.cover_srcset ? resourceSrcSet(book.cover_srcset) : undefined}
                alt={book.title}
                className={styles.cover}
                decoding="async"
                {...COVER_PRIORITY}
              />
            ) : (
              <div className={styles.coverFallback} aria-label={book.title}>
                <span className={styles.coverFallbackTitle}>{book.title}</span>
                {book.authors.length > 0 && (
                  <span className={styles.coverFallbackAuthor}>{book.authors[0].name}</span>
                )}
                <span className={styles.coverFallbackMark} aria-hidden="true">NextGen</span>
              </div>
            )}
          </div>
        </div>

        {/* RIGHT: info */}
        <div className={styles.infoCol}>
          <div>
            {/* dir="auto" per field (#1073): direction follows each string's own
                first strong character, so a Hebrew title and a Latin series name
                on the same page each render correctly. */}
            <h1 className={styles.title} dir="auto">{book.title}</h1>
            {book.authors.length > 0 && (
              <p className={styles.authors} dir="auto">
                {book.authors.map((a, i) => (
                  <span key={a.id}>
                    {i > 0 && AUTHOR_SEPARATOR}
                    <Link href={`/authors/${a.id}`} className={styles.metaLink}>{a.name}</Link>
                  </span>
                ))}
              </p>
            )}
            {book.series && (
              <p className={styles.series} dir="auto">
                <Link href={`/series/${book.series.id}`} className={styles.metaLink}>
                  {book.series.name}
                </Link>
                {' · '}
                {t('Book {number}', { number: book.series_index })}
              </p>
            )}
            {/* Rating — star parity with the classic detail page. Calibre stores
                0–10 (half-star granularity); null means unrated (no stars shown,
                not zero stars). */}
            {me?.preferences?.show_library_rating !== false && book.rating != null && book.rating > 0 && (
              <div className={styles.rating}>
                <span>{t('Library rating')}</span>
                <StarRating rating={book.rating} size={16} />
              </div>
            )}
            {inLibrary && !me?.role?.anonymous && (
              <div className={styles.readingStatusControl}>
                <label htmlFor="reading-status">{t('Reading status')}</label>
                <select id="reading-status"
                  value={book.read_status ?? (book.read ? 'finished' : book.in_progress ? 'in_progress' : 'unread')}
                  disabled={setReadingStatus.isPending}
                  aria-invalid={setReadingStatus.isError || undefined}
                  aria-describedby={`reading-status-help${setReadingStatus.isError ? ' reading-status-error' : ''}`}
                  onChange={e => setReadingStatus.mutate(e.target.value as ReadingStatus)}>
                  <option value="unread">{t('Unread')}</option>
                  <option value="finished">{t('Finished')}</option>
                  <option value="in_progress">{t('Currently reading')}</option>
                  <option value="did_not_finish">{t('Did not finish')}</option>
                  <option value="on_hold">{t('On hold')}</option>
                </select>
                <p id="reading-status-help">{t('Did not finish and On hold keep your reading position.')}</p>
                <p role="status">{setReadingStatus.isPending ? t('Saving…') : setReadingStatus.isSuccess ? t('Reading status updated') : ''}</p>
                {setReadingStatus.isError && <p id="reading-status-error" role="alert">{t('Could not update reading status. Please try again.')}</p>}
              </div>
            )}
            {/* Passive read state — the gear menu's "Mark as unread" is the
                control; this badge is the visible "already read" marker the
                action row's toggle used to double as. The plain 'Read' msgid
                keeps locales that translate it (Dutch: "Gelezen ✓") correct. */}
            {inLibrary && book.read && (
              <p className={styles.readState} data-testid="book-read-badge">
                <BookCheck size={14} aria-hidden="true" focusable={false} />
                {`${t('Read')} ✓`}
              </p>
            )}
            {/* Passive "currently reading" marker (fork #634) — mirrors the classic
                detail page. Sync-driven display only; the gear menu's read/unread
                item stays a 2-state control. Shows the synced percent when known. */}
            {canAccessBook && book.in_progress && (
              <div className={styles.readProgressWrap}>
                <p className={styles.currentlyReading}>
                  <BookOpen size={14} aria-hidden="true" focusable={false} />
                  {book.kosync_progress != null
                    ? `${t('Currently reading')} · ${Math.round(book.kosync_progress)}%`
                    : t('Currently reading')}
                </p>
                {book.kosync_progress != null && (
                  <div className={styles.readProgress} role="progressbar"
                    aria-label={t('Reading progress')} aria-valuemin={0} aria-valuemax={100}
                    aria-valuenow={Math.round(book.kosync_progress)}>
                    <span style={{ width: `${Math.max(0, Math.min(100, book.kosync_progress))}%` }} />
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Description directly under the title and author, then tags, the
              reader's own rating and review, and the attribute list last, on
              every screen size (#1828). */}
          {book.description_html && (
            <DescriptionBlock html={book.description_html} bookId={book.id} />
          )}

          {/* Tags — inline add/remove for editors (fork #572), read-only links
              otherwise. */}
          <TagEditor bookId={book.id} tags={book.tags} canEdit={!!me?.role?.edit} />

          {me && !me.role?.anonymous && me.preferences?.show_personal_rating_and_review !== false && <>
            <PersonalRating key={`rating:${me.id}:${book.id}`} bookId={book.id} accountId={me.id} />
            <BookReview key={`review:${me.id}:${book.id}`} bookId={book.id} accountId={me.id} />
          </>}

          {/* Metadata definition list */}
          <dl className={styles.meta}>
            {book.original_filename && me?.preferences?.show_original_filename !== false && (
              <>
                <dt className={styles.metaLabel}>{t('Imported as')}</dt>
                <dd className={`${styles.metaValue} original-filename-value`}>{book.original_filename}</dd>
              </>
            )}
            {canAccessBook && book.kosync_progress != null && (
              <>
                <dt className={styles.metaLabel}>{t('KOReader Progress')}</dt>
                <dd className={styles.metaValue}>{book.kosync_progress.toFixed(1)}%</dd>
              </>
            )}
            {canAccessBook && book.kosync_progress_created_at !== null && (
              <>
                <dt className={styles.metaLabel} title={t('When reading progress was first synced')}>
                  {t('Started reading')}
                </dt>
                <dd className={styles.metaValue}>{formatDate(book.kosync_progress_created_at)}</dd>
              </>
            )}
            {canAccessBook && book.kosync_progress_timestamp !== null && (
              <>
                <dt className={styles.metaLabel}>{t('Last synced')}</dt>
                <dd className={styles.metaValue}>{formatDate(book.kosync_progress_timestamp)}</dd>
              </>
            )}
            {book.pubdate && (
              <>
                <dt className={styles.metaLabel}>{t('Published')}</dt>
                <dd className={styles.metaValue}>{formatPublishedDate(book.pubdate, locale)}</dd>
              </>
            )}
            {book.date_added && (
              <>
                <dt className={styles.metaLabel}>{t('Date added')}</dt>
                <dd className={styles.metaValue}><time dateTime={book.date_added}>{formatDate(book.date_added)}</time></dd>
              </>
            )}
            {book.last_modified && (
              <>
                <dt className={styles.metaLabel}>{t('Last modified')}</dt>
                <dd className={styles.metaValue}><time dateTime={book.last_modified}>{formatDate(book.last_modified)}</time></dd>
              </>
            )}
            {book.languages.length > 0 && (
              <>
                <dt className={styles.metaLabel}>{book.languages.length === 1 ? t('Language') : t('Languages')}</dt>
                <dd className={styles.metaValue}>
                  {book.languages.map((l, i) => (
                    <span key={l.id}>
                      {i > 0 && ', '}
                      <Link href={`/languages/${l.id}`} className={styles.metaLink}>{l.name}</Link>
                    </span>
                  ))}
                </dd>
              </>
            )}
            {book.publishers.length > 0 && (
              <>
                <dt className={styles.metaLabel}>{book.publishers.length === 1 ? t('Publisher') : t('Publishers')}</dt>
                <dd className={styles.metaValue}>
                  {book.publishers.map((p, i) => (
                    <span key={p.id}>
                      {i > 0 && ', '}
                      <Link href={`/publishers/${p.id}`} className={styles.metaLink}>{p.name}</Link>
                    </span>
                  ))}
                </dd>
              </>
            )}
            {inLibrary && bookShelves.length > 0 && (
              <>
                {/* Always the plural msgid: "Shelf" is translated in no locale
                    today, so a count-switched label would render English for a
                    single shelf everywhere. */}
                <dt className={styles.metaLabel}>{t('Shelves')}</dt>
                <dd className={styles.metaValue} data-testid="book-shelves">
                  {bookShelves.map((s, i) => (
                    <span key={s.id}>
                      {i > 0 && ', '}
                      <Link href={`/shelf/${s.id}`} className={styles.metaLink}>{s.name}</Link>
                    </span>
                  ))}
                </dd>
              </>
            )}
            {/* Stage 0 per-book two-way state, when the user opted in and the
                book has pipeline state. Read-only status line (was an action-row
                chip); manage it on Account. */}
            {(() => {
              const twoWayBook = selectKoboTwoWayBook(twoWay.data, book.id);
              if (!inLibrary || !twoWay.data?.enabled || !twoWayBook) return null;
              return (
                <>
                  <dt className={styles.metaLabel}>{t('Kobo highlight restore')}</dt>
                  <dd className={styles.metaValue}>
                    <Link href="/account" className={styles.metaLink}>
                      {authorityLabel(t, twoWayBook, twoWay.data.scope)}
                    </Link>
                    {opaqueLabel(t, twoWayBook) && (
                      <span className={styles.twoWayBlocked}>{opaqueLabel(t, twoWayBook)}</span>
                    )}
                  </dd>
                </>
              );
            })()}
            {book.identifiers.map((id, i) => (
              <Fragment key={`id-${i}`}>
                <dt className={styles.metaLabel}>{id.label || id.type.toUpperCase()}</dt>
                <dd className={styles.metaValue}>
                  {id.url
                    ? <a href={id.url} target="_blank" rel="noopener noreferrer" className={styles.metaLink}>{id.val}</a>
                    : id.val}
                </dd>
              </Fragment>
            ))}
            {book.uuid && <>
              <dt className={styles.metaLabel}>{t('UUID')}</dt>
              <CopyBookUuid key={book.uuid} uuid={book.uuid} />
            </>}
            {(book.custom_columns ?? []).filter(column => column.datatype !== 'datetime'
              || column.values.some(entry => typeof entry.value === 'string'
                && formatCustomColumnDate(entry.value, locale))).map((column) => (
              <Fragment key={`custom-${column.id}`}>
                <dt className={styles.metaLabel}>{column.name}</dt>
                <dd className={styles.metaValue} dir="auto">
                  {column.datatype === 'comments' && column.values[0]?.value_html ? (
                    <span
                      // value_html is sanitized by the API serializer.
                      // eslint-disable-next-line react/no-danger
                      dangerouslySetInnerHTML={{ __html: column.values[0].value_html }}
                    />
                  ) : column.hierarchical
                    && (column.datatype === 'text' || column.datatype === 'enumeration') ? (
                    <HierarchicalMetadataValue column={column} linkClassName={styles.metaLink}
                      browsable={column.browsable === true && inLibrary && !book.archived && !book.hidden} />
                  ) : column.values
                    .map((entry) => formatCustomValue(column, entry, t('Yes'), t('No'), locale))
                    .filter(Boolean)
                    .join(', ')}
                </dd>
              </Fragment>
            ))}
          </dl>
        </div>
      </div>

      {/* More by this author — a full-width browse strip below the two-column
          layout. Fills the page for sparse/description-less books and turns the
          detail page into a browse surface. Keyed on the book so switching books
          refetches; renders nothing when the author has no other titles. */}
      {book.authors.length > 0 && (
        <MoreByAuthor
          hideActions={cardActionsHidden}
          hideReadingTags={readingTagsHidden}
                hideShelfTags={shelfBadgesHidden}
          canRead={canReadBooks(me)}
          key={book.id}
          authorId={book.authors[0].id}
          authorName={book.authors[0].name}
          excludeBookId={book.id}
        />
      )}

      {/* Files — the per-format downloads (out of the action row) plus the
          delete/convert/add-format controls that used to sit at the foot of
          the edit-metadata page. Last on the page by design. */}
      <FilesSection id={id} canAccessBook={canAccessBook} />
    </PageLayout>
  );
}

/** The book's files: one row per format with Download (download role) and
 *  Delete (delete+edit roles), the Convert from/to control (edit role — the
 *  endpoint is _require_edit), and "Add a format" (upload role + the
 *  instance's upload switch). Moved here from Edit metadata. */
function FilesSection({ id, canAccessBook }: { id: string; canAccessBook: boolean }) {
  const t = useT();
  const { data: book } = useBook(id);
  const me = useMe().data;
  const deleteFormat = useDeleteFormat(id);
  const convertFormat = useConvertFormat(id);
  const addFormat = useAddFormat(id);
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  // #1110: the conversion this page queued, followed until it ends so the
  // reader learns the new format is ready without refreshing.
  const [converting, setConverting] = useState<{ taskId: string; to: string; at: number } | null>(null);
  const { task: conversion, gone: conversionGone } = useConversionTask(
    id, converting?.taskId ?? null, converting?.at);
  const [repairing, setRepairing] = useState(false);
  const keep = useKeepOnDevice(Number(id));
  const conversionStat = conversion?.stat;
  useEffect(() => {
    if (!converting) return;
    if (conversionGone) {
      setConverting(null);
      return;
    }
    if (conversionStat === undefined) return;
    if (conversionStat === TASK_FINISHED) {
      setMsg({ ok: true, text: t('{format} is ready.', { format: converting.to }) });
    } else if (conversionStat === TASK_FAILED) {
      setMsg({ ok: false, text: conversion?.error || t('Convert failed.') });
    } else if (conversionStat !== TASK_ENDED && conversionStat !== TASK_CANCELLED) {
      return;
    }
    setConverting(null);
  }, [converting, conversionGone, conversionStat, conversion?.error, t]);

  const formats = book?.formats.map((f) => f.format) ?? [];
  const convertOptions = book?.convert_options;
  // Sources/targets come from the server as lowercase; display them uppercased
  // to match the format list.
  const sources = (convertOptions?.sources.length ? convertOptions.sources : formats.map((f) => f.toLowerCase()));
  const targets = convertOptions?.targets ?? [];
  if (!book || book.formats.length === 0) return null;
  // Download needs content access (membership or a public shelf) as well as
  // the role: a non-member's link would only reach the server's 404.
  const canDownload = canAccessBook && canDownloadBooks(me);
  const canDelete = canDeleteBooks(me);
  // #1288: "Add a format" POSTs to /api/v1/books/<id>/formats, which requires
  // role_upload and honours the admin's "Enable Uploads" switch.
  const canUpload = canUploadBooks(me);
  const canEdit = !!me?.role?.edit;
  if (!canDownload && !canDelete && !canUpload && !canEdit) return null;

  // Keep the selected source/target normalized to lowercase option values.
  const selectedFrom = (from || sources[0] || '').toLowerCase();
  const availableTargets = targets.filter((target) => target.toLowerCase() !== selectedFrom);
  const selectedTo = (to || '').toLowerCase();

  const onAddFormat = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setMsg(null);
    addFormat.mutate(file, {
      onSuccess: () => setMsg({ ok: true, text: t('Format queued — it will appear once processed.') }),
      onError: (err) => setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Upload failed.') }),
    });
    e.target.value = '';
  };

  // The job behind Admin ▸ Tools ▸ Repair EPUB files, for this one book.
  const repair = async () => {
    setMsg(null);
    setRepairing(true);
    try {
      await apiPost('/cwa-epub-fixer/run-book', { book_id: id });
      let job: { running: boolean; log: string } | undefined;
      do {
        await new Promise((resolve) => { setTimeout(resolve, 1500); });
        job = (await apiGet<{ jobs: { key: string; running: boolean; log: string }[] }>('/api/v1/admin/tools')).jobs.find(({ key }) => key === 'repair');
      } while (job?.running);
      const fixed = Number(job?.log.match(/(\d+) issues fixed/)?.[1] ?? 0);
      setMsg(fixed > 0 ? { ok: true, text: t('The EPUB is repaired. Problems fixed: {n}.', { n: fixed }) }
        : job?.log.includes('No issues found') ? { ok: true, text: t('Nothing to repair in this EPUB.') }
          : { ok: false, text: t('The EPUB could not be repaired. Admin ▸ Tools shows why.') });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('The EPUB could not be repaired. Admin ▸ Tools shows why.') });
    } finally { setRepairing(false); }
  };

  const onConvert = (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    const src = selectedFrom;
    const dst = selectedTo;
    if (!src || !dst || src === dst) return;
    convertFormat.mutate(
      { from: src.toUpperCase(), to: dst.toUpperCase() },
      {
        onSuccess: (r) => {
          setMsg({ ok: true, text: r.message });
          setTo('');
          setConverting(r.task_id ? { taskId: r.task_id, to: dst.toUpperCase(), at: Date.now() } : null);
        },
        onError: (err) => setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Convert failed.') }),
      },
    );
  };

  return (
    <section className={styles.filesSection} data-testid="book-files" aria-labelledby="book-files-heading">
      <h2 className={styles.filesTitle} id="book-files-heading">{t('Files')}</h2>
      <ul className={styles.fileList}>
        {book.formats.map((f) => (
          <li key={f.format} className={styles.fileItem}>
            <span className={styles.fileName}>{f.format.toUpperCase()}</span>
            <span className={styles.fileSize}>{formatBytes(f.size_bytes)}</span>
            {canDownload && (
              // download_url hits cps/helper.py get_download_link, which sets
              // `attachment`. `target` is inert with a present `download`
              // attribute (the UA downloads without consulting it); it stays
              // only because removing it needs a real standalone-iOS run to
              // verify (#716).
              <a className={styles.fileAction} href={resourceUrl(f.download_url)}
                download target="_blank" rel="noopener">
                <Download size={14} aria-hidden="true" focusable={false} />
                {t('Download')}
              </a>
            )}
            {canDownload && f.format.toUpperCase() === 'EPUB' && <KeepOnDevice keep={keep} className={styles.fileAction} />}
            {me?.role?.admin && f.format.toUpperCase() === 'EPUB' && (
              <button type="button" className={styles.fileAction} disabled={repairing} onClick={() => { void repair(); }}
                title={t('Fixes faults that make a Kindle refuse a book or show it wrong.')}>
                <Wrench size={14} aria-hidden="true" focusable={false} />
                {repairing ? t('Repairing…') : t('Repair')}
              </button>
            )}
            {canDelete && (
              <button type="button" className={`${styles.fileAction} ${styles.fileDelete}`}
                onClick={() => {
                  if (window.confirm(t('Delete the {fmt} file? The book record, metadata, shelves, and reading state stay available.', { fmt: f.format }))) {
                    setMsg(null);
                    deleteFormat.mutate(f.format, {
                      onSuccess: (result) => setMsg(result?.warning
                        ? { ok: false, text: result.warning.message }
                        : { ok: true, text: t('Format deleted.') }),
                      onError: (err) => setMsg({
                        ok: false,
                        text: err instanceof ApiError ? err.message : t('Could not delete this format.'),
                      }),
                    });
                  }
                }}
                disabled={deleteFormat.isPending}
                aria-label={t('Delete {fmt}', { fmt: f.format })}>
                <Trash2 size={14} aria-hidden="true" focusable={false} />
                {t('Delete')}
              </button>
            )}
          </li>
        ))}
      </ul>
      <p className={msg ? (msg.ok ? styles.fileMsgOk : styles.fileMsgErr) : undefined} role="status">{msg?.text}</p>
      <KeptNote id={book.id} className={styles.fileNote} />
      {canDelete && (
        <p className={styles.fileNote}>
          {t('The book record, metadata, shelves, and reading state stay available. If this is the last format, you can add a replacement later.')}
        </p>
      )}

      {canEdit && sources.length > 0 && availableTargets.length > 0 && (
        <form className={styles.convertForm} onSubmit={onConvert}>
          <label className={styles.fileField}>
            <span className={styles.fileFieldLabel}>{t('Convert from')}</span>
            <select className={styles.fileSelect} value={selectedFrom} onChange={(e) => setFrom(e.target.value)}>
              {sources.map((f) => <option key={f} value={f.toLowerCase()}>{f.toUpperCase()}</option>)}
            </select>
          </label>
          <span className={styles.convertToLabel} aria-hidden="true">{t('to')}</span>
          <label className={styles.fileField}>
            <span className={styles.fileFieldLabel}>{t('Convert to')}</span>
            <select className={styles.fileSelect} value={selectedTo} onChange={(e) => setTo(e.target.value)}
              aria-label={t('Convert to format')}>
              <option value="" disabled>{t('Select format')}</option>
              {availableTargets.map((f) => <option key={f} value={f.toLowerCase()}>{f.toUpperCase()}</option>)}
            </select>
          </label>
          <button type="submit" className={styles.fileAction}
            disabled={convertFormat.isPending || !selectedTo}>
            <RefreshCw size={14} aria-hidden="true" focusable={false} /> {t('Convert')}
          </button>
        </form>
      )}

      {canUpload && (
        <label className={styles.fileAddBtn}>
          <UploadIcon size={15} aria-hidden="true" focusable={false} />
          {addFormat.isPending ? t('Uploading…') : t('Add a format')}
          {/* C3: sr-only (NOT hidden) keeps the input focusable + in tab order;
              the label shows a focus ring via :focus-within. */}
          <input type="file" className={styles.fileInput} onChange={onAddFormat} disabled={addFormat.isPending} />
        </label>
      )}
    </section>
  );
}
