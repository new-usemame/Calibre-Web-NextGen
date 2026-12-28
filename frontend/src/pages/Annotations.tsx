import { useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { Link } from 'wouter';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, Download, MoreHorizontal, Upload as UploadIcon } from 'lucide-react';
import { apiGet, apiPatch, apiPost, apiUrl } from '../lib/api';
import { useBook, useMe, useKoboTwoWayAnnotations, selectKoboTwoWayBook } from '../lib/queries';
import { useAnnouncer } from '../lib/a11y/announcer';
import { authorityLabel, opaqueLabel } from '../lib/koboTwoWay';
import { assignmentOverride, effectiveDevice, annotationDeviceLabel, annotationSourceLabel, assignmentToastReducer, type AssignmentToast } from '../lib/annotationDevices';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { BulkSelectionBar } from '../components/BulkBar';
import { VirtualizedList } from '../components/VirtualizedList';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import { SPA_ROUTES } from '../lib/routes';
import { highlightHref, isInBook } from '../lib/annotationDevices';
import styles from './Annotations.module.css';

interface Annotation {
  annotation_id: string; highlighted_text: string; highlight_color: string | null;
  /** 'unanchored' means a note ABOUT the book with no passage — it has neither a
   *  quote nor a colour, so it must not be drawn with either. NULL is legacy CFI. */
  position_type?: string | null;
  note_text: string | null; chapter_progress: number | null; source: string | null;
  origin_device_id: string | null; assigned_device_id: string | null;
  /* 'unanchored' is a THIRD state, not a flavour of unresolved: nothing failed to
   * resolve, so the row must not carry the "can't be shown in the book" warning. */
  anchor_status: 'ok' | 'unresolved' | 'unanchored';
}
interface DeviceSummary { label: string; model: string | null; type: string }
interface ActiveDevice extends DeviceSummary { public_id: string; active: boolean }
interface Payload { annotations: Annotation[]; annotation_count: number; devices: Record<string, DeviceSummary> }
type Entry = { kind: 'annotation'; annotation: Annotation } | { kind: 'group'; id: string | null; label: string; count: number };

/* The API normalises the stored wire hex to a display name (F-5769c9), so this
 * keys on names and must cover the WHOLE Kobo palette — pink and grey included.
 * Every organic highlight from a greyscale device (Clara BW) is grey; without a
 * grey entry they all fall through to yellow, which is the bug this page was
 * showing. `red` has no Kobo equivalent and is web-reader only. */
const COLOR_HEX: Record<string, string> = {
  yellow: '#e6c34a', red: '#d9534f', green: '#5cb85c', blue: '#5b9bd5',
  pink: '#e8afcf', grey: '#a0a0a0',
};
const CHUNK_SIZE = 500;

function chunks<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let index = 0; index < items.length; index += size) out.push(items.slice(index, index + size));
  return out;
}

