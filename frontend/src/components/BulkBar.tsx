import { useState, useRef, useEffect } from 'react';
import { selectionNeedsAdding } from '../lib/bulkOwnership';
import { useLocation } from 'wouter';
import { Archive, ArchiveRestore, Check, X, BookCopy, BookX, BookMinus, BookPlus, ChevronDown, ChevronUp, Trash2, CheckCheck, Pencil, Combine, Sparkles, TabletSmartphone, Tag as TagIcon, UserPlus } from 'lucide-react';
import {
  useActiveDeliveryDevices, useAdminUsers, useBulkActions, useChangeManagedLibrary, useShelves, useMe, useMergeBooks, useSendBooksToDevice,
} from '../lib/queries';
import { useT } from '../lib/i18n';
import { MetadataTypeahead } from './MetadataTypeahead';
import { SeriesNumbering, type NumberedBook } from './SeriesNumbering';
import { Spinner } from './Spinner';
import { useShelfDrag } from './ShelfDrag';
import { ApiError, type DeliveryDevice, type MetadataListMode, type MetadataUpdate } from '../lib/api';
import { bulkRemovalFailureReason, managedLibraryFailureReason, managedLibrarySummary } from '../lib/bulkRemoval';
import type { BulkFailureDetail } from '../lib/bulkResults';
import { canDeleteBooks, canEditShelf } from '../lib/permissions';
import { devicesByLastUse, rememberDevice, sendFailureReason, sendSummary } from '../lib/deviceSend';
import { useBulkReport } from '../lib/useBulkReport';
import { startReview } from '../lib/reviewQueue';
import styles from './BulkBar.module.css';

interface BulkBarProps {
  ids: number[];
  /** The books the page has loaded, so a failure can name the book. */
  books: readonly (NumberedBook & { in_my_library?: boolean; archived?: boolean })[];
  personalLibrary: boolean;
  /** The list is a shared shelf, which can hold books outside the reader's library. */
  sharedShelf?: boolean;
  onClear: () => void;
  /** Keep only failed ids selected so invoking the same action retries them. */
  onRetryable: (failedIds: number[]) => void;
  /** Successfully changed ids, including deletions with cleanup warnings.
   *  Pages can refresh their results and retain only retryable selections. */
  onChanged?: (changedIds: number[]) => void;
  onBusyChange?: (busy: boolean) => void;
  /** Prevent starting a mutation while the full-view selection request is in flight. */
  actionsDisabled?: boolean;
  /** The tag whose page this selection was made on (#1703): offers a direct
   *  "remove this tag" action so the user need not retype it. */
  currentTag?: string;
  /** The shelf this selection was made on, when its books can be taken off it. */
  currentShelf?: number;
}

export function BulkSelectionBar({ count, onClear, children, sticky = false, busy = false, iconsOnPhone = false }: {
  count: number; onClear: () => void; children: React.ReactNode; sticky?: boolean; busy?: boolean;
  /** The actions show only their icons on a phone; a button there lists them by name (#3376). */
  iconsOnPhone?: boolean;
}) {
  const t = useT();
  const [named, setNamed] = useState(false);
  const barRef = useRef<HTMLDivElement>(null);

  /* #1756 — the floating variant is a fixed overlay, so the page's last row
     can never scroll out from under it unless the document gains bottom room.
     The bar publishes its own rendered height as --bulk-bar-h on <html>; the
     catalog's scroll padding keys off that variable, so the clearance tracks
     the bar's ACTUAL wrapped height (two rows of icon buttons on a narrow
     phone, one on desktop) instead of a guessed constant. Only the floating
     variant measures — the sticky one is in flow and overlays nothing. The
     metadata panel is deliberately NOT measured: it is a transient overlay
     with its own scroll, and padding the page out behind it would be absurd. */
  useEffect(() => {
    if (sticky) return;
    const el = barRef.current;
    if (!el) return;
    const root = document.documentElement;
    const publish = () => {
      root.style.setProperty('--bulk-bar-h', `${Math.ceil(el.getBoundingClientRect().height)}px`);
    };
    publish();
    const observer = new ResizeObserver(publish);
    observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.removeProperty('--bulk-bar-h');
    };
  }, [sticky]);

  return (
    <div ref={barRef} className={`${styles.bar} ${sticky ? styles.sticky : ''} ${iconsOnPhone ? styles.icons : ''} ${named ? styles.named : ''}`}
      role="region" aria-label={t('{n} selected', { n: count })}
      onKeyDown={(event) => { if (event.key === 'Escape') setNamed(false); }}>
      <span className={styles.count}>{t('{n} selected', { n: count })}</span>
      {iconsOnPhone && (
        <button type="button" className={styles.names} aria-expanded={named} onClick={() => setNamed((shown) => !shown)}>
          {named ? <ChevronDown size={16} aria-hidden="true" focusable={false} /> : <ChevronUp size={16} aria-hidden="true" focusable={false} />}
          {named ? t('Hide names') : t('Show names')}
        </button>
      )}
      {/* The list closes once something is chosen; a button that opens a list of its own keeps it. */}
      <div className={styles.actions} onClick={(event) => {
        const button = (event.target as HTMLElement).closest('button');
        if (button && !button.hasAttribute('aria-haspopup')) setNamed(false);
      }}>{children}</div>
      <button className={styles.clear} onClick={onClear} disabled={busy} aria-label={t('Clear selection')}>
        <X size={18} aria-hidden="true" focusable={false} />
      </button>
    </div>
  );
}

