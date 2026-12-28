export interface DeviceAttribution {
  annotation_id: string;
  origin_device_id: string | null;
  assigned_device_id: string | null;
}

export function assignmentOverride(row: DeviceAttribution, overrides: Record<string, string | null>) {
  return Object.prototype.hasOwnProperty.call(overrides, row.annotation_id) ? overrides[row.annotation_id] : row.assigned_device_id;
}

export function effectiveDevice(row: DeviceAttribution, override = row.assigned_device_id) {
  return override ?? row.origin_device_id;
}

export function annotationDeviceLabel(
  id: string | null, devices: Record<string, { label: string; type?: string }>,
  unknown: string, deleted: string, browser = 'Browser',
) {
  if (!id) return unknown;
  const device = devices[id];
  return device?.type === 'webreader' && device.label === 'Browser'
    ? browser : device?.label ?? deleted;
}

/** The web reader, opened at a highlight. */
export const highlightHref = (bookId: number | string, annotationId: string) =>
  `/read/${bookId}?highlight=${encodeURIComponent(annotationId)}`;

/** False for a note about the whole book, and for PDF and comic pages, which open in other readers. */
export const isInBook = (positionType?: string | null) =>
  !['unanchored', 'pdf_quad', 'comic_page'].includes(positionType ?? '');

/** What made a highlight when its device isn't known. */
export function annotationSourceLabel(source: string | null, t: (text: string) => string): string {
  switch (source) {
    case 'kobo': return t('Kobo');
    case 'koreader': return t('KOReader');
    case 'webreader': return t('Web reader');
    case 'textquote': return t('Reading app');
    case 'crosspoint': return t('CrossPoint');
    case 'calibre': return t('Calibre');
    case 'clippings': return t('Kindle file');
    default: return t('Unknown source');
  }
}

export interface AssignmentToast {
  text: string; failed?: number; undo?: Record<string, string | null>; target?: string | null;
}
export type ToastAction = { type: 'show'; toast: AssignmentToast } | { type: 'dismiss' };

export function assignmentToastReducer(_state: AssignmentToast | null, action: ToastAction): AssignmentToast | null {
  return action.type === 'show' ? action.toast : null;
}
