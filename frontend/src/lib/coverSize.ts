import { useCallback, useState, type SyntheticEvent } from 'react';

export interface CoverSize { width: number; height: number }

/** Same limits as the classic picker (cps/static/js/cover_picker.js renderCard). */
const LOW_RES_WIDTH = 600;
const LOW_RES_HEIGHT = 800;

export function isLowRes(size: CoverSize | null): boolean {
  return !!size && (size.width < LOW_RES_WIDTH || size.height < LOW_RES_HEIGHT);
}

export function coverSizeLabel(size: CoverSize | null): string {
  return size ? `${size.width}×${size.height}` : '';
}

/**
 * The pixel size of the picture at `url`, read from the picture itself.
 *
 * Most sources don't say how big their covers are, but the browser knows once
 * it has loaded one. Put `onLoad` on the <img> that shows `url`. A size the
 * source did send is used until then. The size is kept with its address, so a
 * reused component never shows the size of an earlier picture.
 */
export function useCoverSize(url: string | null | undefined, sent?: CoverSize | null) {
  const [loaded, setLoaded] = useState<(CoverSize & { url: string }) | null>(null);
  const onLoad = useCallback((event: SyntheticEvent<HTMLImageElement>) => {
    const { naturalWidth: width, naturalHeight: height } = event.currentTarget;
    if (url && width && height) setLoaded({ url, width, height });
  }, [url]);
  const size = loaded && loaded.url === url ? loaded : sent ?? null;
  return { size, onLoad };
}
