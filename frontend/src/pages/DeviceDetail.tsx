import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { Link } from 'wouter';
import { Pencil } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { apiGet } from '../lib/api';
import { clampOffset, clampPage } from '../lib/pagination';
import { useT } from '../lib/i18n';
import { formatDay, relativeWhen } from '../lib/relativeTime';
import { annotationDeviceLabel, highlightHref, isInBook } from '../lib/annotationDevices';
import { DeviceInventory, type Device } from '../components/DeviceInventory';
import { DeviceBook } from '../components/DeviceBook';
import { RemoveDevice, RenameDevice } from '../components/DeviceManage';
import { DeviceSettings, hasSettings } from '../components/DeviceSettings';
import { DeviceSleepScreen } from '../components/DeviceSleepScreen';
import { EmptyState } from '../components/EmptyState';
import { SpinnerCentered } from '../components/Spinner';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './DeviceDetail.module.css';

type AnnotationType = 'highlight' | 'note' | 'dogear';
type Tab = AnnotationType | 'all';

interface DeviceAnnotation {
  annotation_id: string;
  book_id: number;
  annotation_type: string | null;
  highlighted_text: string | null;
  highlight_color: string | null;
  note_text: string | null;
  chapter_progress: number | null;
  source: string | null;
  position_type?: string | null;
  created_at: string | null;
  origin_device_id: string | null;
  assigned_device_id: string | null;
  book: { id: number; title: string | null };
}

interface AnnotationPayload {
  device: Device;
  annotations: DeviceAnnotation[];
  devices: Record<string, { label: string; model: string | null; type: string }>;
  page: number;
  pages: number;
  page_size: number;
  total: number;
  role: 'origin' | 'assigned';
  type: AnnotationType;
}

interface PositionRow {
  book_id: number;
  book: { id: number; title: string | null; cover_url?: string | null };
  progress_percent: number | null;
  location_type: string | null;
  location_value: string | null;
  client_modified_at: string | null;
  server_modified_at: string;
  /** Explicit degraded marker from the API: this row is armed for a position
      repair that the device collects on its next sync. */
  rehydrate_needed?: boolean;
}

interface PositionsPayload {
  device?: Device;
  positions: PositionRow[];
  limit: number;
  offset: number;
  total: number;
}

const POSITION_PAGE_SIZE = 100;
/** Enough to see what someone is in the middle of; the rest is one tap away. */
const POSITIONS_FIRST = 4;

/* Kobo's own highlight palette (the names arrive from the device as data).
   Unknown names fall back to the theme accent rather than disappearing. */
const HIGHLIGHT_COLORS: Record<string, string> = {
  yellow: '#e8c547',
  pink: '#e58bb1',
  blue: '#6ea8e0',
  green: '#7fc06c',
  purple: '#b08ad9',
  orange: '#e08a4c',
};

function formatStorage(bytes: number): string {
  const gibibytes = bytes / (1024 ** 3);
  return gibibytes >= 1 ? `${gibibytes.toFixed(1)} GB` : `${(bytes / (1024 ** 2)).toFixed(1)} MB`;
}

const TABS: { id: Tab; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'highlight', label: 'Highlights' },
  { id: 'note', label: 'Notes' },
  { id: 'dogear', label: 'Dog-ears' },
];

