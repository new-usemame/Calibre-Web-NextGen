export type ReaderArchiveFormat = 'epub' | 'kepub';

/** One wire payload for debounced saves and the teardown keepalive. */
export function readerBookmarkBody(
  bookmark: string,
  percentage: number | null | undefined,
  shareWithDevices: boolean,
  format: ReaderArchiveFormat = 'epub',
): {
  format: ReaderArchiveFormat; bookmark: string; percentage?: number; share_with_devices: boolean;
} {
  return {
    format,
    bookmark,
    ...(percentage != null ? { percentage } : {}),
    share_with_devices: shareWithDevices,
  };
}
