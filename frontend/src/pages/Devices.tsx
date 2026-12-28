import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'wouter';
import { ChevronRight, Globe, Plus, Smartphone } from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';
import { useMe } from '../lib/queries';
import { clampOffset } from '../lib/pagination';
import { relativeWhen } from '../lib/relativeTime';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT, type TFunction } from '../lib/i18n';
import { SpinnerCentered } from '../components/Spinner';
import { type Device } from '../components/DeviceInventory';
import { KoboPairing } from '../components/KoboPairing';
import { DeviceBook } from '../components/DeviceBook';
import { PageLayout } from '../components/PageLayout';
import { SignIns } from '../components/SignIns';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Devices.module.css';

interface DevicePage {
  devices: Device[]; limit: number; offset: number; total: number;
  /** Server switch for Share my place (spec 2026-10-11 §12); the UI stays as before while it is off. */
  share_place_gates?: boolean;
}

const DEVICE_PAGE_SIZE = 100;

/** The account Browser is stored as "Browser"; show it in the reader's language.
 *  Use the same name as its detail page and reading-source heading. */
function sourceName(device: Device, t: TFunction, sharePlace = false): string {
  if (device.type !== 'webreader' || device.label !== 'Browser') return device.label;
  return sharePlace ? t('Web reader') : t('Browser');
}

export function Devices() {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const me = useMe().data;
  // The device's own page removes it, then comes back here for the Undo.
  const [undoDevice, setUndoDevice] = useState<Device | null>(
    () => (window.history.state as { removedDevice?: Device } | null)?.removedDevice ?? null);
  useEffect(() => { if (window.history.state?.removedDevice) window.history.replaceState(null, ''); }, []);
  const [pairing, setPairing] = useState(() => window.location.hash === '#kobo-pairing'
    || new URLSearchParams(window.location.search).has('pair'));
  const [deviceOffset, setDeviceOffset] = useState(0);
  const undoRef = useRef<HTMLButtonElement>(null);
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
  const sharePlaceGates = data?.share_place_gates === true;
  const displayName = (device: Device) => sourceName(device, t, sharePlaceGates);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['annotation-devices'] });
  const restore = useMutation({
    mutationFn: (device: Device) => apiPost(`/api/annotations/devices/${device.public_id}/restore`),
    onSuccess: async () => {
      setUndoDevice(null); await refresh(); announce(t('Device restored.'));
      document.getElementById('main')?.focus();
    },
  });

  useEffect(() => { if (undoDevice) undoRef.current?.focus(); }, [undoDevice]);

  const devices = data?.devices ?? [];
  // Once someone has an e-reader, how to pair one waits behind a button. It stays open
  // when the first device arrives, so the page doesn't change under the person pairing it.
  const noReader = !!data && !devices.some(device => device.type !== 'webreader');
  useEffect(() => { if (noReader) setPairing(true); }, [noReader]);
  // Browser rows come back by themselves; an active row never belongs here.
  const removedDevices = (removed.data?.devices ?? []).filter(device => !device.active && device.type !== 'webreader');
  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / DEVICE_PAGE_SIZE));
  const currentPage = Math.floor(deviceOffset / DEVICE_PAGE_SIZE) + 1;
  const section = (group: 'ereaders' | 'browsers') => {
            const grouped = devices.filter(device => (device.type === 'webreader') === (group === 'browsers'))
              .sort((a, b) => (b.last_seen ?? '').localeCompare(a.last_seen ?? ''));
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
                <p className={styles.sectionHint}>{t('Every browser you sign in with shares one place in each book.')}</p>
              )}
          <ul className={styles.list} role="list">
            {grouped.map((device) => (
            <li key={device.public_id} className={`${styles.card} ${styles.cardOpens}`}>
              <div className={styles.cardHead}>
                {device.type === 'webreader'
                  ? <Globe size={20} aria-hidden="true" focusable={false} className={styles.cardIcon} />
                  : <Smartphone size={20} aria-hidden="true" focusable={false} className={styles.cardIcon} />}
                <div className={styles.cardTitleWrap}>
                  <h3 className={styles.cardName}><Link className={styles.cardLink} href={`/account/devices/${device.public_id}`}>{displayName(device)}</Link></h3>
                  <p className={styles.deviceMeta}>
                    {device.type !== 'webreader' && device.model && device.model !== displayName(device) && `${device.model} · `}
                    {t('Last seen {when}', { when: relativeWhen(device.last_seen) })}
                  </p>
                </div>
                <ChevronRight size={20} aria-hidden="true" focusable={false} className={styles.cardMore} />
              </div>
              {device.last_read && <DeviceBook book={{ ...device.last_read, read_at: null }} />}
            </li>
            ))}
          </ul>
            </section>;
  };
  return (
    <PageLayout width="text" title={t('Devices and browsers')} icon={PAGE_ICONS.devices}
      back={{ href: '/account', label: t('Account') }}>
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
          {section('ereaders')}
        </>
      )}
      {removed.isError && !error && <div className={styles.loadError}>
        <p role="alert">{t('Could not load devices and browsers.')}</p>
        <button type="button" className={styles.primaryButton} onClick={() => void removed.refetch()}>{t('Try again')}</button>
      </div>}
      {!isLoading && !staleDevicePage && (pairing
        ? <KoboPairing devices={devices} enabled={!!me?.features?.kobo_sync}
          koreaderEnabled={!!me?.features?.koreader_sync} isAdmin={!!me?.role?.admin} />
        : <button type="button" className={styles.pairAnother} onClick={() => setPairing(true)}>
          <Plus size={18} aria-hidden="true" focusable={false} /> {t('Pair another e-reader')}
        </button>)}
      {!isLoading && !staleDevicePage && !error && section('browsers')}
      {!isLoading && !staleDevicePage && !error && (data?.total ?? 0) > DEVICE_PAGE_SIZE && (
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
      {!isLoading && !staleDevicePage && <SignIns />}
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
                  disabled={restore.isPending}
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
      {undoDevice && <div className={styles.toast}>
        <span>{t('{name} removed.', { name: displayName(undoDevice) })}</span>
        <button ref={undoRef} type="button" disabled={restore.isPending} onClick={() => restore.mutate(undoDevice)}>{t('Undo')}</button>
        <span role="alert" className={styles.undoError}>{restore.isError && restore.variables?.public_id === undoDevice.public_id ? t('Could not restore this source. Try again.') : ''}</span>
      </div>}
    </PageLayout>
  );
}