function AnnotationList({ payload, loading, error }: {
  payload?: AnnotationPayload;
  loading: boolean;
  error: unknown;
}) {
  const t = useT();
  if (loading) return <p role="status" className={styles.panelStatus}>{t('Loading device annotations…')}</p>;
  if (error) return <p role="alert" className={styles.panelAlert}>{t('Could not load device annotations.')}</p>;
  const rows = payload?.annotations ?? [];
  if (!rows.length) return <p role="status" className={styles.panelStatus}>{t('Nothing in this category yet.')}</p>;
  return (
    <>
      {(payload?.total ?? 0) > rows.length && <p role="status" className={styles.countLine}>{t('Showing {shown} of {total} annotations.', {
        shown: rows.length, total: payload?.total ?? 0,
      })}</p>}
      <ul className={styles.annotationList} role="list">
        {rows.map((row) => (
          <li key={`${row.book_id}:${row.annotation_id}`} className={styles.annotationRow}>
            {row.highlight_color && (
              <span
                className={styles.colorChip}
                style={{ background: HIGHLIGHT_COLORS[row.highlight_color] ?? 'var(--accent)' }}
                role="img"
                aria-label={`${t('Highlight color')}: ${row.highlight_color}`}
              />
            )}
            <Link href={`/book/${row.book_id}/annotations`}>
              {row.book.title || t('Book {id}', { id: row.book_id })}
            </Link>
            {row.highlighted_text && <blockquote>{row.highlighted_text}</blockquote>}
            {row.note_text && <p>{row.note_text}</p>}
            <small>
              {[
                payload?.role === 'origin' ? null : annotationDeviceLabel(row.origin_device_id, payload?.devices ?? {}, row.source ?? '', row.source ?? '', t('Browser')),
                row.chapter_progress == null
                ? null
                : `${Math.round(row.chapter_progress * 100)}%`,
              ].filter(Boolean).join(' · ')}
            </small>
            {row.highlighted_text && isInBook(row.position_type) && (
              <Link className={styles.openInBook} href={highlightHref(row.book_id, row.annotation_id)}>{t('Open in book')}</Link>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

function PositionList({ data, loading, error, publicId }: {
  data?: PositionsPayload;
  loading: boolean;
  error: unknown;
  publicId: string;
}) {
  const t = useT();
  const [all, setAll] = useState(false);
  if (loading) return <p role="status" className={styles.panelStatus}>{t('Loading reading positions…')}</p>;
  if (error) return <p role="alert" className={styles.panelAlert}>{t('Could not load reading positions.')}</p>;
  const positions = data?.positions ?? [];
  if (!positions.length) return <p className={styles.nothing}>{t('Nothing read on this device yet.')}</p>;
  const total = data?.total ?? positions.length;
  const shown = all || total > POSITION_PAGE_SIZE ? positions : positions.slice(0, POSITIONS_FIRST);
  return (
    <>
      <ul className={styles.positionList} role="list">
        {shown.map((position) => (
          <li key={position.book_id}>
            <DeviceBook
              book={{
                book_id: position.book_id, title: position.book.title, cover_url: position.book.cover_url,
                progress_percent: position.progress_percent,
                read_at: position.client_modified_at || position.server_modified_at,
              }}
              note={position.rehydrate_needed ? t('Position repair queued') : undefined}
              openAt={`/read/${position.book_id}?source=${encodeURIComponent(`device:${publicId}`)}`} />
          </li>
        ))}
      </ul>
      {shown.length < positions.length && (
        <button type="button" className={styles.showAll} onClick={() => setAll(true)}>
          {t('Show all {n}', { n: positions.length })}
        </button>
      )}
    </>
  );
}

export function DeviceDetail({ publicId }: { publicId: string }) {
  const t = useT();
  const [tab, setTab] = useState<Tab>('all');
  const [renaming, setRenaming] = useState(false);
  const renameRef = useRef<HTMLButtonElement>(null);
  const closeRename = useCallback(() => {
    setRenaming(false);
    requestAnimationFrame(() => renameRef.current?.focus());
  }, []);
  const [sleepDevice, setSleepDevice] = useState<Device | null>(null);
  const sleepInvokerRef = useRef<HTMLButtonElement>(null);
  const closeSleepScreen = useCallback(() => {
    setSleepDevice(null);
    requestAnimationFrame(() => sleepInvokerRef.current?.focus());
  }, []);
  useEffect(() => { setSleepDevice(null); setRenaming(false); }, [publicId]);
  const [role, setRole] = useState<'origin' | 'assigned'>('origin');
  const [page, setPage] = useState(1);
  const [positionOffset, setPositionOffset] = useState(0);
  const [retainedDevice, setRetainedDevice] = useState<{
    publicId: string;
    device: Device;
  } | null>(null);
  const registry = useQuery<{ devices: Device[]; share_place_gates?: boolean }>({
    queryKey: ['annotation-devices'],
    queryFn: () => apiGet('/api/annotations/devices?limit=100'),
  });
  const positions = useQuery<PositionsPayload>({
    queryKey: ['device-positions', publicId, positionOffset],
    queryFn: () => apiGet(
      `/api/annotations/devices/${publicId}/positions?limit=${POSITION_PAGE_SIZE}&offset=${positionOffset}`,
    ),
  });
  const annotations = useQuery<AnnotationPayload>({
    queryKey: ['device-annotations', publicId, tab, role, page],
    queryFn: () => apiGet(
      `/api/annotations/devices/${publicId}/annotations?${tab === 'all' ? '' : `type=${tab}&`}role=${role}&page=${page}`,
    ),
  });
  const correctedAnnotationPage = annotations.data
    ? clampPage(page, annotations.data.pages)
    : page;
  const staleAnnotationPage = correctedAnnotationPage !== page;
  useEffect(() => {
    if (staleAnnotationPage) setPage(correctedAnnotationPage);
  }, [correctedAnnotationPage, staleAnnotationPage]);
  const correctedPositionOffset = positions.data
    ? clampOffset(positionOffset, positions.data.total, POSITION_PAGE_SIZE)
    : positionOffset;
  const stalePositionPage = correctedPositionOffset !== positionOffset;
  useEffect(() => {
    if (stalePositionPage) setPositionOffset(correctedPositionOffset);
  }, [correctedPositionOffset, stalePositionPage]);
  const resolvedDevice = useMemo(
    // Detail responses belong to this requested publicId's query keys. A
    // migrated alias legitimately returns the canonical device's public id.
    () => positions.data?.device || annotations.data?.device
      || registry.data?.devices.find((candidate) => candidate.public_id === publicId),
    [annotations.data, positions.data, publicId, registry.data],
  );
  useEffect(() => {
    if (resolvedDevice) setRetainedDevice({ publicId, device: resolvedDevice });
  }, [publicId, resolvedDevice]);
  // A query-key change temporarily clears annotations.data. Retain only the
  // device already resolved for this public id so switching tabs cannot replace
  // the whole tablist with the loading spinner and destroy keyboard focus.
  const device = resolvedDevice
    || (retainedDevice?.publicId === publicId ? retainedDevice.device : undefined);

  const selectTab = (next: Tab) => {
    setTab(next);
    setPage(1);
  };
  const onTabKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const buttons = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'),
    );
    const current = buttons.indexOf(event.target as HTMLButtonElement);
    if (current < 0) return;
    let next = current;
    if (event.key === 'ArrowRight') next = (current + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (current - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    else return;
    event.preventDefault();
    selectTab(TABS[next].id);
    buttons[next]?.focus();
  };

  const layout = {
    width: 'text', icon: PAGE_ICONS.devices, back: { href: '/account/devices', label: t('E-readers') },
  } as const;
  if (!device && (registry.isLoading || positions.isLoading || annotations.isLoading)) {
    return <PageLayout {...layout} title="…"><SpinnerCentered size={40} /></PageLayout>;
  }
  if (!device) {
    return (
      <PageLayout {...layout} title={t('E-reader not found')}>
        <EmptyState message={t('This e-reader is unavailable or belongs to another account.')} />
      </PageLayout>
    );
  }
  const activePanelId = `device-panel-${tab}`;
  const sharePlaceGates = registry.data?.share_place_gates === true;
  const isBrowser = device.type === 'webreader';
  const browserName = sharePlaceGates ? t('Web reader') : t('Browser');
  // The list knows a device's settings and storage; the other answers only who it is.
  const listed = registry.data?.devices.find(candidate => candidate.public_id === device.public_id);
  const known = listed ?? device;
  const name = isBrowser && known.label === 'Browser' ? browserName : known.label;
  // Highlights can be moved to a device by hand. Only then is there a second list to see.
  const counts = annotations.data?.device ?? listed;
  const moved = role === 'assigned'
    || (counts?.origin_annotation_count != null && counts.annotation_count !== counts.origin_annotation_count);
  const noAnnotations = tab === 'all' && role === 'origin' && !moved && annotations.data?.total === 0;
  const facts = isBrowser ? [] : [
    [t('Model'), known.model],
    [t('Software'), known.firmware],
    [t('First seen'), formatDay(known.first_seen)],
    [t('Storage'), known.storage_free != null && known.storage_total != null
      ? t('{free} free of {total}', { free: formatStorage(known.storage_free), total: formatStorage(known.storage_total) }) : null],
  ].filter((fact): fact is [string, string] => !!fact[1]);
  return (
    <PageLayout {...layout} title={name}
      actions={listed?.active && !renaming && <button ref={renameRef} type="button" className={styles.rename}
        aria-label={t('Rename {name}', { name })} onClick={() => setRenaming(true)}>
        <Pencil size={18} aria-hidden="true" focusable={false} /></button>}
      hint={[isBrowser ? null : device.kind_label || device.type, t('Last seen {when}', { when: relativeWhen(device.last_seen) })]
        .filter(Boolean).join(' · ')}>
      {renaming && listed && <RenameDevice device={listed} onDone={closeRename} />}
      <section className={styles.section} aria-labelledby="device-positions-heading">
        <h2 id="device-positions-heading">{isBrowser ? t('Read in the browser') : t('Read on this device')}</h2>
        <PositionList data={positions.data} publicId={publicId}
          loading={positions.isLoading || stalePositionPage} error={positions.error} />
        {!stalePositionPage && (positions.data?.total ?? 0) > POSITION_PAGE_SIZE && (
          <nav className={styles.pagination} aria-label={t('Reading positions')}>
            <button type="button" disabled={positionOffset === 0}
              onClick={() => setPositionOffset(Math.max(0, positionOffset - POSITION_PAGE_SIZE))}>
              {t('Previous')}
            </button>
            <span>{t('Page {page} of {pages}', {
              page: Math.floor(positionOffset / POSITION_PAGE_SIZE) + 1,
              pages: Math.ceil((positions.data?.total ?? 0) / POSITION_PAGE_SIZE),
            })}</span>
            <button type="button"
              disabled={positionOffset + POSITION_PAGE_SIZE >= (positions.data?.total ?? 0)}
              onClick={() => setPositionOffset(positionOffset + POSITION_PAGE_SIZE)}>
              {t('Next')}
            </button>
          </nav>
        )}
      </section>

      {listed && (hasSettings(listed, sharePlaceGates) || (device.type === 'koreader' && device.active)) && (
        <section className={styles.section} aria-labelledby="device-settings-heading">
          <h2 id="device-settings-heading">{t('Settings')}</h2>
          <DeviceSettings device={listed} sharePlaceGates={sharePlaceGates} />
          {device.type === 'koreader' && device.active && <button ref={sleepInvokerRef} type="button"
            className={styles.showAll} onClick={() => setSleepDevice({ ...device })}>{t('Sleep screen')}</button>}
        </section>
      )}

      <section className={styles.section} aria-labelledby="device-annotations-heading">
        <h2 id="device-annotations-heading">{t('Highlights and notes')}</h2>
        {noAnnotations ? <p className={styles.nothing}>{t('None from here yet.')}</p> : <>
          {moved && <label className={styles.assignedToggle}>
            <input type="checkbox" checked={role === 'assigned'}
              onChange={(event) => {
                setRole(event.target.checked ? 'assigned' : 'origin');
                setPage(1);
              }} />
            <span>{t('Show annotations assigned to this device')}</span>
          </label>}
          <div className={styles.tabs} role="tablist" aria-label={t('Highlights and notes')} onKeyDown={onTabKeyDown}>
            {TABS.map((item) => (
              <button key={item.id} id={`device-tab-${item.id}`} type="button" role="tab"
                aria-selected={tab === item.id} aria-controls={`device-panel-${item.id}`}
                tabIndex={tab === item.id ? 0 : -1} onClick={() => selectTab(item.id)}>
                {t(item.label)}
              </button>
            ))}
          </div>
          <div id={activePanelId} className={styles.panel} role="tabpanel"
            aria-labelledby={`device-tab-${tab}`} tabIndex={0}>
            <AnnotationList payload={annotations.data}
              loading={annotations.isLoading || staleAnnotationPage} error={annotations.error} />
            {!staleAnnotationPage && (annotations.data?.pages ?? 0) > 1 && (
              <nav className={styles.pagination} aria-label={t('Annotation pages')}>
                <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                  {t('Previous')}
                </button>
                <span>{t('Page {page} of {pages}', { page, pages: annotations.data?.pages ?? 1 })}</span>
                <button type="button" disabled={page >= (annotations.data?.pages ?? 1)}
                  onClick={() => setPage(page + 1)}>
                  {t('Next')}
                </button>
              </nav>
            )}
          </div>
        </>}
      </section>

      {!isBrowser && <section className={styles.section} aria-labelledby="device-library-heading">
        <h2 id="device-library-heading">{t('Device library')}</h2>
        <DeviceInventory device={device} />
      </section>}

      {facts.length > 0 && <section className={styles.section} aria-labelledby="device-about-heading">
        <h2 id="device-about-heading">{t('About this device')}</h2>
        <dl className={styles.facts}>
          {facts.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
        </dl>
      </section>}
      {listed?.active && <RemoveDevice device={listed} name={name} />}
      {sleepDevice && <DeviceSleepScreen key={sleepDevice.public_id} device={sleepDevice} onClose={closeSleepScreen} />}
    </PageLayout>
  );
}
