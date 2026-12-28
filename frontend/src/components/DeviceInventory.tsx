import { useEffect, useRef, useState } from 'react';
import { Link } from 'wouter';
import { useMutation, useQuery } from '@tanstack/react-query';
import { apiGet, apiPost } from '../lib/api';
import { clampOffset } from '../lib/pagination';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT } from '../lib/i18n';
import styles from '../pages/Devices.module.css';
import { BookCover } from './BookCover';
import type { BookScope } from './DeviceBookScope';

export interface AuthorityRollup {
  unseeded: number;
  seeding: number;
  authoritative: number;
  quarantined: number;
  disabled: number;
  books_partially_seeded: number;
}

export interface Device {
  book_scope?: BookScope | null;
  public_id: string;
  label: string;
  type: string;
  kind?: string;
  kind_label?: string;
  model: string | null;
  firmware: string | null;
  first_seen: string | null;
  last_seen: string | null;
  annotation_count: number;
  origin_annotation_count?: number | null;
  browser_identity?: 'account' | null;
  highlights?: number;
  notes?: number;
  dogears?: number;
  inventory_count: number;
  inventory_observed: string | null;
  storage_free: number | null;
  storage_total: number | null;
  storage_observed: string | null;
  seeded_books?: number;
  unseeded_books?: number;
  authority?: AuthorityRollup;
  active: boolean;
  /** The book its newest place is in; only the owner's device list sends it. */
  last_read?: { book_id: number; title: string; cover_url: string | null; progress_percent: number | null; read_at: string | null } | null;
  /** Opt-in place sharing between devices (spec 2026-10-11); off by default. */
  share_place?: boolean;
  share_highlights?: boolean;
  can_share_highlights?: boolean;
  /** Kobo only, opt-in: share the Kobo's place as CrossPoint's percentage; off by default. */
  align_percent?: boolean;
  /** per_device: the device's own requests can honor the checkbox; always_shared: an old KOReader plugin or stock KOReader. */
  place_control?: 'per_device' | 'always_shared';
}

interface InventoryBook {
  inventory_item_id: number;
  book_id: number | null;
  title?: string | null;
  cover_url?: string | null;
  lpath: string;
  checksum: string;
  size: number;
  mtime: number;
}

interface InventoryPayload {
  observed_at: string | null;
  books: InventoryBook[];
  limit: number;
  offset: number;
  total: number;
}

const DEVICE_INVENTORY_WINDOW = 200;

export function DeviceInventory({ device }: { device: Device }) {
  const t = useT();
  const announce = useAnnouncer();
  const [requested, setRequested] = useState<Set<number>>(() => new Set());
  const [offset, setOffset] = useState(0);
  // Paging unmounts the list and its pager while the next window loads, which
  // drops focus to <body> and leaves the page scrolled wherever the pager was.
  // Once the new window is in, land on its status line at the top of the card.
  const statusRef = useRef<HTMLParagraphElement>(null);
  const [paged, setPaged] = useState(false);
  const goToOffset = (next: number) => {
    setPaged(true);
    setOffset(next);
  };
  const { data, isLoading, error } = useQuery<InventoryPayload>({
    queryKey: ['device-inventory', device.public_id, offset],
    queryFn: () => apiGet(
      `/api/annotations/devices/${device.public_id}/inventory?limit=${DEVICE_INVENTORY_WINDOW}&offset=${offset}`,
    ),
  });
  const correctedOffset = data
    ? clampOffset(offset, data.total, DEVICE_INVENTORY_WINDOW)
    : offset;
  const stalePage = correctedOffset !== offset;
  useEffect(() => {
    if (stalePage) setOffset(correctedOffset);
  }, [correctedOffset, stalePage]);
  useEffect(() => {
    if (!paged || isLoading || stalePage) return;
    setPaged(false);
    const status = statusRef.current;
    if (!status) return;
    status.focus({ preventScroll: true });
    (status.closest('li') ?? status).scrollIntoView({ block: 'start' });
  }, [paged, isLoading, stalePage]);
  const deletion = useMutation({
    mutationFn: (book: InventoryBook) => apiPost(
      `/api/annotations/devices/${device.public_id}/inventory/${book.inventory_item_id}/delete`,
    ),
    onSuccess: (_result, book) => {
      setRequested((current) => new Set(current).add(book.inventory_item_id));
      announce(t('Deletion requested'));
    },
    onError: () => announce(t('Could not request deletion from this device.'), { assertive: true }),
  });
  const requestDeletion = (book: InventoryBook) => {
    if (window.confirm(t('Delete {path} from {name} on its next sync?', {
      path: book.lpath, name: device.label,
    }))) deletion.mutate(book);
  };
  // Bounded independently of the server's cap, so a mixed-version deployment
  // or a future contract regression still cannot flood this list.
  const books = (data?.books ?? []).slice(0, DEVICE_INVENTORY_WINDOW);
  const status = isLoading || stalePage
    ? t('Loading device library…')
    : error
      ? t('Could not load this device library.')
      : !data?.observed_at
        ? t('This device has not reported its inventory yet.')
      : books.length === 0
        ? t('No books were reported in the latest device inventory.')
        : t('Showing {shown} of {total} books from the latest device inventory.', {
          shown: books.length,
          total: data?.total ?? 0,
        });
  return (
    <>
      <p role={error ? 'alert' : 'status'} ref={statusRef} tabIndex={-1}
        className={error ? styles.inventoryAlert : styles.inventoryStatus}>{status}</p>
      {!isLoading && !stalePage && !error && books.length > 0 && (
        <ul className={styles.inventoryList} role="list">
          {books.map((book) => (
            <li key={`${book.lpath}:${book.checksum}`}>
              <div className={styles.inventoryRow}>
                <div className={styles.inventoryCover}><BookCover coverUrl={book.cover_url} title="" thumbnail /></div>
                <div className={styles.inventoryName}>
                  {book.book_id
                    ? <Link href={`/book/${book.book_id}`}>{book.title || book.lpath}</Link>
                    : <span>{book.lpath}</span>}
                  {!book.book_id && (
                    <span className={styles.unmatched}>{t('Not matched to this library')}</span>
                  )}
                </div>
                <button
                  type="button"
                  className={styles.inventoryDelete}
                  disabled={requested.has(book.inventory_item_id)
                    || (deletion.isPending
                      && deletion.variables?.inventory_item_id === book.inventory_item_id)}
                  onClick={() => requestDeletion(book)}
                >
                  {requested.has(book.inventory_item_id)
                    ? t('Deletion requested')
                    : t('Delete from device')}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {!isLoading && !stalePage && !error && (data?.total ?? 0) > DEVICE_INVENTORY_WINDOW && (
        <nav className={styles.pagination} aria-label={t('Device library')}>
          <button type="button" disabled={offset === 0}
            onClick={() => goToOffset(Math.max(0, offset - DEVICE_INVENTORY_WINDOW))}>
            {t('Previous')}
          </button>
          <span>{t('Page {page} of {pages}', {
            page: Math.floor(offset / DEVICE_INVENTORY_WINDOW) + 1,
            pages: Math.ceil((data?.total ?? 0) / DEVICE_INVENTORY_WINDOW),
          })}</span>
          <button type="button"
            disabled={offset + DEVICE_INVENTORY_WINDOW >= (data?.total ?? 0)}
            onClick={() => goToOffset(offset + DEVICE_INVENTORY_WINDOW)}>
            {t('Next')}
          </button>
        </nav>
      )}
    </>
  );
}