export function Annotations({ id }: { id: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const book = useBook(id).data;
  const me = useMe().data;
  /* Stage 0 two-way sync state chip — read-only here; changes happen on the
   * Account page. Guests skip the query entirely (it would only 401). */
  const twoWay = useKoboTwoWayAnnotations({
    enabled: !!me && !me.role?.anonymous && !!me.features?.kobo_two_way_annotations,
  });
  const twoWayBook = selectKoboTwoWayBook(twoWay.data, Number(id));
  const { data, isLoading, error } = useQuery<Payload>({
    queryKey: ['annotations', id], queryFn: () => apiGet(`/annotations/${id}/data.json`),
  });
  const { data: registry } = useQuery<{ devices: ActiveDevice[] }>({
    queryKey: ['annotation-devices'], queryFn: () => apiGet('/api/annotations/devices?active=true'),
  });
  const [filter, setFilter] = useState<string>('all');
  const [group, setGroup] = useState<'book' | 'device'>('book');
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [assignments, setAssignments] = useState<Record<string, string | null>>({});
  const [failed, setFailed] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [toast, dispatchToast] = useReducer(assignmentToastReducer, null);
  const setToast = (next: AssignmentToast | null) => dispatchToast(next ? { type: 'show', toast: next } : { type: 'dismiss' });
  const filterFirstRef = useRef<HTMLButtonElement>(null);
  const selectAllRef = useRef<HTMLButtonElement>(null);
  const longPressRef = useRef<{ timer: ReturnType<typeof setTimeout>; annotationId: string } | null>(null);
  const suppressClickRef = useRef<string | null>(null);

  // Wouter reuses this component for /book/A/annotations → /book/B/annotations.
  // Reset all book-local state explicitly so selection and undo cannot leak.
  useEffect(() => {
    setFilter('all'); setGroup('book'); setSelecting(false); setSelected(new Set());
    setAssignments({}); setFailed(new Set()); setToast(null); setProgress(null);
  }, [id]);
  useEffect(() => {
    if (!data) return;
    setAssignments(Object.fromEntries(data.annotations.map((row) => [row.annotation_id, row.assigned_device_id])));
  }, [data]);
  useEffect(() => {
    if (selecting) selectAllRef.current?.focus();
  }, [selecting]);

  const annotations = data?.annotations ?? [];
  const devices = useMemo(() => ({
    ...data?.devices,
    ...Object.fromEntries((registry?.devices ?? []).map((device) => [device.public_id, device])),
  }), [data?.devices, registry?.devices]);
  const activeDevices = registry?.devices ?? [];
  const overrideOf = (row: Annotation) => assignmentOverride(row, assignments);
  const assignmentOf = (row: Annotation) => effectiveDevice(row, overrideOf(row));
  const deviceLabel = (deviceId: string | null) => annotationDeviceLabel(deviceId, devices, t('Unknown device'), t('Deleted device'), t('Browser'));
  const counts = useMemo(() => {
    const result = new Map<string, number>();
    annotations.forEach((row) => {
      const key = assignmentOf(row) || 'unknown';
      result.set(key, (result.get(key) || 0) + 1);
    });
    return result;
  }, [annotations, assignments]);
  const filters = useMemo(() => [
    { id: 'all', label: t('All'), count: annotations.length },
    { id: 'unknown', label: t('Unknown device'), count: counts.get('unknown') || 0 },
    ...Object.entries(devices).map(([deviceId, device]) => ({ id: deviceId, label: device.type === 'webreader' && device.label === 'Browser' ? t('Browser') : device.label, count: counts.get(deviceId) || 0 })),
  ].filter((item) => item.id === 'all' || item.count > 0), [annotations.length, counts, devices, t]);
  const filtered = annotations.filter((row) => filter === 'all' || (filter === 'unknown' ? !assignmentOf(row) : assignmentOf(row) === filter));
  const entries = useMemo<Entry[]>(() => {
    if (group === 'book') return filtered.map((annotation) => ({ kind: 'annotation', annotation }));
    const grouped = new Map<string, Annotation[]>();
    filtered.forEach((row) => {
      const key = assignmentOf(row) || 'unknown';
      grouped.set(key, [...(grouped.get(key) || []), row]);
    });
    const order = [...grouped.keys()].sort((a, b) => a === 'unknown' ? -1 : b === 'unknown' ? 1 : deviceLabel(a).localeCompare(deviceLabel(b)));
    return order.flatMap((key) => [
      { kind: 'group' as const, id: key === 'unknown' ? null : key, label: deviceLabel(key === 'unknown' ? null : key), count: grouped.get(key)!.length },
      ...grouped.get(key)!.map((annotation) => ({ kind: 'annotation' as const, annotation })),
    ]);
  }, [filtered, group, assignments, devices]);

  const setOneAssignment = async (row: Annotation, next: string | null) => {
    const previous = overrideOf(row);
    setAssignments((current) => ({ ...current, [row.annotation_id]: next }));
    try {
      await apiPatch(`/annotations/${id}/${encodeURIComponent(row.annotation_id)}`, { assigned_device_id: next });
      const label = deviceLabel(effectiveDevice(row, next));
      setToast({ text: t('Assigned to {name}.', { name: label }), undo: { [row.annotation_id]: previous } });
      announce(t('Assigned to {name}.', { name: label }));
    } catch {
      setAssignments((current) => ({ ...current, [row.annotation_id]: previous }));
      announce(t('Could not assign.'));
    }
  };

  const applyBulk = async (next: string | null, ids = [...selected]) => {
    if (!ids.length) return;
    const selectedIds = new Set(ids);
    const previous = Object.fromEntries(annotations.filter((row) => selectedIds.has(row.annotation_id)).map((row) => [row.annotation_id, overrideOf(row)]));
    setBusy(true); setProgress({ done: 0, total: ids.length }); setFailed(new Set());
    setAssignments((current) => ({ ...current, ...Object.fromEntries(ids.map((annotationId) => [annotationId, next])) }));
    const failures = new Set<string>();
    let done = 0;
    for (const batch of chunks(ids, CHUNK_SIZE)) {
      try {
        const response = await apiPost<{ results: { annotation_id: string; ok: boolean; error_code?: string }[] }>(
          '/api/annotations/assignments/bulk',
          { assigned_device_id: next, items: batch.map((annotation_id) => ({ book_id: Number(id), annotation_id })) },
        );
        response.results.forEach((result) => { if (!result.ok) failures.add(result.annotation_id); });
      } catch { batch.forEach((annotationId) => failures.add(annotationId)); }
      done += batch.length; setProgress({ done, total: ids.length });
    }
    setAssignments((current) => ({ ...current, ...Object.fromEntries([...failures].map((annotationId) => [annotationId, previous[annotationId]])) }));
    setSelected(new Set(failures)); setFailed(failures); setBusy(false); setProgress(null);
    const succeeded = ids.length - failures.size;
    const label = deviceLabel(next);
    const message = next === null
      ? (failures.size ? t('Original device attribution restored for {ok} of {total}.', { ok: succeeded, total: ids.length }) : t('Original device attribution restored for {n}.', { n: succeeded }))
      : (failures.size ? t('{ok} of {total} assigned to {name}.', { ok: succeeded, total: ids.length, name: label }) : t('{n} assigned to {name}.', { n: succeeded, name: label }));
    setToast({
      text: message,
      failed: failures.size,
      target: next,
      undo: Object.fromEntries(Object.entries(previous).filter(([annotationId]) => !failures.has(annotationId))),
    });
    announce(failures.size ? t('{n} failed.', { n: failures.size }) : message);
  };

  const undo = async () => {
    const previous = toast?.undo;
    if (!previous) return;
    setToast(null);
    const byTarget = new Map<string, string[]>();
    Object.entries(previous).forEach(([annotationId, target]) => {
      const key = target || 'unknown'; byTarget.set(key, [...(byTarget.get(key) || []), annotationId]);
    });
    for (const [target, idsToRestore] of byTarget) await applyBulk(target === 'unknown' ? null : target, idsToRestore);
    setToast(null); setSelected(new Set()); setFailed(new Set());
  };

  const layout = {
    width: 'text', title: `${t('Highlights and notes')}${book ? ` — ${book.title}` : ''}`,
    icon: PAGE_ICONS.annotations, back: { href: `/book/${id}`, label: t('Back to book') },
  } as const;
  if (isLoading) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  /* A colour we cannot name is announced as unknown, never as a specific one.
   * Two shapes reach here: null (the column is empty, or the device's colour
   * code was one we cannot resolve) and a non-null token this palette has no
   * entry for (a foreign vocabulary's name, a hex from a newer device, which
   * the API preserves rather than discards). Both are "unknown" to a reader;
   * telling a screen-reader user "Yellow" for either is the same category
   * error as painting it yellow. */
  const colorName = (color: string | null) => (color
    ? ({ yellow: t('Yellow'), red: t('Red'), green: t('Green'), blue: t('Blue'),
         pink: t('Pink'), grey: t('Grey') } as Record<string, string>)[color] || t('Unknown color')
    : t('Unknown color'));
  const sourceLabel = (source: string | null) => annotationSourceLabel(source, t);
  const readable = !!book?.formats?.some((entry) => ['EPUB', 'KEPUB'].includes(entry.format.toUpperCase()));
  const toggle = (annotationId: string) => setSelected((current) => {
    const next = new Set(current); if (next.has(annotationId)) next.delete(annotationId); else next.add(annotationId); return next;
  });
  const startLongPress = (annotationId: string, pointerType: string) => {
    if (selecting || !pointerType) return;
    const timer = setTimeout(() => {
      suppressClickRef.current = annotationId;
      setSelecting(true);
      setSelected(new Set([annotationId]));
      announce(t('1 selected.'));
      longPressRef.current = null;
    }, 550);
    longPressRef.current = { timer, annotationId };
  };
  const cancelLongPress = () => {
    if (longPressRef.current) clearTimeout(longPressRef.current.timer);
    longPressRef.current = null;
  };

  return (
    <PageLayout {...layout} count={annotations.length}>
      {/* Stage 0 per-book two-way state, surfaced honestly (a toggle alone
          would look broken: opted-in ≠ synced). Only shown when the user has
          opted in and this book has pipeline state. */}
      {twoWay.data?.enabled && twoWayBook && (
        <p className={styles.twoWayChip}>
          <Link href="/account">
            {t('Kobo highlight restore: {state}', { state: authorityLabel(t, twoWayBook, twoWay.data.scope) })}
          </Link>
          {opaqueLabel(t, twoWayBook) && <span className={styles.twoWayBlocked}>{opaqueLabel(t, twoWayBook)}</span>}
        </p>
      )}
      <div className={`${styles.filters} ${filters.length > 7 ? styles.filtersCollapsed : ''}`} role="radiogroup" aria-label={t('Filter by device')}
        onKeyDown={(event) => {
          if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
          event.preventDefault(); const index = filters.findIndex((item) => item.id === filter);
          const nextIndex = (index + (event.key === 'ArrowRight' ? 1 : -1) + filters.length) % filters.length;
          setFilter(filters[nextIndex].id);
          event.currentTarget.querySelectorAll<HTMLButtonElement>('button')[nextIndex]?.focus();
        }}>
        {filters.map((item, index) => <button key={item.id} ref={index === 0 ? filterFirstRef : undefined} type="button" role="radio"
          aria-checked={filter === item.id} tabIndex={filter === item.id ? 0 : -1}
          aria-label={t('{name}, {n} highlights and notes', { name: item.label, n: item.count })}
          className={filter === item.id ? styles.filterActive : styles.filter}
          onClick={() => { setFilter(item.id); setSelected(new Set()); }}>{item.label} <span>{item.count}</span></button>)}
      </div>
      <label className={`${styles.mobileFilter} ${filters.length > 7 ? styles.desktopFilterSelect : ''}`}>{t('Device')}
        <select value={filter} onChange={(event) => { setFilter(event.target.value); setSelected(new Set()); }}>
          {filters.map((item) => <option key={item.id} value={item.id}>{item.label} ({item.count})</option>)}
        </select>
      </label>
      <div className={styles.toolbar}>
        <div className={styles.viewActions}>
          <label>{t('Group by')}<select value={group} onChange={(event) => setGroup(event.target.value as 'book' | 'device')}><option value="book">{t('Book order')}</option><option value="device">{t('Device')}</option></select></label>
          <button type="button" onClick={() => { setSelecting(!selecting); setSelected(new Set()); setFailed(new Set()); }}>{selecting ? t('Done') : t('Select')}</button>
        </div>
        <div className={styles.dataActions}>
          <details className={styles.desktopDataAction}><summary><Download size={14} aria-hidden="true" /> {t('Export')}</summary><div className={styles.exportMenu}>
            {['md', 'csv', 'json'].map((format) => <a key={format} href={apiUrl(`/annotations/${id}/export.${format}`)} download target="_blank" rel="noopener">{format === 'md' ? 'Markdown' : format.toUpperCase()}</a>)}
          </div></details>
          <Link className={styles.desktopDataAction} href={`${SPA_ROUTES.importHighlights}?book=${id}`}><UploadIcon size={14} aria-hidden="true" /> {t('Import')}</Link>
          <details className={styles.mobileDataAction}><summary role="button" aria-label={t('Import and export')}><MoreHorizontal aria-hidden="true" /></summary>
            <div className={styles.exportMenu}>
              <strong>{t('Export')}</strong>
              {['md', 'csv', 'json'].map((format) => <a key={format} href={apiUrl(`/annotations/${id}/export.${format}`)} download target="_blank" rel="noopener">{format === 'md' ? 'Markdown' : format.toUpperCase()}</a>)}
              <Link href={`${SPA_ROUTES.importHighlights}?book=${id}`}><UploadIcon size={14} aria-hidden="true" /> {t('Import')}</Link>
            </div>
          </details>
        </div>
      </div>
      {selecting && <BulkSelectionBar count={selected.size} sticky onClear={() => { setSelecting(false); setSelected(new Set()); }}>
        <button ref={selectAllRef} type="button" onClick={() => setSelected(new Set(filtered.map((row) => row.annotation_id)))}>{t('Select all {n}', { n: filtered.length })}</button>
        <select aria-label={t('Assign selected to device')} disabled={!selected.size || busy} defaultValue=""
          onChange={(event) => { const value = event.target.value; if (value !== '') void applyBulk(value === 'unknown' ? null : value); event.currentTarget.value = ''; }}>
          <option value="" disabled>{t('Assign to device')}</option><option value="unknown">{t('Use original devices')}</option>
          {activeDevices.map((device) => <option key={device.public_id} value={device.public_id}>{device.type === 'webreader' && device.label === 'Browser' ? t('Browser') : device.label}</option>)}
        </select>
        {progress && <span>{t('{done} of {total}', { done: progress.done, total: progress.total })}</span>}
      </BulkSelectionBar>}
      {error ? <EmptyState message={error instanceof Error ? error.message : t('Could not load highlights and notes.')} /> : !annotations.length ?
        <EmptyState message={t('Nothing here yet. Highlight or write a note while reading, or import from a Kobo device.')} /> :
        <VirtualizedList items={entries} itemKey={(entry) => entry.kind === 'group' ? `group-${entry.id}` : entry.annotation.annotation_id}
          ariaLabel={t('Highlights and notes')} renderItem={(entry) => entry.kind === 'group' ? (
            <div className={styles.groupHeader}><strong>{entry.label}</strong><span>{entry.count}</span>
              {selecting && <button type="button" onClick={() => setSelected((current) => new Set([...current, ...filtered.filter((row) => assignmentOf(row) === entry.id).map((row) => row.annotation_id)]))}>{t('Select all in group')}</button>}
            </div>
          ) : (() => {
            const row = entry.annotation; const current = assignmentOf(row);
            /* A standalone note has no passage and no colour. Drawing the swatch and
             * the blockquote unconditionally puts a swatch beside an EMPTY quote — a
             * highlight that looks like it lost its text. Draw the row as what it is.
             * Credit: the rule and the reasoning come from #1544 on main; this keeps
             * them through the merge. (It used to be worse: the API projected a
             * default colour onto these rows, so the swatch was announced "Yellow".
             * It no longer does — see F-5769c9 — but the row still must not draw a
             * highlight's furniture.) */
            const unanchored = row.position_type === 'unanchored';
            const quoteName = (unanchored ? row.note_text || '' : row.highlighted_text).slice(0, 60);
            /* Announcing a note as "Select highlight" is the same category error in the
             * accessibility tree that the swatch is on screen — a screen-reader user
             * would be the only one still told this row is a highlight. */
            const selectLabel = unanchored
              ? t('Select note: {text}', { text: quoteName })
              : t('Select highlight: {text}', { text: quoteName });
            return <div className={`${styles.item} ${selecting ? styles.selecting : ''} ${failed.has(row.annotation_id) ? styles.failed : ''}`}
              onPointerDown={(event) => startLongPress(row.annotation_id, event.pointerType)}
              onPointerUp={cancelLongPress} onPointerCancel={cancelLongPress} onPointerMove={cancelLongPress}
              onClick={() => {
                if (suppressClickRef.current === row.annotation_id) { suppressClickRef.current = null; return; }
                if (selecting) toggle(row.annotation_id);
              }}>
              {selecting && <label className={styles.rowSelect} onClick={(event) => event.stopPropagation()}><input type="checkbox" checked={selected.has(row.annotation_id)} onChange={() => toggle(row.annotation_id)} aria-label={selectLabel} /><span className={styles.srOnly}>{selectLabel}</span></label>}
              {/* A colour we cannot name gets the neutral, not yellow: this swatch is
                  LABELLED, so painting yellow under an "Unknown color" label would tell a
                  sighted user one thing and a screen-reader user another. */}
              {!unanchored && <span className={styles.bar} role="img" aria-label={colorName(row.highlight_color)}
                style={{ background: (row.highlight_color && COLOR_HEX[row.highlight_color]) || 'var(--border)' }} />}
              <div className={styles.body}>
                {!unanchored && <blockquote className={styles.quote}>{row.highlighted_text}</blockquote>}{row.note_text && <p className={styles.note}>{row.note_text}</p>}
                <div className={styles.meta}><span>{sourceLabel(row.source)}</span><span aria-hidden="true">·</span>
                  {group === 'device' ? <span>{deviceLabel(current)}</span> : <select className={!current ? styles.unknown : ''} value={overrideOf(row) ?? 'unknown'}
                    aria-label={t('Device: {name}', { name: current ? deviceLabel(current) : t('unknown') })}
                    onClick={(event) => event.stopPropagation()} onChange={(event) => void setOneAssignment(row, event.target.value === 'unknown' ? null : event.target.value)}>
                    <option value="unknown">{row.origin_device_id ? t('Use original device: {name}', { name: deviceLabel(row.origin_device_id) }) : t('Unknown device')}</option>
                    {current && !activeDevices.some((device) => device.public_id === current) && overrideOf(row) !== null && <option value={current} disabled>{deviceLabel(current)}</option>}
                    {activeDevices.map((device) => <option key={device.public_id} value={device.public_id}>{device.type === 'webreader' && device.label === 'Browser' ? t('Browser') : device.label} — {device.model}</option>)}</select>}
                  {row.chapter_progress != null && <><span aria-hidden="true">·</span><span>{Math.round(row.chapter_progress * 100)}%</span></>}
                  {/* The reader looks for the words themselves, and says so when they aren't there. */}
                  {row.anchor_status === 'unresolved' && !!book && !(readable && row.highlighted_text) && <><span aria-hidden="true">·</span><span className={styles.anchorWarning}
                    title={t("Warning: the saved highlight could not be located in the current book. Its text is preserved.")} aria-label={t("Warning: the saved highlight could not be located in the current book. Its text is preserved.")}><AlertTriangle size={13} aria-hidden="true" focusable={false} />{t('Location unavailable')}</span></>}
                  {failed.has(row.annotation_id) && <span className={styles.failure}>{t('Not assigned')}</span>}
                  {readable && !selecting && isInBook(row.position_type) && <Link className={styles.openInBook} href={highlightHref(id, row.annotation_id)}>{t('Open in book')}</Link>}
                </div>
              </div>
            </div>;
          })()} />}
      {toast && <div className={styles.toast} role="status"><span>{toast.text}</span>{toast.failed ? <span>{t('{n} failed.', { n: toast.failed })}</span> : null}
        <button type="button" onClick={() => dispatchToast({ type: 'dismiss' })}>{t('Dismiss')}</button>
        {toast.undo && Object.keys(toast.undo).length > 0 && <button type="button" onClick={() => void undo()}>{t('Undo')}</button>}
        {toast.failed ? <button type="button" onClick={() => void applyBulk(toast.target ?? null)}>{t('Retry')}</button> : null}
      </div>}
    </PageLayout>
  );
}
