import { Fragment, useEffect, useId, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, Users } from 'lucide-react';
import { apiGet, apiPatch, apiPost } from '../lib/api';
import { clampOffset } from '../lib/pagination';
import { relativeWhen } from '../lib/relativeTime';
import { useT } from '../lib/i18n';
import { type Device } from '../components/DeviceInventory';
import { DeviceSettings, SharePlaceHelp } from '../components/DeviceSettings';
import { DeviceSummary } from '../components/DeviceSummary';
import { EmptyState } from '../components/EmptyState';
import { SpinnerCentered } from '../components/Spinner';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './AdminDevices.module.css';

interface AdminDevice extends Device {
  user: { id: number; name: string };
}

interface AdminDevicePage {
  devices: AdminDevice[];
  limit: number;
  offset: number;
  total: number;
}

const ADMIN_DEVICE_PAGE_SIZE = 50;

function AdminDeviceCard({ device, children }: { device: AdminDevice; children: React.ReactNode }) {
  const t = useT();
  const [expanded, setExpanded] = useState(false);
  const disclosureId = useId();
  const detailsId = `${disclosureId}-details`;
  const progressLabelId = `${disclosureId}-seed-progress`;
  const kind = device.kind_label || device.kind || device.type;
  const identity = [kind, device.model].filter(Boolean).join(' · ');
  const highlightAndNoteCount = (device.highlights ?? 0) + (device.notes ?? 0);
  const inventoryCount = device.inventory_count ?? 0;
  const seededBooks = device.seeded_books ?? 0;
  const seedTotal = seededBooks + (device.unseeded_books ?? 0);
  const seedValueText = t('{seeded} of {total} books seeded', {
    seeded: seededBooks,
    total: seedTotal,
  });

  return (
    <li
      className={styles.card}
      data-active={device.active}
      data-expanded={expanded}
      data-testid="admin-device-card"
    >
      <header>
        <div>
          <h3>{device.type === 'webreader' && device.label === 'Browser' ? t('Browser') : device.label}</h3>
        </div>
        <span className={device.active ? styles.stateOk : styles.stateMuted}>
          {device.active ? t('Active') : t('Inactive')}
        </span>
      </header>

      <div className={styles.compactSummary} data-testid="admin-device-summary">
        <p className={styles.identity}>{identity}</p>
        <p className={styles.lastSeen}>{t('Last seen: {when}', {
          when: device.last_seen ? relativeWhen(device.last_seen) : t('Never'),
        })}</p>

        {(highlightAndNoteCount > 0 || inventoryCount > 0) && (
          <ul className={styles.summaryCounts} role="list" aria-label={t('Device summary')}>
            {highlightAndNoteCount > 0 && (
              <li>{t('{n} highlights and notes', { n: highlightAndNoteCount })}</li>
            )}
            {inventoryCount > 0 && (
              <li>{t('{n} books in latest inventory', { n: inventoryCount })}</li>
            )}
          </ul>
        )}

        {seedTotal > 0 && (
          <div className={styles.seedProgress}>
            <p>
              <span id={progressLabelId}>{t('Seeded books')}</span>
              <span>{seededBooks} / {seedTotal}</span>
            </p>
            <div
              className={styles.seedMeter}
              role="progressbar"
              aria-labelledby={progressLabelId}
              aria-valuemin={0}
              aria-valuemax={seedTotal}
              aria-valuenow={seededBooks}
              aria-valuetext={seedValueText}
            >
              <span style={{ width: `${(seededBooks / seedTotal) * 100}%` }} />
            </div>
          </div>
        )}
      </div>

      {children}
      <button
        id={disclosureId}
        type="button"
        className={styles.disclosure}
        aria-expanded={expanded}
        aria-controls={detailsId}
        onClick={() => setExpanded((current) => !current)}
      >
        <span>{expanded ? t('Hide device details') : t('Show device details')}</span>
        <ChevronDown size={17} aria-hidden="true" focusable={false} />
      </button>
      {expanded && (
        <div id={detailsId} className={styles.details} aria-labelledby={disclosureId}>
          <DeviceSummary device={device} />
        </div>
      )}
    </li>
  );
}

