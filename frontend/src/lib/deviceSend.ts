import type { DeliveryDevice } from './api';
import type { BulkFailureDetail } from './bulkResults';
import type { TFunction } from './i18n';

const LAST_DEVICE = 'cwng-last-send-device';

/** Readers in the order to offer them: the one used last comes first. */
export function devicesByLastUse(devices: DeliveryDevice[]): DeliveryDevice[] {
  let last: string | null = null;
  try { last = localStorage.getItem(LAST_DEVICE); } catch { /* storage is blocked */ }
  return [...devices].sort((a, b) =>
    Number(b.public_id === last) - Number(a.public_id === last));
}

export function rememberDevice(publicId: string): void {
  try { localStorage.setItem(LAST_DEVICE, publicId); } catch { /* storage is blocked */ }
}

export function sendFailureReason(failure: BulkFailureDetail, t: TFunction): string {
  switch (failure.code) {
    case 'insufficient_storage':
      return t('There is not enough free space on the device.');
    case 'no_readable_format':
      return t('It has no format the device can open.');
    case 'device_not_found':
      return t('This device is no longer connected to your account.');
    default:
      return failure.message;
  }
}

/** What happened to a send, in one or two sentences. */
export function sendSummary(
  result: { succeededIds: number[]; failedIds: number[]; alreadyThere: number },
  device: string,
  t: TFunction,
): string {
  const queued = result.succeededIds.length - result.alreadyThere;
  const parts: string[] = [];
  if (queued) {
    parts.push(t('{n} book(s) will download to {device} at its next sync.', { n: queued, device }));
  }
  if (result.alreadyThere) {
    parts.push(t('{n} already there.', { n: result.alreadyThere }));
  }
  if (result.failedIds.length) {
    parts.push(t('{n} could not be sent.', { n: result.failedIds.length }));
  }
  return parts.join(' ');
}
