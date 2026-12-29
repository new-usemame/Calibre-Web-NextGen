import { useEffect, useRef, useState } from 'react';
import { GripVertical } from 'lucide-react';
import { useAnnouncer } from '../lib/a11y/announcer';
import { arrayMove, shiftMap, slotForCenter } from '../lib/dragSort';
import { useT } from '../lib/i18n';
import styles from './RankingList.module.css';

/** An entry and whether it is on. */
export type Ranked = [string, boolean];

interface Props {
  names: Map<string, string>;
  value: Ranked[];
  onChange: (value: Ranked[]) => void;
  /** Entries can be turned off and keep their place. */
  switchable?: boolean;
  disabled?: boolean;
  /** What stands before an entry instead of its position. */
  place?: (place: number) => string;
}

interface Drag { from: number; startY: number; y: number; centers: number[]; pitch: number }

/** Entries in order of preference, moved by their handle: drag it, or use the arrow keys. */
export function RankingList({ names, value, onChange, switchable, disabled, place: label }: Props) {
  const t = useT();
  const announce = useAnnouncer();
  const list = useRef<HTMLOListElement>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const focusNext = useRef<string | null>(null);

  // A moved handle is a moved element: give it back the focus it had.
  useEffect(() => {
    if (!focusNext.current) return;
    list.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(focusNext.current)}"] button`)?.focus();
    focusNext.current = null;
  }, [value]);

  const move = (from: number, to: number) => {
    if (to < 0 || to >= value.length || to === from) return;
    const id = value[from][0];
    focusNext.current = id;
    onChange(arrayMove(value, from, to));
    announce(t('{label} moved to position {pos} of {total}', {
      label: names.get(id) ?? id, pos: to + 1, total: value.length,
    }));
  };

  // Inside a box that scrolls, everything is measured in the box, and its edges scroll it.
  const scroller = () => list.current?.closest<HTMLElement>('[data-drag-scroll]') ?? null;
  const pointer = useRef(0);
  const dragging = drag !== null;
  useEffect(() => {
    const box = dragging ? list.current?.closest<HTMLElement>('[data-drag-scroll]') : null;
    if (!box) return;
    const timer = setInterval(() => {
      const { top, bottom } = box.getBoundingClientRect();
      const by = pointer.current < top + 48 ? -6 : pointer.current > bottom - 72 ? 6 : 0;
      if (!by) return;
      box.scrollTop += by;
      setDrag((now) => now && { ...now, y: pointer.current + box.scrollTop });
    }, 16);
    return () => clearInterval(timer);
  }, [dragging]);

  const start = (event: React.PointerEvent<HTMLButtonElement>, from: number) => {
    if (event.button !== 0 || !list.current) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    const rows = [...list.current.children].map((row) => row.getBoundingClientRect());
    const scrolled = scroller()?.scrollTop ?? 0;
    pointer.current = event.clientY;
    setDrag({
      from, startY: event.clientY + scrolled, y: event.clientY + scrolled,
      centers: rows.map((row) => row.top + scrolled + row.height / 2),
      pitch: rows.length > 1 ? rows[1].top - rows[0].top : 0,
    });
  };
  // While a row is dragged the others only make room; the order changes on release.
  const target = drag ? slotForCenter(drag.centers, drag.centers[drag.from] + drag.y - drag.startY) : 0;
  const shifts = drag ? shiftMap(drag.from, target) : null;
  const offset = (place: number) => {
    if (!drag) return undefined;
    const { centers, from } = drag;
    const by = place === from
      ? Math.max(centers[0] - centers[from], Math.min(centers[centers.length - 1] - centers[from], drag.y - drag.startY))
      : (shifts?.get(place) ?? 0) * drag.pitch;
    return by ? { transform: `translateY(${by}px)` } : undefined;
  };

  return <ol ref={list} className={`${styles.list} ${drag ? styles.moving : ''}`}>
    {value.map(([id, on], place) => {
      const name = names.get(id) ?? id;
      return <li key={id} data-id={id} style={offset(place)}
        className={`${styles.row} ${drag?.from === place ? styles.dragged : ''} ${on ? '' : styles.off}`}>
        <button type="button" className={styles.handle} disabled={disabled}
          aria-label={t('Reorder {label} (position {pos} of {total}). Use arrow keys to move.', { label: name, pos: place + 1, total: value.length })}
          onKeyDown={(event) => {
            if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
            event.preventDefault();
            move(place, event.key === 'ArrowUp' ? place - 1 : place + 1);
          }}
          onPointerDown={(event) => start(event, place)}
          onPointerMove={(event) => { pointer.current = event.clientY; const y = event.clientY + (scroller()?.scrollTop ?? 0); setDrag((now) => now && { ...now, y }); }}
          onPointerUp={() => { if (drag) move(drag.from, target); setDrag(null); }}
          onPointerCancel={() => setDrag(null)}>
          <GripVertical size={16} aria-hidden="true" focusable={false} />
        </button>
        <span className={styles.place} aria-hidden="true">{label ? label(place) : place + 1}</span>
        {switchable ? <label className={styles.name}>
          <input type="checkbox" checked={on} disabled={disabled}
            onChange={(event) => onChange(value.map((entry) => (entry[0] === id ? [id, event.target.checked] : entry)))} />
          <span>{name}</span>
        </label> : <span className={styles.name}>{name}</span>}
      </li>;
    })}
  </ol>;
}
