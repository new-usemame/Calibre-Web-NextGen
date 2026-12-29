import { useCallback, useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useLocation } from 'wouter';
import { apiDelete, apiGet, apiPatch } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { useT } from '../lib/i18n';
import type { Device } from './DeviceInventory';
import styles from '../pages/Devices.module.css';

interface Counts { origin_count: number; assigned_count: number }

export function RenameDevice({ device, onDone }: { device: Device; onDone: () => void }) {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const [label, setLabel] = useState(device.label);
  const rename = useMutation({
    mutationFn: (name: string) => apiPatch(`/api/annotations/devices/${device.public_id}`, { label: name }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['annotation-devices'] });
      void queryClient.invalidateQueries({ queryKey: ['device-positions'] });
      void queryClient.invalidateQueries({ queryKey: ['device-annotations'] });
      announce(t('Device renamed.'));
      onDone();
    },
  });
  return (
    <form className={styles.renameForm}
      onSubmit={(event) => { event.preventDefault(); if (!rename.isPending && label.trim()) rename.mutate(label.trim()); }}>
      <input autoFocus aria-label={t('Device name')} value={label} maxLength={60}
        disabled={rename.isPending} aria-invalid={rename.isError || undefined}
        aria-describedby={rename.isError ? 'rename-device-error' : undefined}
        onChange={(event) => setLabel(event.target.value)}
        onKeyDown={(event) => { if (event.key === 'Escape' && !rename.isPending) onDone(); }} />
      <button type="submit" disabled={!label.trim() || rename.isPending}>{t('Save')}</button>
      <button type="button" disabled={rename.isPending} onClick={onDone}>{t('Cancel')}</button>
      <span id="rename-device-error" role="alert" className={styles.renameError}>{rename.isError ? t('Could not rename this source. Try again.') : ''}</span>
    </form>
  );
}

function RemoveDialog({ device, name, counts, onCancel, onRemove, pending, error }: {
  device: Device; name: string; counts: Counts; onCancel: () => void; onRemove: () => void;
  pending: boolean; error: boolean;
}) {
  const t = useT();
  const dialogRef = useRef<HTMLDivElement>(null);
  useFocusTrap(dialogRef, { onClose: onCancel });
  return (
    <div className={styles.scrim}>
      <div ref={dialogRef} className={styles.dialog} role="alertdialog" aria-modal="true" tabIndex={-1}
        aria-labelledby="remove-device-title" aria-describedby="remove-device-text">
        <h2 id="remove-device-title">{t('Remove {name}?', { name })}</h2>
        <div id="remove-device-text">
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

/** Asks first, saying what stays and what stops, then goes back to the list, which offers Undo. */
export function RemoveDevice({ device, name }: { device: Device; name: string }) {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const [, navigate] = useLocation();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const preflight = useMutation({
    mutationFn: () => apiGet<Counts>(`/api/annotations/devices/${device.public_id}/delete-preflight`),
  });
  const remove = useMutation({
    mutationFn: () => apiDelete(`/api/annotations/devices/${device.public_id}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['annotation-devices'] });
      announce(t('{name} removed.', { name }));
      navigate('/account/devices', { state: { removedDevice: device } });
    },
  });
  const pendingRef = useRef(false);
  pendingRef.current = remove.isPending;
  const { reset } = preflight;
  const cancel = useCallback(() => { if (!pendingRef.current) reset(); }, [reset]);
  const open = !!preflight.data;
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !open) buttonRef.current?.focus();
    wasOpen.current = open;
  }, [open]);
  return (
    <div className={styles.removeDevice}>
      <button ref={buttonRef} type="button" disabled={preflight.isPending}
        onClick={() => { remove.reset(); preflight.mutate(); }}>
        {preflight.isPending ? t('Loading…') : t('Remove device')}
      </button>
      <p role="alert" className={styles.renameError}>{preflight.isError ? t('Could not load removal details. Try again.') : ''}</p>
      {preflight.data && <RemoveDialog device={device} name={name} counts={preflight.data}
        onCancel={cancel} pending={remove.isPending} error={remove.isError}
        onRemove={() => { if (!remove.isPending) remove.mutate(); }} />}
    </div>
  );
}
