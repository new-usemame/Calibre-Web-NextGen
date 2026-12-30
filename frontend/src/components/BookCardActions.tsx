import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'wouter';
import { BookCopy, BookOpen, Check, Download, MoreHorizontal, Pencil, Star, TabletSmartphone, X } from 'lucide-react';
import { resourceUrl, type Book, type DeliveryDevice } from '../lib/api';
import {
  useActiveDeliveryDevices, useMe, useSendBooksToDevice, useToggleFavorite, useToggleRead,
} from '../lib/queries';
import { devicesByLastUse, rememberDevice, sendFailureReason, sendSummary } from '../lib/deviceSend';
import { useT } from '../lib/i18n';
import { cardDownloads } from '../lib/permissions';
import { useTouchInput } from '../lib/useMediaQuery';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { useShelfDrag } from './ShelfDrag';
import { useAnnouncer } from '../lib/a11y/announcer';
import styles from './BookCardActions.module.css';

interface Props {
  book: Book;
  readTarget: string | null;
  quickEdit: boolean;
  onRemove?: (book: Book) => void;
  removeLabel: string;
  shelfNames: string[];
}

/** Mount mutations only for the open card, rather than every tile in a library. */
function ActionDialog({ book, readTarget, quickEdit, onRemove, removeLabel, shelfNames, anchor, onClose, personal, opener, label }: Props & {
  anchor: DOMRect; onClose: () => void; personal: boolean; opener: HTMLButtonElement | null; label?: string;
}) {
  const t = useT();
  const announce = useAnnouncer();
  const panel = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState({ left: 8, top: 8 });
  const [error, setError] = useState('');
  const favorite = useToggleFavorite(book.id);
  const read = useToggleRead(book.id);
  const send = useSendBooksToDevice();
  const me = useMe().data;
  const canSend = personal && !!me?.role?.download && book.formats.length > 0;
  const downloads = cardDownloads(me, book);
  // The reader used last, and at most two others: this is the quick way. The
  // book page lists them all.
  const devices = devicesByLastUse(useActiveDeliveryDevices(canSend).data?.devices ?? []).slice(0, 3);
  const shelf = useShelfDrag();
  const busy = favorite.isPending || read.isPending || send.isPending;
  useFocusTrap(panel, { onClose });
  useEffect(() => {
    // The chooser opens on its first format, not on Close.
    if (label) panel.current?.querySelector<HTMLElement>('a[download]')?.focus();
  }, [label]);
  useEffect(() => () => {
    // A successful filtered-list mutation can remove its own card. Go on from
    // the card that took its place, or the heading when none did; ordinary
    // dismissal still uses the focus trap's trigger restoration.
    queueMicrotask(() => {
      // Native touch may restore the route's main landmark because tapping
      // the opener never focused it. Treat that neutral route focus like body.
      const active = document.activeElement;
      if (!opener?.isConnected && (active === document.body || active === document.querySelector('main'))) {
        // The next book has moved up to where this card was. Focusing the heading must not scroll back to it.
        const next = document.elementFromPoint(anchor.left + anchor.width / 2, anchor.top + anchor.height / 2)
          ?.closest<HTMLElement>('button[aria-haspopup="dialog"]');
        (next ?? document.querySelector<HTMLElement>('[data-testid="catalog-heading"], [data-testid="shelf-heading"]'))
          ?.focus({ preventScroll: true });
      }
    });
  }, [opener, anchor]);
  useLayoutEffect(() => {
    const element = panel.current!;
    const place = () => {
      const box = element.getBoundingClientRect();
      const preferredTop = anchor.bottom + box.height + 8 <= window.innerHeight
        ? anchor.bottom + 8 : anchor.top - box.height - 8;
      const next = {
        left: Math.max(8, Math.min(anchor.left, window.innerWidth - box.width - 8)),
        // Keyboard focus can scroll the opener after its anchor is captured.
        // Errors, translated text and loaded fonts can then grow the panel.
        top: Math.max(8, Math.min(preferredTop, window.innerHeight - box.height - 8)),
      };
      setPosition(previous => previous.left === next.left && previous.top === next.top ? previous : next);
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(element);
    window.addEventListener('resize', place);
    return () => { observer.disconnect(); window.removeEventListener('resize', place); };
  }, [anchor]);
  const failed = (message = t('Could not update this book. Try again.')) => {
    setError(message);
    announce(message, { assertive: true });
  };
  const sendTo = async (device: DeliveryDevice) => {
    setError('');
    rememberDevice(device.public_id);
    const result = await send.mutateAsync({ ids: [book.id], device: device.public_id });
    if (result.failedIds.length) {
      failed(sendFailureReason(result.failureDetails[0], t) || t('Could not queue this book for the device.'));
      return;
    }
    announce(sendSummary(result, device.label, t), { show: true });
    onClose();
  };
  const update = async (mutation: Promise<unknown>) => {
    setError('');
    try {
      await mutation;
      // Revision refresh may unmount this card before the mutation completes.
      // Keep the outcome announcement outside observer-scoped onSuccess hooks.
      announce(t('Saved.'));
      onClose();
    } catch { failed(); }
  };
  return createPortal(
    <div className={styles.backdrop} onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={panel} className={styles.panel} style={position} role="dialog" aria-modal="true"
        aria-label={label ?? t('Actions for {title}', { title: book.title })} tabIndex={-1}>
        <div className={styles.heading}>
          <span dir="auto">{book.title}</span>
          <button type="button" className={styles.close} onClick={onClose} aria-label={t('Close')}>
            <X size={18} aria-hidden="true" focusable={false} />
          </button>
        </div>
        {readTarget && <Link href={readTarget} className={styles.action} onClick={onClose}>
          <BookOpen size={18} aria-hidden="true" focusable={false} /> {t('Read now')}
        </Link>}
        {downloads.map(({ format, href }) => (
          // The same link as the book page's Files list, new tab included (#716).
          <a key={format} href={resourceUrl(href)} download target="_blank" rel="noopener"
            className={styles.action} onClick={onClose}>
            <Download size={18} aria-hidden="true" focusable={false} /> {t('Download {format}', { format })}
          </a>
        ))}
        {quickEdit && <Link href={`/book/${book.id}/edit`} className={styles.action} onClick={onClose}>
          <Pencil size={18} aria-hidden="true" focusable={false} /> {t('Edit')}
        </Link>}
        {personal && <>
          {book.favorited != null && <button type="button" className={styles.action} disabled={busy} aria-pressed={book.favorited}
            onClick={() => void update(favorite.mutateAsync(undefined))}>
            <Star size={18} fill={book.favorited ? 'currentColor' : 'none'} aria-hidden="true" focusable={false} />
            {book.favorited ? t('Remove from favorites') : t('Add to favorites')}
          </button>}
          <button type="button" className={styles.action} disabled={busy}
            onClick={() => void update(read.mutateAsync(!book.read))}>
            <Check size={18} aria-hidden="true" focusable={false} />
            {book.read ? t('Mark as unread') : t('Mark as read')}
          </button>
          {shelf?.available && <button type="button" className={styles.action} disabled={busy || shelf.busy}
            onClick={() => { onClose(); shelf.pick(book, true); }}>
            <BookCopy size={18} aria-hidden="true" focusable={false} /> {t('Add to shelf')}
          </button>}
          {devices.map((device) => (
            <button key={device.public_id} type="button" className={styles.action} disabled={busy}
              onClick={() => void sendTo(device)}>
              <TabletSmartphone size={18} aria-hidden="true" focusable={false} />
              {t('Send to {name}', { name: device.label })}
            </button>
          ))}
          <p className={styles.status}>{book.read_status === 'did_not_finish' ? t('Did not finish') : book.read_status === 'on_hold' ? t('On hold') : book.in_progress ? t('Reading') : book.read ? t('Read') : t('Unread')}</p>
        </>}
        {shelfNames.length > 0 && <section className={styles.shelves} aria-label={t('Shelves')}>
          <h3>{t('Shelves')}</h3>
          <ul role="list">
            {shelfNames.map((name, index) => <li key={`${index}-${name}`} dir="auto">{name}</li>)}
          </ul>
        </section>}
        {onRemove && <button type="button" className={styles.action} disabled={busy}
          onClick={() => { onClose(); onRemove(book); }}>
          <X size={18} aria-hidden="true" focusable={false} /> {t(removeLabel)}
        </button>}
        {error && <p className={styles.error}>{error}</p>}
      </div>
    </div>, document.body,
  );
}

export function BookCardActions(props: Props) {
  const t = useT();
  const me = useMe().data;
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setAnchor(null), []);
  const personal = !!me && !me.role?.anonymous && props.book.in_my_library !== false;
  if (!props.readTarget && !props.quickEdit && !personal && !props.onRemove) return null;
  return <>
    <button ref={trigger} type="button" className={styles.trigger} aria-haspopup="dialog" aria-expanded={!!anchor}
      aria-label={t('Actions for {title}', { title: props.book.title })}
      onClick={e => setAnchor(e.currentTarget.getBoundingClientRect())}>
      <MoreHorizontal size={20} aria-hidden="true" focusable={false} />
    </button>
    {anchor && <ActionDialog {...props} personal={personal} anchor={anchor} opener={trigger.current} onClose={close} />}
  </>;
}

