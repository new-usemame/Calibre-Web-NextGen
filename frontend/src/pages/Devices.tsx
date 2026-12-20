import { useCallback, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'wouter';
import { ChevronLeft, Globe, MoreHorizontal, Pencil, Smartphone } from 'lucide-react';
import { apiDelete, apiGet, apiPatch, apiPost } from '../lib/api';
import { useMe } from '../lib/queries';
import { clampOffset } from '../lib/pagination';
import { parseApiTimestamp, relativeWhen } from '../lib/relativeTime';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { useT, type TFunction } from '../lib/i18n';
import { SpinnerCentered } from '../components/Spinner';
import { DeviceInventory, type Device } from '../components/DeviceInventory';
import { KoboPairing } from '../components/KoboPairing';
import { DeviceBookScope } from '../components/DeviceBookScope';
import { DeviceSleepScreen } from '../components/DeviceSleepScreen';
import styles from './Devices.module.css';

interface Counts { origin_count: number; assigned_count: number }
interface DevicePage {
  devices: Device[]; limit: number; offset: number; total: number;
  /** Server switch for Share my place (spec 2026-10-11 §12); the UI stays as before while it is off. */
  share_place_gates?: boolean;
}

const DEVICE_PAGE_SIZE = 100;

function formatStorage(bytes: number): string {
  const gibibytes = bytes / (1024 ** 3);
  if (gibibytes >= 1) return `${gibibytes.toFixed(1)} GB`;
  return `${(bytes / (1024 ** 2)).toFixed(1)} MB`;
}

function isDeviceStale(lastSeen: string | null): boolean {
  if (!lastSeen) return false;
  const timestamp = parseApiTimestamp(lastSeen);
  return timestamp !== null && Date.now() - timestamp > 30 * 86400000;
}

/** The account Browser is stored as "Browser"; show it in the reader's language.
 *  Use the same name as its detail page and reading-source heading. */
function sourceName(device: Device, t: TFunction, sharePlace = false): string {
  if (device.type !== 'webreader' || device.label !== 'Browser') return device.label;
  return sharePlace ? t('Web reader') : t('Browser');
}

function RemoveDialog({ device, name, counts, onCancel, onRemove, pending, error }: {
  device: Device; name: string; counts: Counts; onCancel: () => void; onRemove: () => void;
  pending: boolean; error: boolean;
}) {
  const t = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  useFocusTrap(dialogRef, { onClose: onCancel });
  const descriptionId = `remove-device-${device.public_id}`;
  return (
    <div className={styles.scrim}>
      <div ref={dialogRef} className={styles.dialog} role="alertdialog" aria-modal="true" tabIndex={-1}
        aria-labelledby={`${descriptionId}-title`} aria-describedby={descriptionId}>
        <h2 id={`${descriptionId}-title`}>{t('Remove {name}?', { name })}</h2>
        <div id={descriptionId}>
          {counts.origin_count > 0 && <p>{t('{n} annotations were made on this source. They are not deleted. Their origin history is kept.', { n: counts.origin_count })}</p>}
          {counts.assigned_count > 0 && <p>{t('{n} annotations assigned to this source will become Unknown device.', { n: counts.assigned_count })}</p>}
          <p>{device.type === 'webreader'
            ? t('Reading data is kept. Browser reappears when you next save reading progress or annotations.')
            : t('This device will no longer sync.')}</p>
        </div>
        <p role="alert" className={error ? styles.inventoryAlert : undefined}>{error ? t('Could not remove this source. Try again.') : ''}</p>
        <div className={styles.dialogActions}>
          <button type="button" className={styles.button} disabled={pending} onClick={onCancel}>{t('Cancel')}</button>
          <button type="button" className={styles.dangerButton} disabled={pending} onClick={onRemove}>{pending ? t('Removing…') : t('Remove device')}</button>
        </div>
      </div>
    </div>
  );
}

export function Devices() {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const me = useMe().data;
  const [editing, setEditing] = useState<string | null>(null);
  const [label, setLabel] = useState('');
  const [menu, setMenu] = useState<string | null>(null);
  const [sleepDevice, setSleepDevice] = useState<Device | null>(null);
  const sleepInvokerRef = useRef<HTMLButtonElement | null>(null);
  const closeSleepScreen = useCallback(() => {
    setSleepDevice(null);
    // The disclosure item has unmounted; restore to its persistent trigger.
    requestAnimationFrame(() => sleepInvokerRef.current?.focus());
  }, []);
  const [expandedInventory, setExpandedInventory] = useState<string | null>(null);
  const [removing, setRemoving] = useState<{ device: Device; counts: Counts } | null>(null);
  const [undoDevice, setUndoDevice] = useState<Device | null>(null);
  const [deviceOffset, setDeviceOffset] = useState(0);
  const [preflightError, setPreflightError] = useState(false);
  const [preflightPending, setPreflightPending] = useState(false);
  const [sharePending, setSharePending] = useState<ReadonlySet<string>>(() => new Set());
  const [shareError, setShareError] = useState<string | null>(null);
  const [alignPending, setAlignPending] = useState<ReadonlySet<string>>(() => new Set());
  const [alignError, setAlignError] = useState<string | null>(null);
  const preflightRef = useRef(false);
  const undoRef = useRef<HTMLButtonElement>(null);
  const focusedUndoRef = useRef<Device | null>(null);
  const restoreMenuFocusRef = useRef(false);
  const renameInvokerRef = useRef<HTMLButtonElement | null>(null);
  const menuInvokerRef = useRef<HTMLButtonElement | null>(null);
  const menuDismissLayerRef = useRef<HTMLDivElement | null>(null);
  const { data, isLoading, error, refetch } = useQuery<DevicePage>({
    queryKey: ['annotation-devices', deviceOffset],
    queryFn: () => apiGet(
      `/api/annotations/devices?active=true&limit=${DEVICE_PAGE_SIZE}&offset=${deviceOffset}`,
    ),
  });
  const removed = useQuery<DevicePage>({
    queryKey: ['annotation-devices', 'removed'],
    queryFn: () => apiGet(`/api/annotations/devices?active=false&limit=${DEVICE_PAGE_SIZE}`),
  });
  const correctedDeviceOffset = data
    ? clampOffset(deviceOffset, data.total, DEVICE_PAGE_SIZE)
    : deviceOffset;
  const staleDevicePage = correctedDeviceOffset !== deviceOffset;
  useEffect(() => {
    if (staleDevicePage) setDeviceOffset(correctedDeviceOffset);
  }, [correctedDeviceOffset, staleDevicePage]);
  useEffect(() => {
    if (menu === null) return undefined;
    const dismissLayer = menuDismissLayerRef.current;
    const dismissOnTouchStart = (event: TouchEvent) => {
      event.preventDefault();
      event.stopPropagation();
      setMenu(null);
    };
    const dismissOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      setMenu(null);
      menuInvokerRef.current?.focus();
    };
    dismissLayer?.addEventListener('touchstart', dismissOnTouchStart, { passive: false });
    document.addEventListener('keydown', dismissOnEscape);
    return () => {
      dismissLayer?.removeEventListener('touchstart', dismissOnTouchStart);
      document.removeEventListener('keydown', dismissOnEscape);
    };
  }, [menu]);
  const sharePlaceGates = data?.share_place_gates === true;
  const displayName = (device: Device) => sourceName(device, t, sharePlaceGates);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['annotation-devices'] });
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => apiPatch(`/api/annotations/devices/${id}`, { label: name }),
    onSuccess: () => { setEditing(null); refresh(); announce(t('Device renamed.')); },
  });
  const remove = useMutation({
    mutationFn: (device: Device) => apiDelete(`/api/annotations/devices/${device.public_id}`),
    onSuccess: (_result, device) => {
      setRemoving(null); restore.reset(); setUndoDevice(device); refresh();
      announce(t('{name} removed.', { name: displayName(device) }));
    },
  });
  const restore = useMutation({
    mutationFn: (device: Device) => apiPost(`/api/annotations/devices/${device.public_id}/restore`),
    onSuccess: async () => {
      setUndoDevice(null); await refresh(); announce(t('Device restored.'));
      document.getElementById('main')?.focus();
    },
  });

  // Share my place: the checkbox flips at once; a failed save puts it back
  // and says so beside it. One request per device at a time.
  const setCachedSharePlace = (id: string, value: boolean) => {
    queryClient.setQueryData<DevicePage>(['annotation-devices', deviceOffset], (old) => old && {
      ...old,
      devices: old.devices.map(item => (item.public_id === id ? { ...item, share_place: value } : item)),
    });
  };
  const toggleSharePlace = async (device: Device, next: boolean) => {
    const id = device.public_id;
    if (sharePending.has(id)) return;
    setShareError(null);
    setSharePending(prev => new Set(prev).add(id));
    await queryClient.cancelQueries({ queryKey: ['annotation-devices'] });
    setCachedSharePlace(id, next);
    try {
      const updated = await apiPatch<Partial<Device>>(`/api/annotations/devices/${id}`, { share_place: next });
      setCachedSharePlace(id, typeof updated?.share_place === 'boolean' ? updated.share_place : next);
    } catch {
      setCachedSharePlace(id, !next);
      setShareError(id);
    } finally {
      setSharePending((prev) => { const rest = new Set(prev); rest.delete(id); return rest; });
    }
  };

  // Align percentage (Kobo only): the same flow as Share my place.
  const setCachedAlignPercent = (id: string, value: boolean) => {
    queryClient.setQueryData<DevicePage>(['annotation-devices', deviceOffset], (old) => old && {
      ...old,
      devices: old.devices.map(item => (item.public_id === id ? { ...item, align_percent: value } : item)),
    });
  };
  const toggleAlignPercent = async (device: Device, next: boolean) => {
    const id = device.public_id;
    if (alignPending.has(id)) return;
    setAlignError(null);
    setAlignPending(prev => new Set(prev).add(id));
    await queryClient.cancelQueries({ queryKey: ['annotation-devices'] });
    setCachedAlignPercent(id, next);
    try {
      const updated = await apiPatch<Partial<Device>>(`/api/annotations/devices/${id}`, { align_percent: next });
      setCachedAlignPercent(id, typeof updated?.align_percent === 'boolean' ? updated.align_percent : next);
    } catch {
      setCachedAlignPercent(id, !next);
      setAlignError(id);
    } finally {
      setAlignPending((prev) => { const rest = new Set(prev); rest.delete(id); return rest; });
    }
  };

  const removePendingRef = useRef(false);
  removePendingRef.current = remove.isPending;
  const cancelRemoval = useCallback(() => {
    if (removePendingRef.current) return;
    setRemoving(null);
    // The disclosure item that opened the dialog has unmounted. Restore to
    // its surviving trigger after dialog cleanup and pending-state rendering.
    restoreMenuFocusRef.current = true;
  }, []);
  useEffect(() => {
    if (rename.isSuccess) renameInvokerRef.current?.focus();
  }, [rename.isSuccess]);
  useEffect(() => {
    if (!removing && restoreMenuFocusRef.current) {
      restoreMenuFocusRef.current = false;
      menuInvokerRef.current?.focus();
    }
  }, [removing]);
  useEffect(() => {
    if (!undoDevice) { focusedUndoRef.current = null; return; }
    if (!remove.isPending && focusedUndoRef.current !== undoDevice) {
      focusedUndoRef.current = undoDevice;
      undoRef.current?.focus();
    }
  }, [undoDevice, remove.isPending]);
  const openRemove = async (device: Device) => {
    if (preflightRef.current || remove.isPending || restore.isPending) return;
    preflightRef.current = true; setPreflightPending(true); setPreflightError(false); remove.reset();
    try {
      const counts = await apiGet<Counts>(`/api/annotations/devices/${device.public_id}/delete-preflight`);
      setMenu(null); setRemoving({ device, counts });
    } catch { setPreflightError(true); }
    finally { preflightRef.current = false; setPreflightPending(false); }
  };

  const devices = data?.devices ?? [];
  // Browser rows come back by themselves; an active row never belongs here.
  const removedDevices = (removed.data?.devices ?? []).filter(device => !device.active && device.type !== 'webreader');
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / DEVICE_PAGE_SIZE));
  const currentPage = Math.floor(deviceOffset / DEVICE_PAGE_SIZE) + 1;
  return (
    <div className={styles.container}>
      <Link href="/account" className={styles.back}><ChevronLeft size={16} aria-hidden="true" focusable={false} /> {t('Account')}</Link>
      <h1 className={styles.title}>{t('Devices and browsers')}</h1>
      {isLoading || staleDevicePage ? <SpinnerCentered size={40} /> : error ? (
        <div className={styles.loadError}>
          <p role="alert">{t('Could not load devices and browsers.')}</p>
          <button type="button" className={styles.primaryButton} onClick={() => { void refetch(); if (removed.isError) void removed.refetch(); }}>{t('Try again')}</button>
        </div>
      ) : devices.length === 0 ? (
        <section className={styles.empty}>
          <h2 className={styles.emptyTitle}>{t('No devices or browser reading data yet.')}</h2>
          <p>{t('Devices appear after their first sync. Browser appears after saving reading progress or annotations.')}</p>
          <a href="#kobo-pairing">{t('Pair an e-reader')}</a>
        </section>
      ) : (
        <>
          {totalPages > 1 && (
            <p role="status" className={styles.countLine}>{t('Page {page} of {pages}', {
              page: currentPage,
              pages: totalPages,
            })}</p>
          )}
          {['ereaders', 'browsers'].map((group) => {
            const grouped = devices.filter(device => (device.type === 'webreader') === (group === 'browsers'));
            if (!grouped.length) return null;
            const titleId = group === 'browsers' ? 'browser-reading-sources-title' : 'ereaders-title';
            return <section key={group} id={group === 'browsers' ? 'browser-reading-sources' : undefined}
              aria-labelledby={titleId} className={styles.section}>
              <h2 id={titleId} className={styles.sectionTitle}>
                {group === 'browsers'
                  ? <Globe size={18} aria-hidden="true" focusable={false} />
                  : <Smartphone size={18} aria-hidden="true" focusable={false} />}
                {group === 'browsers'
                  ? (sharePlaceGates ? t('Web reader') : t('Browser reading source'))
                  : t('E-readers')}
              </h2>
              {group === 'browsers' && (
                <p className={styles.sectionHint}>{t('All browsers and computers signed in to your account share one Browser reading source.')}</p>
              )}
          <ul className={styles.list} role="list">
            {grouped.map((device) => (
            <li key={device.public_id} className={styles.card}>
              <div className={styles.cardHead}>
                {device.type === 'webreader'
                  ? <Globe size={20} aria-hidden="true" focusable={false} className={styles.cardIcon} />
                  : <Smartphone size={20} aria-hidden="true" focusable={false} className={styles.cardIcon} />}
                <div className={styles.cardTitleWrap}>
                  {editing === device.public_id ? (
                    <form onSubmit={(event) => { event.preventDefault(); if (!rename.isPending && label.trim()) rename.mutate({ id: device.public_id, name: label.trim() }); }} className={styles.renameForm}>
                      <input autoFocus aria-label={t('Device name')} value={label} maxLength={60}
                        disabled={rename.isPending} aria-invalid={rename.isError || undefined}
                        aria-describedby={rename.isError ? `rename-error-${device.public_id}` : undefined}
                        onChange={(event) => setLabel(event.target.value)}
                        onKeyDown={(event) => { if (event.key === 'Escape' && !rename.isPending) { setEditing(null); renameInvokerRef.current?.focus(); } }} />
                      <button type="submit" disabled={!label.trim() || rename.isPending}>{t('Save')}</button>
                      <button type="button" disabled={rename.isPending} onClick={() => { setEditing(null); renameInvokerRef.current?.focus(); }}>{t('Cancel')}</button>
                      <span id={`rename-error-${device.public_id}`} role="alert" className={styles.renameError}>{rename.isError ? t('Could not rename this source. Try again.') : ''}</span>
                    </form>
                  ) : <h3 className={styles.cardName}><Link id={`device-name-${device.public_id}`} href={`/account/devices/${device.public_id}`}>{displayName(device)}</Link></h3>}
                  <p className={styles.deviceMeta}>{[device.model, device.firmware && `FW ${device.firmware}`].filter(Boolean).join(' · ')}</p>
                </div>
                <div className={styles.cardActions}>
                  <button type="button" aria-label={t('Rename {name}', { name: displayName(device) })}
                    disabled={rename.isPending || remove.isPending || restore.isPending || preflightPending}
                    onClick={(event) => { renameInvokerRef.current = event.currentTarget; rename.reset(); setEditing(device.public_id); setLabel(device.label); }}><Pencil size={17} aria-hidden="true" focusable={false} /></button>
                  <button type="button" aria-label={t('More actions for {name}', { name: displayName(device) })}
                    aria-expanded={menu === device.public_id}
                    disabled={rename.isPending || remove.isPending || preflightPending || restore.isPending}
                    className={menu === device.public_id ? styles.menuTriggerOpen : undefined}
                    onClick={(event) => {
                      menuInvokerRef.current = event.currentTarget;
                      setPreflightError(false);
                      setMenu(menu === device.public_id ? null : device.public_id);
                    }}>
                    <MoreHorizontal aria-hidden="true" focusable={false} />
                  </button>
                  {menu === device.public_id && <>
                    <div ref={menuDismissLayerRef} className={styles.menuDismissLayer} aria-hidden="true"
                      onPointerDown={(event) => {
                        if (event.pointerType === 'touch') return;
                        event.preventDefault();
                        event.stopPropagation();
                        setMenu(null);
                      }} />
                    <div className={styles.menu}>
                      <p role="alert" className={styles.menuError}>{preflightError ? t('Could not load removal details. Try again.') : ''}</p>
                      {device.type === 'koreader' && device.active && <button type="button" className={styles.sleepScreenAction}
                        onClick={() => {
                          sleepInvokerRef.current = menuInvokerRef.current;
                          setSleepDevice({ ...device });
                          setMenu(null);
                        }}>{t('Sleep screen')}</button>}
                      <button type="button" disabled={preflightPending} onClick={() => void openRemove(device)}>{preflightPending ? t('Loading…') : t('Remove device')}</button>
                    </div>
                  </>}
                </div>
              </div>

              <p className={styles.deviceStats}>
                {device.origin_annotation_count != null && <>
                  <span>{device.origin_annotation_count === 1
                    ? t('1 annotation from this source')
                    : t('{n} annotations from this source', { n: device.origin_annotation_count })}</span>
                </>}
                <span>{device.annotation_count === 1
                  ? t('1 annotation assigned to this source')
                  : t('{n} annotations assigned to this source', { n: device.annotation_count })}</span>
                <span>{t('Last seen {when}', { when: relativeWhen(device.last_seen) })}</span>
                {isDeviceStale(device.last_seen) && <span className={styles.stalePill}>{t('Not seen lately')}</span>}
              </p>
              {device.type !== 'webreader' && <p className={styles.deviceMeta}>{device.inventory_observed
                ? t('{n} books in latest inventory', { n: device.inventory_count })
                : t('Inventory not reported')}</p>}
              {device.type !== 'webreader' && device.storage_free != null && device.storage_total != null && (
                <p className={styles.storage}>
                  <span>{t('{free} free of {total}', {
                    free: formatStorage(device.storage_free), total: formatStorage(device.storage_total),
                  })}</span>
                  <span className={styles.storageMeter} aria-hidden="true">
                    <span style={{
                      width: `${device.storage_total > 0
                        ? Math.min(100, Math.max(0, ((device.storage_total - device.storage_free) / device.storage_total) * 100))
                        : 0}%`,
                    }} />
                  </span>
                </p>
              )}
              {sharePlaceGates && device.place_control === 'per_device' && (
                <div className={styles.sharePlace}>
                  <label className={styles.sharePlaceLabel}>
                    <input type="checkbox" checked={device.share_place === true}
                      disabled={sharePending.has(device.public_id)}
                      aria-labelledby={`share-place-${device.public_id} device-name-${device.public_id}`}
                      aria-describedby={shareError === device.public_id
                        ? `share-place-error-${device.public_id} share-place-help`
                        : 'share-place-help'}
                      onChange={event => void toggleSharePlace(device, event.currentTarget.checked)} />
                    <span id={`share-place-${device.public_id}`}>{t('Share my place')}</span>
                  </label>
                  <span id={`share-place-error-${device.public_id}`} role="alert" className={styles.sharePlaceError}>
                    {shareError === device.public_id ? t('Could not save Share my place. Try again.') : ''}
                  </span>
                </div>
              )}
              {sharePlaceGates && device.place_control === 'always_shared' && (
                <p className={styles.sharePlaceNote}>{t('Always shares its place. Install or update the NextGen Sync plugin on this device to choose.')}</p>
              )}
              {device.kind === 'kobo' && (
                <div className={styles.sharePlace}>
                  <label className={styles.sharePlaceLabel}>
                    <input type="checkbox" checked={device.align_percent === true}
                      disabled={alignPending.has(device.public_id)}
                      aria-labelledby={`align-percent-${device.public_id} device-name-${device.public_id}`}
                      aria-describedby={alignError === device.public_id
                        ? `align-percent-error-${device.public_id} align-percent-help-${device.public_id}`
                        : `align-percent-help-${device.public_id}`}
                      onChange={event => void toggleAlignPercent(device, event.currentTarget.checked)} />
                    <span id={`align-percent-${device.public_id}`}>{t("Align this Kobo's percentage with CrossPoint")}</span>
                  </label>
                  <span id={`align-percent-error-${device.public_id}`} role="alert" className={styles.sharePlaceError}>
                    {alignError === device.public_id ? t('Could not save the percentage setting. Try again.') : ''}
                  </span>
                  <p id={`align-percent-help-${device.public_id}`} className={styles.sharePlaceNote}>
                    {t("Off by default. When on, and this Kobo holds the current KEPUB, its place is shared as the percentage CrossPoint shows there, not the whole number the Kobo reports. KOReader, CrossPoint, Hardcover and the book page get that percentage, so the page Hardcover shows changes. The Kobo keeps its own value.")}
                  </p>
                </div>
              )}
              {(device.kind === 'koreader' || device.kind === 'kobo') && device.book_scope && (
                <DeviceBookScope key={JSON.stringify(device.book_scope)} id={device.public_id}
                  scope={device.book_scope} onSaved={() => { void refresh(); }} />
              )}
              {device.type !== 'webreader' && <button type="button" className={styles.inventoryToggle}
                aria-expanded={expandedInventory === device.public_id}
                aria-controls={`device-inventory-${device.public_id}`}
                onClick={() => setExpandedInventory(
                  expandedInventory === device.public_id ? null : device.public_id)}>
                {expandedInventory === device.public_id ? t('Hide device library') : t('View device library')}
              </button>}
              {device.type !== 'webreader' && expandedInventory === device.public_id && (
                <div id={`device-inventory-${device.public_id}`} className={styles.inventory}>
                  <DeviceInventory device={device} />
                </div>
              )}
            </li>
            ))}
          </ul>
            </section>;
          })}
          {sharePlaceGates && <p id="share-place-help" className={styles.sharePlaceHelp}>
            {t('Devices with this on open each book where you last stopped on any of them. Turn it off for a device someone else reads on.')}
          </p>}
          {(data?.total ?? 0) > DEVICE_PAGE_SIZE && (
            <nav className={styles.pagination} aria-label={t('Devices and browsers')}>
              <button
                type="button"
                disabled={deviceOffset === 0}
                onClick={() => setDeviceOffset(Math.max(0, deviceOffset - DEVICE_PAGE_SIZE))}
              >
                {t('Previous')}
              </button>
              <span>{t('Page {page} of {pages}', {
                page: currentPage,
                pages: totalPages,
              })}</span>
              <button
                type="button"
                disabled={deviceOffset + DEVICE_PAGE_SIZE >= (data?.total ?? 0)}
                onClick={() => setDeviceOffset(deviceOffset + DEVICE_PAGE_SIZE)}
              >
                {t('Next')}
              </button>
            </nav>
          )}
        </>
      )}
      {removed.isError && !error && <div className={styles.loadError}>
        <p role="alert">{t('Could not load devices and browsers.')}</p>
        <button type="button" className={styles.primaryButton} onClick={() => void removed.refetch()}>{t('Try again')}</button>
      </div>}
      {removedDevices.length > 0 && <section aria-labelledby="removed-devices-title" className={styles.section}>
        <h2 id="removed-devices-title" className={styles.sectionTitle}>{t('Removed devices')}</h2>
        <ul className={styles.list} role="list">
          {removedDevices.map(device => (
            <li key={device.public_id} className={styles.card}>
              <div className={styles.cardHead}>
                <Smartphone size={20} aria-hidden="true" focusable={false} className={styles.cardIcon} />
                <div className={styles.cardTitleWrap}>
                  <h3 className={styles.cardName}>{displayName(device)}</h3>
                  <p className={styles.deviceMeta}>{device.model}</p>
                </div>
                <button type="button" className={styles.primaryButton}
                  aria-label={t('Restore {name}', { name: displayName(device) })}
                  disabled={restore.isPending || remove.isPending || preflightPending}
                  onClick={() => restore.mutate(device)}>{t('Restore')}</button>
              </div>
              <p role="alert" className={styles.renameError}>
                {restore.isError && restore.variables?.public_id === device.public_id
                  && undoDevice?.public_id !== device.public_id
                  ? t('Could not restore this source. Try again.') : ''}
              </p>
            </li>
          ))}
        </ul>
      </section>}
      {!isLoading && !staleDevicePage && <KoboPairing devices={devices} enabled={!!me?.features?.kobo_sync}
        koreaderEnabled={!!me?.features?.koreader_sync} isAdmin={!!me?.role?.admin} />}
      {undoDevice && <div className={styles.toast}>
        <span>{t('{name} removed.', { name: displayName(undoDevice) })}</span>
        <button ref={undoRef} type="button" disabled={restore.isPending || remove.isPending || preflightPending} onClick={() => restore.mutate(undoDevice)}>{t('Undo')}</button>
        <span role="alert" className={styles.undoError}>{restore.isError && restore.variables?.public_id === undoDevice.public_id ? t('Could not restore this source. Try again.') : ''}</span>
      </div>}
      {removing && <RemoveDialog device={removing.device} name={displayName(removing.device)} counts={removing.counts}
        onCancel={cancelRemoval} pending={remove.isPending} error={remove.isError}
        onRemove={() => { if (!remove.isPending) remove.mutate(removing.device); }} />}
      {sleepDevice && <DeviceSleepScreen key={sleepDevice.public_id} device={sleepDevice} onClose={closeSleepScreen} />}
    </div>
  );
}
