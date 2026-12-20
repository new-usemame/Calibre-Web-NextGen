import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { buildGridRowOffsets, calculateGridWindow } from '../lib/gridWindow';

interface VirtualizedGridRowsProps<T> {
  items: T[];
  columnCount: number;
  gridNode: HTMLElement | null;
  gridTop: number;
  itemKey: (item: T) => string | number;
  renderItem: (item: T, index: number) => ReactNode;
  rowClassName: string;
  spacerClassName: string;
  /** Changes whenever card height rules change without the item set changing. */
  layoutKey: string;
  estimatedRowHeight?: number;
  overscanViewports?: number;
  /** Full-width content that closes one row and is measured with it. That row
   *  stays mounted off screen, so the content keeps its own state. */
  insert?: { row: number; node: ReactNode };
}

/** Window complete rows in a document-scrolling CSS grid.
 *
 * The parent owns the real grid track count. Each mounted row spans the parent
 * and recreates that many equal tracks with the shared gap, while spacers
 * preserve the height of unmounted rows. Keeping full rows mounted is
 * load-bearing: slicing arbitrary cards would change CSS auto-placement and no
 * longer match the measured column count.
 *
 * Catalog is the first integration because it already has a reliable measured
 * column count. TODO(#1813): Shelf, AdvancedSearch, and MagicShelfView can adopt
 * this shared primitive once they expose the same measurement rather than
 * duplicating density/breakpoint guesses here.
 */
export function VirtualizedGridRows<T>({
  items,
  columnCount,
  gridNode,
  gridTop,
  itemKey,
  renderItem,
  rowClassName,
  spacerClassName,
  layoutKey,
  estimatedRowHeight = 360,
  overscanViewports = 2,
  insert,
}: VirtualizedGridRowsProps<T>) {
  const safeColumnCount = Math.max(1, columnCount);
  const rowCount = Math.ceil(items.length / safeColumnCount);
  const measuredHeights = useRef(new Map<number, number>());
  const [measurementVersion, setMeasurementVersion] = useState(0);
  const [viewport, setViewport] = useState(() => ({
    scrollY: typeof window === 'undefined' ? 0 : window.scrollY,
    height: typeof window === 'undefined' ? 800 : window.innerHeight,
  }));

  useEffect(() => {
    measuredHeights.current.clear();
    setMeasurementVersion((version) => version + 1);
  }, [safeColumnCount, layoutKey]);

  useEffect(() => {
    let frame = 0;
    const sample = () => {
      frame = 0;
      setViewport((current) => {
        const next = { scrollY: window.scrollY, height: window.innerHeight };
        return current.scrollY === next.scrollY && current.height === next.height ? current : next;
      });
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(sample);
    };
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    schedule();
    return () => {
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      cancelAnimationFrame(frame);
    };
  }, []);

  const insertRow = insert && rowCount > 0 ? Math.min(insert.row, rowCount - 1) : -1;
  const averageMeasuredHeight = useMemo(() => {
    // The row with the insert is no guide to the height of the others.
    const heights = [...measuredHeights.current].filter(([row]) => row !== insertRow).map(([, height]) => height);
    if (heights.length === 0) return estimatedRowHeight;
    return heights.reduce((sum, height) => sum + height, 0) / heights.length;
  }, [estimatedRowHeight, measurementVersion, insertRow]);

  const offsets = useMemo(
    () => buildGridRowOffsets(rowCount, measuredHeights.current, averageMeasuredHeight),
    [rowCount, averageMeasuredHeight, measurementVersion],
  );
  const viewportTop = Math.max(0, viewport.scrollY - gridTop);
  const virtualizationAvailable = typeof ResizeObserver !== 'undefined';
  const gridWindow = virtualizationAvailable
    ? calculateGridWindow(offsets, viewportTop, viewport.height, overscanViewports)
    : {
        startRow: 0,
        endRow: rowCount,
        topSpacer: 0,
        bottomSpacer: 0,
        totalHeight: offsets[rowCount] ?? 0,
      };

  useEffect(() => {
    if (!gridNode || typeof ResizeObserver === 'undefined') return;
    const rows = gridNode.querySelectorAll<HTMLElement>('[data-virtual-grid-row]');
    if (rows.length === 0) return;

    const observer = new ResizeObserver((entries) => {
      let changed = false;
      for (const entry of entries) {
        const row = Number((entry.target as HTMLElement).dataset.virtualGridRow);
        if (!Number.isInteger(row)) continue;
        // This read is inside ResizeObserver's post-layout delivery. It includes
        // the row's bottom padding, which represents the original grid row gap.
        const height = entry.target.getBoundingClientRect().height;
        if (height <= 0 || Math.abs((measuredHeights.current.get(row) ?? 0) - height) < 0.5) continue;
        measuredHeights.current.set(row, height);
        changed = true;
      }
      if (changed) setMeasurementVersion((version) => version + 1);
    });
    rows.forEach((row) => observer.observe(row));
    return () => observer.disconnect();
  }, [gridNode, gridWindow.startRow, gridWindow.endRow, safeColumnCount, layoutKey]);

  const renderRow = (row: number) => {
    const first = row * safeColumnCount;
    const last = Math.min(items.length, first + safeColumnCount);
    return (
      <div
        key={`row-${row}`}
        className={rowClassName}
        data-virtual-grid-row={row}
        // Do not replace this with subgrid: WebKit can resolve the parent's
        // auto-fill tracks while exposing only one internal track to this row.
        style={{ gridTemplateColumns: `repeat(${safeColumnCount}, minmax(0, 1fr))` }}
      >
        {items.slice(first, last).map((item, offset) => (
          <Fragment key={itemKey(item)}>{renderItem(item, first + offset)}</Fragment>
        ))}
        {insert && row === insertRow && (
          <div key="insert" style={{ gridColumn: '1 / -1' }}>{insert.node}</div>
        )}
      </div>
    );
  };
  const spacer = (key: string, height: number) => (
    <div key={key} className={spacerClassName} aria-hidden="true" style={{ height: `${height}px` }} />
  );

  // One keyed list, so the insert's row is the same element in and out of the window.
  const { startRow, endRow } = gridWindow;
  const rows: ReactNode[] = [];
  for (let row = startRow; row < endRow; row += 1) rows.push(renderRow(row));
  let { topSpacer, bottomSpacer } = gridWindow;
  if (insertRow >= 0 && insertRow < startRow) {
    rows.unshift(renderRow(insertRow), spacer('after-insert', topSpacer - offsets[insertRow + 1]));
    topSpacer = offsets[insertRow];
  } else if (insertRow >= endRow) {
    rows.push(spacer('before-insert', offsets[insertRow] - offsets[endRow]), renderRow(insertRow));
    bottomSpacer = (offsets[rowCount] ?? 0) - offsets[insertRow + 1];
  }

  return (
    <>
      <div
        className={spacerClassName}
        data-testid="catalog-grid-spacer-before"
        aria-hidden="true"
        style={{ height: `${topSpacer}px` }}
      />
      {rows}
      <div
        className={spacerClassName}
        data-testid="catalog-grid-spacer-after"
        aria-hidden="true"
        style={{ height: `${bottomSpacer}px` }}
      />
    </>
  );
}
