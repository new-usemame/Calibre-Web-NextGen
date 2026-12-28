import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Link } from 'wouter';
import { apiPatch } from '../lib/api';
import { useT } from '../lib/i18n';
import type { Device } from './DeviceInventory';
import { DeviceBookScope } from './DeviceBookScope';
import styles from '../pages/Devices.module.css';

type DeviceFlag = 'share_place' | 'share_highlights' | 'align_percent';
type Devices = { devices: Device[] };

/** Whether there is anything to choose for this device. */
export function hasSettings(device: Device, sharePlaceGates: boolean): boolean {
  return !!((sharePlaceGates && device.place_control) || device.can_share_highlights
    || device.kind === 'kobo' || device.book_scope);
}

/** What a device shares and which books it keeps. */
export function DeviceSettings({ device, sharePlaceGates }: { device: Device; sharePlaceGates: boolean }) {
  const t = useT();
  const queryClient = useQueryClient();
  const [pending, setPending] = useState<ReadonlySet<DeviceFlag>>(() => new Set());
  const [failed, setFailed] = useState<DeviceFlag | null>(null);
  const id = device.public_id;

  // A box flips at once; a failed save puts it back and says so. One request per box at a time.
  const setCached = (flag: DeviceFlag, value: boolean) => {
    queryClient.setQueriesData<Devices>({ queryKey: ['annotation-devices'] }, old => old && {
      ...old, devices: old.devices.map(item => (item.public_id === id ? { ...item, [flag]: value } : item)),
    });
  };
  const toggle = async (flag: DeviceFlag, next: boolean) => {
    if (pending.has(flag)) return;
    setFailed(null);
    setPending(before => new Set(before).add(flag));
    await queryClient.cancelQueries({ queryKey: ['annotation-devices'] });
    setCached(flag, next);
    try {
      const saved = (await apiPatch<Partial<Device>>(`/api/annotations/devices/${id}`, { [flag]: next }))?.[flag];
      setCached(flag, typeof saved === 'boolean' ? saved : next);
    } catch {
      setCached(flag, !next);
      setFailed(flag);
    } finally {
      setPending((before) => { const rest = new Set(before); rest.delete(flag); return rest; });
    }
  };
  const box = (flag: DeviceFlag, label: string, help: string, problem: string) => (
    <div className={styles.setting}>
      <label className={styles.sharePlaceLabel}>
        <input type="checkbox" checked={device[flag] === true} disabled={pending.has(flag)}
          aria-describedby={failed === flag ? `${flag}-error ${flag}-help` : `${flag}-help`}
          onChange={event => void toggle(flag, event.currentTarget.checked)} />
        <span>{label}</span>
      </label>
      <p id={`${flag}-error`} role="alert" className={styles.sharePlaceError}>{failed === flag ? problem : ''}</p>
      <p id={`${flag}-help`} className={styles.settingHelp}>{help}</p>
    </div>
  );

  return (
    <div className={styles.settings}>
      {sharePlaceGates && device.place_control === 'per_device' && box('share_place', t('Share my place'),
        t('Devices with this on open each book where you last stopped on any of them. Turn it off for a device someone else reads on.'),
        t('Could not save Share my place. Try again.'))}
      {sharePlaceGates && device.place_control === 'always_shared' && (
        <p className={styles.settingHelp}>{t('Always shares its place. Install or update the NextGen Sync plugin on this device to choose.')}</p>
      )}
      {device.can_share_highlights && box('share_highlights', t('Share my highlights'),
        [t('Devices sharing highlights show the ones made on each other. Changing or deleting one changes it on all of them. The web reader always shows every highlight; its box shares the ones you make there.'),
          device.kind === 'kobo' && t('A Kobo shows them when you open a book or sync, once you have made a highlight on that Kobo. If a book stays without them, remove its download on the Kobo and download it again.')]
          .filter(Boolean).join(' '),
        t('Could not save Share my highlights. Try again.'))}
      {device.kind === 'kobo' && box('align_percent', t("Align this Kobo's percentage with CrossPoint"),
        t("Off by default. When on, and this Kobo holds the current KEPUB, its place is shared as the percentage CrossPoint shows there, not the whole number the Kobo reports. KOReader, CrossPoint, Hardcover and the book page get that percentage, so the page Hardcover shows changes. The Kobo keeps its own value."),
        t('Could not save the percentage setting. Try again.'))}
      {(device.kind === 'koreader' || device.kind === 'kobo') && device.book_scope && (
        <DeviceBookScope key={JSON.stringify(device.book_scope)} id={id} scope={device.book_scope}
          onSaved={() => { void queryClient.invalidateQueries({ queryKey: ['annotation-devices'] }); }} />
      )}
      {device.kind === 'kobo' && (
        <p className={styles.settingHelp}><Link href="/account/devices#kobo-pairing">{t('Sync address and full sync')}</Link></p>
      )}
    </div>
  );
}