/** A button that opens a short list to pick from. A disclosure, not an ARIA
 *  menu: plain buttons, Tab-through and Escape. */
function PickButton({ icon, label, disabled, items, onPick }: {
  icon: React.ReactNode; label: string; disabled: boolean;
  items: { key: string | number; label: string }[]; onPick: (index: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false); };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);
  return (
    <div className={styles.shelfWrap} ref={ref}>
      <button type="button" className={styles.action} disabled={disabled}
        aria-haspopup="true" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {icon} {label}
      </button>
      {open && (
        <div className={styles.shelfMenu}>
          {items.map((item, index) => (
            <button key={item.key} type="button" className={styles.shelfItem}
              onClick={() => { setOpen(false); onPick(index); }}>
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Floating action bar for the catalog's multi-select mode. Uses per-book
 *  accounting whether the server receives individual requests or bounded
 *  membership batches. */
export function BulkBar({ ids, books, personalLibrary, onClear, onRetryable, onChanged, onBusyChange,
  actionsDisabled = false, currentTag, currentShelf, sharedShelf = false }: BulkBarProps) {
  const t = useT();
  const me = useMe().data;
  const [location, navigate] = useLocation();
  const { markRead, setArchived, addToShelf, removeFromShelf, deleteBooks, removeFromMyLibrary, addToMyLibrary, setMetadata } = useBulkActions();
  const mergeBooks = useMergeBooks();
  const sendBooks = useSendBooksToDevice();
  const canSend = !!me?.role?.download && !me.role.anonymous;
  const devices = devicesByLastUse(useActiveDeliveryDevices(canSend).data?.devices ?? []);
  const { data: shelvesData } = useShelves();
  const isAdmin = !!me?.role?.admin;
  const managedUsers = (useAdminUsers(isAdmin).data?.items ?? [])
    .filter((user) => isAdmin && user.library_mode === 'personal_library' && user.id !== me?.id);
  const changeManaged = useChangeManagedLibrary();
  const [metaOpen, setMetaOpen] = useState(false);
  const [listMode, setListMode] = useState<MetadataListMode>('add');
  const [numbers, setNumbers] = useState<Map<number, number> | null>(null);
  const [meta, setMeta] = useState({ tags: '', series: '', publishers: '', languages: '', authors: '' });

  const canDelete = canDeleteBooks(me);
  const editableShelves = (shelvesData?.items ?? []).filter((s) => canEditShelf(me, s));
  const shelfDrag = useShelfDrag();
  const busy = !!shelfDrag?.busy || markRead.isPending || setArchived.isPending || addToShelf.isPending || deleteBooks.isPending
    || removeFromShelf.isPending
    || removeFromMyLibrary.isPending || changeManaged.isPending || addToMyLibrary.isPending
    || setMetadata.isPending || mergeBooks.isPending || sendBooks.isPending;
  const actionsBusy = busy || actionsDisabled;
  useEffect(() => {
    onBusyChange?.(busy);
  }, [busy, onBusyChange]);
  useEffect(() => () => onBusyChange?.(false), [onBusyChange]);
  const count = ids.length;
  // Whole-archive views say per book whether it is in the user's library. One
  // chosen book outside it, or one never loaded ("select all"), makes this a
  // selection to add: the reading actions only work on books in the library.
  const canAdd = personalLibrary && selectionNeedsAdding(ids, books, sharedShelf);

  const reportAccounting = useBulkReport(books, onRetryable);

  const onMerge = () => {
    if (count < 2) return;
    if (!window.confirm(t('Merge {n} books into the first selected? The others are removed after their formats are copied over.', { n: count }))) return;
    mergeBooks.mutate(ids, { onSuccess: () => { onChanged?.(ids); onClear(); } });
  };

  const onDelete = () => {
    if (!window.confirm(t('Permanently delete {n} selected book(s) from the global library for every user? The books and all their files will be erased from the server. This cannot be undone.', { n: count }))) return;
    deleteBooks.mutate(ids, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const warnings = result.warningIds.length;
        const failed = result.failedIds.length;
        let message = warnings
          ? t('{succeeded} book(s) permanently deleted; {warnings} deleted with cleanup warnings; {failed} failed.', {
            succeeded, warnings, failed,
          })
          : failed
            ? t('{succeeded} book(s) permanently deleted from the global library for every user; {failed} failed.', { succeeded, failed })
            : t('{n} book(s) permanently deleted from the global library for every user.', { n: succeeded });
        for (const warning of result.warnings) {
          message += ' ' + t('Cleanup warning for book {id}: {message}', {
            id: warning.id,
            message: warning.message,
          });
        }
        reportAccounting(result, message, { assertive: warnings > 0 });
        if (succeeded || warnings) onChanged?.([...result.succeededIds, ...result.warningIds]);
        if (!failed) onClear();
      },
    });
  };

  const onRemoveFromMyLibrary = () => {
    if (!window.confirm(t("Remove {n} selected book(s) from your library? They leave your library and your OPDS feed. They are also removed from any regular shelves you added them to. Nothing is deleted from the global library. Highlights, notes, bookmarks, and reading progress are kept. If you use Kobo's built-in sync, the books also leave each Kobo device on your account at its next sync; other e-readers keep downloaded copies.", { n: count }))) return;
    removeFromMyLibrary.mutate(ids, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        let message = failed
          ? t('{succeeded} book(s) removed from your library; {failed} failed.', { succeeded, failed })
          : t('{n} book(s) removed from your library.', { n: succeeded });
        const tooLarge = result.errors.find((error) =>
          error instanceof ApiError && error.detail?.code === 'batch_too_large');
        let tooLargeReason: string | undefined;
        if (tooLarge instanceof ApiError) {
          const maxItems = tooLarge.detail?.max_items;
          tooLargeReason = typeof maxItems === 'number'
            ? t('The server rejected a batch as too large (maximum {max} books).', { max: maxItems })
            : t('The server rejected a batch as too large.');
        }
        const failureReasonFor = (failure: BulkFailureDetail) =>
          failure.code === 'batch_too_large' && tooLargeReason
            ? tooLargeReason
            : bulkRemovalFailureReason(failure, t);
        reportAccounting(result, message, { failureReasonFor });
        if (succeeded) onChanged?.(result.succeededIds);
        if (!failed) onClear();
      },
    });
  };

  const onAddToMyLibrary = () => addToMyLibrary.mutate(ids, {
    onSuccess: (result) => {
      const succeeded = result.succeededIds.length;
      const failed = result.failedIds.length;
      reportAccounting(result, failed
        ? t('{succeeded} book(s) added to your library; {failed} failed.', { succeeded, failed })
        : t('{n} book(s) added to your library.', { n: succeeded }));
      if (succeeded) onChanged?.(result.succeededIds);
      if (!failed) onClear();
    },
  });

  // The selection stays, so that the same books can go to another user as well.
  const addToUser = (user: { id: number; name: string }) =>
    changeManaged.mutate({ userId: user.id, operation: 'add', ids }, {
      onSuccess: (result) => reportAccounting(
        result,
        managedLibrarySummary(t, 'add', user.name, result.succeededIds.length, result.failedIds.length),
        { failureReasonFor: (failure) => managedLibraryFailureReason(failure, t) },
      ),
    });

  const doMarkRead = (read: boolean) => {
    // The opposite button doesn't bring back which of them were read before (#3376).
    if (count > 1 && !window.confirm(read
      ? t('Mark {n} selected books as read?', { n: count })
      : t('Mark {n} selected books as unread?', { n: count }))) return;
    markRead.mutate({ ids, read }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('{succeeded} updated; {failed} failed.', { succeeded, failed })
          : (read ? t('{n} marked as read.', { n: succeeded }) : t('{n} marked as unread.', { n: succeeded })));
        if (succeeded) onChanged?.(result.succeededIds);
      },
    });
  };

  // Archived books are only ever listed together, on the Archived page.
  const archived = books.some((book) => book.archived && ids.includes(book.id));
  const doArchive = () =>
    setArchived.mutate({ ids, archived: !archived }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('{succeeded} updated; {failed} failed.', { succeeded, failed })
          : archived
            ? t('{n} book(s) unarchived.', { n: succeeded })
            : t('{n} book(s) archived. You can find them under Archived.', { n: succeeded }));
        if (succeeded) onChanged?.(result.succeededIds);
        if (!failed) onClear();
      },
    });

  const doAddToShelf = (shelfId: number) => {
    addToShelf.mutate({ ids, shelfId }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('{succeeded} added to the shelf; {failed} failed.', { succeeded, failed })
          : t('{n} book(s) added to the shelf.', { n: succeeded }));
        if (succeeded) onChanged?.(result.succeededIds);
      },
    });
  };

  const doRemoveFromShelf = () => {
    if (currentShelf === undefined) return;
    removeFromShelf.mutate({ ids, shelfId: currentShelf }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('{succeeded} removed from the shelf; {failed} failed.', { succeeded, failed })
          : t('{n} book(s) removed from the shelf.', { n: succeeded }));
        if (succeeded) onChanged?.(result.succeededIds);
        if (!failed) onClear();
      },
    });
  };

  const doSend = (device: DeliveryDevice) => {
    rememberDevice(device.public_id);
    sendBooks.mutate({ ids, device: device.public_id }, {
      onSuccess: (result) => {
        reportAccounting(result, sendSummary(result, device.label, t), {
          failureReasonFor: (failure) => sendFailureReason(failure, t),
        });
        if (!result.failedIds.length) onClear();
      },
    });
  };

  const canEdit = !!me?.role?.edit;
  const applyMeta = () => {
    // Only send the fields the editor actually filled. list_mode is attached
    // after this check so selecting a mode alone cannot issue empty writes.
    const fields: MetadataUpdate = {};
    if (meta.tags.trim()) fields.tags = meta.tags.trim();
    // Series is single-valued, so Remove has nothing to apply it to; the input
    // is hidden in that mode and a value typed earlier must not be sent.
    if (listMode !== 'remove' && meta.series.trim()) fields.series = meta.series.trim();
    if (meta.publishers.trim()) fields.publishers = meta.publishers.trim();
    if (meta.languages.trim()) fields.languages = meta.languages.trim();
    if (meta.authors.trim()) fields.authors = meta.authors.trim();
    const numbering = listMode !== 'remove' ? numbers : null;
    if (Object.keys(fields).length === 0 && !numbering) return;
    if (listMode === 'replace' && Object.keys(fields).length && !window.confirm(t(
      'Replace metadata for {n} selected book(s)? Those books will lose their existing values in every filled field.',
      { n: count },
    ))) return;
    fields.list_mode = listMode;
    setMetadata.mutate({ ids, fields, numbers: numbering ?? undefined }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('Metadata applied to {succeeded}; {failed} failed.', { succeeded, failed })
          : t('Metadata applied to {n} book(s).', { n: succeeded }));
        if (succeeded) onChanged?.(result.succeededIds);
        if (!failed) {
          setMetaOpen(false);
          setListMode('add');
          setMeta({ tags: '', series: '', publishers: '', languages: '', authors: '' });
        }
      },
    });
  };

  // #1703 — on a tag's own page, drop that one tag from the selection without
  // opening the editor. Books without it are left untouched by the server.
  const removeCurrentTag = () => {
    if (!currentTag) return;
    setMetadata.mutate({ ids, fields: { tags: currentTag, list_mode: 'remove' } }, {
      onSuccess: (result) => {
        const succeeded = result.succeededIds.length;
        const failed = result.failedIds.length;
        reportAccounting(result, failed
          ? t('Tag removed from {succeeded}; {failed} failed.', { succeeded, failed })
          : t('Tag removed from {n} book(s).', { n: succeeded }));
        if (succeeded) onChanged?.(result.succeededIds);
        // Books that lost the tag leave this tag's page; keep only failures
        // selected so the bar never counts books the user can no longer see.
        if (!failed) onRetryable([]);
      },
    });
  };

  return (
    <div className={styles.bulkStack}>
    {metaOpen && (
      <div className={styles.metaPanel} data-drag-scroll role="region" aria-label={t('Apply metadata')}>
        <fieldset className={styles.modeGroup}>
          <legend>{t('How should multi-value fields be applied?')}</legend>
          <div className={styles.modeChoices}>
            <label className={listMode === 'add' ? styles.modeActive : styles.modeChoice}>
              <input type="radio" name="bulk-list-mode" value="add"
                checked={listMode === 'add'} onChange={() => setListMode('add')} />
              {t('Add to existing')}
            </label>
            <label className={listMode === 'replace' ? styles.modeActive : styles.modeChoice}>
              <input type="radio" name="bulk-list-mode" value="replace"
                checked={listMode === 'replace'} onChange={() => setListMode('replace')} />
              {t('Replace existing')}
            </label>
            <label className={listMode === 'remove' ? styles.modeActive : styles.modeChoice}>
              <input type="radio" name="bulk-list-mode" value="remove"
                checked={listMode === 'remove'} onChange={() => setListMode('remove')} />
              {t('Remove these')}
            </label>
          </div>
        </fieldset>
        <p className={styles.metaHint} aria-live="polite">
          {listMode === 'add'
            ? t("New authors, tags, publishers, and languages will be added after each book's existing values. Filled single-value fields will be replaced.")
            : listMode === 'remove'
              ? t('The authors, tags, publishers, and languages you enter will be removed from each selected book. Books without them are left unchanged.')
              : t("Every filled field will replace each book's existing values.")}
        </p>
        <div className={styles.metaGrid}>
          <MetadataTypeahead field="authors" multi sep=" & " placeholder={t('Authors (separate with &)')} aria-label={t('Authors (separate with &)')}
            value={meta.authors} onChange={(authors) => setMeta((current) => ({ ...current, authors }))} />
          {listMode !== 'remove' && (
            <MetadataTypeahead field="series" multi={false} placeholder={t('Series')} aria-label={t('Series')}
            value={meta.series} onChange={(series) => setMeta((current) => ({ ...current, series }))} />
          )}
          <MetadataTypeahead field="tags" multi placeholder={t('Tags (comma separated)')} aria-label={t('Tags (comma separated)')}
            value={meta.tags} onChange={(tags) => setMeta((current) => ({ ...current, tags }))} />
          <MetadataTypeahead field="publishers" multi placeholder={t('Publishers (comma separated)')} aria-label={t('Publishers (comma separated)')}
            value={meta.publishers} onChange={(publishers) => setMeta((current) => ({ ...current, publishers }))} />
          <MetadataTypeahead field="languages" multi placeholder={t('Languages (comma separated)')} aria-label={t('Languages (comma separated)')}
            value={meta.languages} onChange={(languages) => setMeta((current) => ({ ...current, languages }))} />
        </div>
        {count > 1 && listMode !== 'remove' && (
          <SeriesNumbering ids={ids} books={books} series={meta.series} onChange={setNumbers} disabled={setMetadata.isPending} />
        )}
        <button className={styles.metaApply} onClick={applyMeta} disabled={actionsBusy}>
          {setMetadata.isPending ? t('Applying…') : t('Apply to {n} books', { n: count })}
        </button>
      </div>
    )}
    <BulkSelectionBar count={count} onClear={onClear} busy={busy} iconsOnPhone>
        {canAdd && (
          <button type="button" className={styles.actionPrimary} disabled={actionsBusy}
            onClick={onAddToMyLibrary}>
            <BookPlus size={15} aria-hidden="true" focusable={false} /> {t('Add to my library')}
          </button>
        )}
        {personalLibrary && !canAdd && (
          <button type="button" className={styles.actionPrimary} disabled={actionsBusy}
            onClick={onRemoveFromMyLibrary}>
            <BookMinus size={15} aria-hidden="true" focusable={false} /> {t('Remove from my library')}
          </button>
        )}
        {!canAdd && <>
        {!me?.role?.anonymous && <>
        <button className={styles.action} disabled={actionsBusy}
          onClick={() => doMarkRead(true)}>
          <CheckCheck size={15} aria-hidden="true" focusable={false} /> {t('Mark read')}
        </button>
        <button className={styles.action} disabled={actionsBusy}
          onClick={() => doMarkRead(false)}>
          <Check size={15} aria-hidden="true" focusable={false} /> {t('Mark unread')}
        </button>
        <button type="button" className={styles.action} disabled={actionsBusy} onClick={doArchive}>
          {archived
            ? <><ArchiveRestore size={15} aria-hidden="true" focusable={false} /> {t('Unarchive')}</>
            : <><Archive size={15} aria-hidden="true" focusable={false} /> {t('Archive')}</>}
        </button>
        </>}

        <PickButton icon={<BookCopy size={15} aria-hidden="true" focusable={false} />}
          label={t('Add to shelf')} disabled={actionsBusy || editableShelves.length === 0}
          items={editableShelves.map((shelf) => ({ key: shelf.id, label: shelf.name }))}
          onPick={(index) => doAddToShelf(editableShelves[index].id)} />

        {currentShelf !== undefined && (
          <button type="button" className={styles.action} disabled={actionsBusy} onClick={doRemoveFromShelf}>
            <BookX size={15} aria-hidden="true" focusable={false} /> {t('Remove from shelf')}
          </button>
        )}

        {devices.length === 1 ? (
          <button type="button" className={styles.action} disabled={actionsBusy}
            onClick={() => doSend(devices[0])}>
            <TabletSmartphone size={15} aria-hidden="true" focusable={false} />
            {' '}{t('Send to {name}', { name: devices[0].label })}
          </button>
        ) : devices.length > 1 && (
          <PickButton icon={<TabletSmartphone size={15} aria-hidden="true" focusable={false} />}
            label={t('Send to device')} disabled={actionsBusy}
            items={devices.map((device) => ({ key: device.public_id, label: device.label }))}
            onPick={(index) => doSend(devices[index])} />
        )}
        </>}

        {managedUsers.length > 0 && (
          <PickButton icon={<UserPlus size={15} aria-hidden="true" focusable={false} />}
            label={t("Add to a user's library")} disabled={actionsBusy}
            items={managedUsers.map((user) => ({ key: user.id, label: user.name }))}
            onPick={(index) => addToUser(managedUsers[index])} />
        )}

        {canEdit && (
          <button className={styles.action} disabled={actionsBusy} aria-expanded={metaOpen}
            onClick={() => {
              if (metaOpen) setListMode('add');
              setMetaOpen((open) => !open);
            }}>
            <Pencil size={15} aria-hidden="true" focusable={false} /> {t('Edit metadata')}
          </button>
        )}

        {canEdit && (
          <button type="button" className={styles.action} disabled={actionsBusy}
            onClick={() => navigate(startReview(ids, location + window.location.search))}>
            <Sparkles size={15} aria-hidden="true" focusable={false} /> {t('Fetch metadata')}
          </button>
        )}

        {canEdit && currentTag && (
          <button type="button" className={styles.action} disabled={actionsBusy} onClick={removeCurrentTag}>
            <TagIcon size={15} aria-hidden="true" focusable={false} /> {t('Remove tag "{tag}"', { tag: currentTag })}
          </button>
        )}

        {canEdit && count >= 2 && (
          <button className={styles.action} disabled={actionsBusy} onClick={onMerge}>
            <Combine size={15} aria-hidden="true" focusable={false} /> {t('Merge')}
          </button>
        )}

        {canDelete && (
          <button type="button" className={styles.actionDanger} disabled={actionsBusy} onClick={onDelete}>
            <Trash2 size={15} aria-hidden="true" focusable={false} /> {t('Delete from the global library')}
          </button>
        )}

        {busy && <Spinner size={16} />}
    </BulkSelectionBar>
    </div>
  );
}