/** Download on the cover (#757, #1412). One file downloads straight away; with
 *  several, a chooser lists them, so nobody gets a format they did not pick. */
export function CoverDownload({ book, className }: { book: Book; className: string }) {
  const t = useT();
  const me = useMe().data;
  const touchInput = useTouchInput();
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const close = useCallback(() => setAnchor(null), []);
  const downloads = cardDownloads(me, book);
  // As with Read now, a tap could reveal and press it at once. The menu has it.
  if (touchInput || downloads.length === 0) return null;
  const label = t('Download {title}', { title: book.title });
  const icon = <Download size={18} aria-hidden="true" focusable={false} />;
  if (downloads.length === 1) {
    return <a className={className} href={resourceUrl(downloads[0].href)} download target="_blank" rel="noopener"
      aria-label={label} title={label}>{icon}</a>;
  }
  return <>
    <button ref={trigger} type="button" className={className} aria-haspopup="dialog" aria-expanded={!!anchor}
      aria-label={label} title={label} onClick={e => setAnchor(e.currentTarget.getBoundingClientRect())}>
      {icon}
    </button>
    {anchor && <ActionDialog book={book} readTarget={null} quickEdit={false} removeLabel="" shelfNames={[]}
      label={label} personal={false} anchor={anchor} opener={trigger.current} onClose={close} />}
  </>;
}