export function AdminDevices() {
  const t = useT();
  const queryClient = useQueryClient();
  const sharing = useMutation({
    mutationFn: ({ target, share_place }: { target: string | number; share_place: boolean }) =>
      typeof target === 'number'
        ? apiPost('/api/admin/devices/share-place', { user_id: target, share_place })
        : apiPatch(`/api/admin/devices/${target}`, { share_place }),
    onSuccess: async () => {
      await Promise.all(['admin-devices', 'annotation-devices'].map(key =>
        queryClient.invalidateQueries({ queryKey: [key] })));
    },
  });
  const failed = sharing.isError && sharing.variables.target;
  const [offset, setOffset] = useState(0);
  const { data, isLoading, error } = useQuery<AdminDevicePage>({
    queryKey: ['admin-devices', offset],
    queryFn: () => apiGet(
      `/api/admin/devices?limit=${ADMIN_DEVICE_PAGE_SIZE}&offset=${offset}`,
    ),
  });
  const correctedOffset = data
    ? clampOffset(offset, data.total, ADMIN_DEVICE_PAGE_SIZE)
    : offset;
  const stalePage = correctedOffset !== offset;
  useEffect(() => {
    if (stalePage) setOffset(correctedOffset);
  }, [correctedOffset, stalePage]);
  const layout = {
    title: t('Device administration'), icon: PAGE_ICONS.devices, back: { href: '/admin', label: t('Admin') },
  };
  if (isLoading || stalePage) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  const devices = data?.devices ?? [];
  // The API sorts by user, so a user's devices are contiguous on the page;
  // regroup here to render a header per account (presentational only).
  const groups: { user: AdminDevice['user']; devices: AdminDevice[] }[] = [];
  for (const device of devices) {
    const last = groups[groups.length - 1];
    if (last && last.user.id === device.user.id) last.devices.push(device);
    else groups.push({ user: device.user, devices: [device] });
  }
  return (
    <PageLayout {...layout}>
      {error ? (
        <EmptyState message={t('Could not load the device board.')} />
      ) : devices.length === 0 ? (
        <EmptyState message={t('No registered devices.')} />
      ) : (
        <>
          {(data?.total ?? 0) > ADMIN_DEVICE_PAGE_SIZE && <p role="status" className={styles.countLine}>{t('Page {page} of {pages}', {
            page: Math.floor(offset / ADMIN_DEVICE_PAGE_SIZE) + 1,
            pages: Math.ceil((data?.total ?? 0) / ADMIN_DEVICE_PAGE_SIZE),
          })}</p>}
          {devices.some(device => device.place_control === 'per_device') && (
            <p id="share-place-help" className={styles.placeHelp}>
              <strong>{t('Share my place')}</strong> <SharePlaceHelp />
            </p>
          )}
          <ul className={styles.list} role="list" data-testid="admin-device-list">
            {groups.map((group) => (
              <Fragment key={group.user.id}>
                <li className={styles.groupHeader}>
                  <h2>
                    <Users size={15} aria-hidden="true" focusable="false" />
                    {group.user.name}
                  </h2>
                  {group.devices.length > 1 && <p className={styles.groupMeta}>{t('{n} devices · {m} active', {
                    n: group.devices.length,
                    m: group.devices.filter((device) => device.active).length,
                  })}</p>}
                  {group.devices.filter(device => device.place_control === 'per_device').length > 1 && (
                    <div className={styles.actions}>
                      <span>{t('Share my place')}</span>
                      <button type="button" disabled={sharing.isPending}
                        onClick={() => sharing.mutate({ target: group.user.id, share_place: true })}>
                        {t('Turn on for all')}
                      </button>
                      <button type="button" disabled={sharing.isPending}
                        onClick={() => sharing.mutate({ target: group.user.id, share_place: false })}>
                        {t('Turn off for all')}
                      </button>
                      {failed === group.user.id && <span role="alert">{t('Could not save Share my place. Try again.')}</span>}
                    </div>
                  )}
                </li>
                {group.devices.map((device) => (
                  <AdminDeviceCard key={device.public_id} device={device}>
                    <DeviceSettings device={device} sharePlaceGates admin={{
                      pending: sharing.isPending,
                      failed: failed === device.public_id,
                      onChange: share_place => sharing.mutate({ target: device.public_id, share_place }),
                    }} />
                  </AdminDeviceCard>
                ))}
              </Fragment>
            ))}
          </ul>
          {(data?.total ?? 0) > ADMIN_DEVICE_PAGE_SIZE && (
            <nav className={styles.pagination} aria-label={t('Device administration')}>
              <button type="button" disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - ADMIN_DEVICE_PAGE_SIZE))}>
                {t('Previous')}
              </button>
              <span>{t('Page {page} of {pages}', {
                page: Math.floor(offset / ADMIN_DEVICE_PAGE_SIZE) + 1,
                pages: Math.ceil((data?.total ?? 0) / ADMIN_DEVICE_PAGE_SIZE),
              })}</span>
              <button type="button"
                disabled={offset + ADMIN_DEVICE_PAGE_SIZE >= (data?.total ?? 0)}
                onClick={() => setOffset(offset + ADMIN_DEVICE_PAGE_SIZE)}>
                {t('Next')}
              </button>
            </nav>
          )}
        </>
      )}
    </PageLayout>
  );
}
