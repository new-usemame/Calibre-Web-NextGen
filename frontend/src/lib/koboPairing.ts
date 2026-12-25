import { SPA_ROUTES } from './routes.ts';
import { parseApiTimestamp } from './relativeTime.ts';

export interface PairingDevice {
  label: string;
  type: string;
  last_seen: string | null;
}

export interface PairingVisibility {
  showKoreader: boolean;
  showStockSetup: boolean;
  canGenerateStockToken: boolean;
  /** Where an administrator turns Kobo sync on, as an address inside the app. */
  disabledSettingsUrl: string | null;
}

/** Current pairing-surface visibility, kept explicit so every feature state is testable. */
export function pairingVisibility(koboEnabled: boolean, tokenConfigured: boolean, isAdmin = false): PairingVisibility {
  return {
    showKoreader: true,
    showStockSetup: tokenConfigured,
    canGenerateStockToken: koboEnabled && !tokenConfigured,
    disabledSettingsUrl: !koboEnabled && isAdmin ? `${SPA_ROUTES.adminServer}#config_kobo_sync` : null,
  };
}

/** Newest Kobo/KOReader check-in that can confirm the pairing reached CWNG. */
export function latestPairingDevice<T extends PairingDevice>(devices: T[]): T | null {
  const eligible = devices.flatMap((device) => {
    if (device.type !== 'kobo' && device.type !== 'koreader') return [];
    const timestamp = device.last_seen ? parseApiTimestamp(device.last_seen) : null;
    return timestamp === null ? [] : [{ device, timestamp }];
  });
  return eligible.sort((left, right) => right.timestamp - left.timestamp)[0]?.device ?? null;
}

export function koboConfigLine(syncUrl: string): string {
  return `api_endpoint=${syncUrl}`;
}
