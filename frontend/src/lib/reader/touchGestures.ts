export const TAP_SLOP_PX = 10;
const SWIPE_MIN_PX = 40;
const TAP_MAX_MS = 300;

export type PageSide = 'left' | 'right';
export type TapZone = PageSide | 'middle';

export function classifyGesture(
  dx: number, dy: number, elapsedMs: number, stayedWithinTapSlop = true,
): 'tap' | PageSide | 'none' {
  const horizontal = Math.abs(dx);
  const vertical = Math.abs(dy);
  if (horizontal > SWIPE_MIN_PX && horizontal > vertical) return dx > 0 ? 'left' : 'right';
  if (stayedWithinTapSlop && horizontal <= TAP_SLOP_PX && vertical <= TAP_SLOP_PX && elapsedMs <= TAP_MAX_MS) {
    return 'tap';
  }
  return 'none';
}

export function tapZone(x: number, width: number): TapZone {
  if (x < width * 0.4) return 'left';
  if (x > width * 0.6) return 'right';
  return 'middle';
}
