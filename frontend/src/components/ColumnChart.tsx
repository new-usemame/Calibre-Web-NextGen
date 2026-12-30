import { useState } from 'react';
import { useT } from '../lib/i18n';
import styles from './ColumnChart.module.css';
import { formatDate } from '../lib/dateFormat';

export interface Columns {
  unit: 'day' | 'month' | 'year';
  /** `2026-12-25`, `2026-12` or `2026`, and how many. */
  points: [string, number][];
}

const language = () => document.documentElement.lang || undefined;

function dateOf(point: string, unit: Columns['unit'], short: boolean) {
  if (unit === 'year') return point;
  const day = new Date(`${unit === 'day' ? point : `${point}-01`}T12:00:00Z`);
  const how: Intl.DateTimeFormatOptions = unit === 'day'
    ? { day: 'numeric', month: 'short', ...(!short && { weekday: 'short' }) }
    : { month: short ? 'short' : 'long', ...(!short && { year: 'numeric' }) };
  return formatDate(day, { ...how, utc: true });
}

/** A round number to end the axis on, whose half is a whole number too. */
function axisEnd(highest: number) {
  const half = Math.max(1, Math.ceil(highest / 2));
  const size = 10 ** Math.floor(Math.log10(half));
  return 2 * size * [1, 2, 3, 4, 5, 6, 8, 10].find((step) => step * size >= half)!;
}

/** One number over time. The table under it holds every value for those who can't point. */
export function ColumnChart({ title, data }: { title: string; data: Columns }) {
  const t = useT();
  const [at, setAt] = useState<number>();
  const { points, unit } = data;
  const end = axisEnd(Math.max(...points.map(([, count]) => count)));
  const every = Math.ceil(points.length / (unit === 'day' ? 6 : 12));
  const look = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const place = Math.floor(((event.clientX - box.left) / box.width) * points.length);
    setAt(Math.min(points.length - 1, Math.max(0, place)));
  };
  const middle = (index: number) => ((index + 0.5) / points.length) * 100;
  return (
    <figure className={styles.chart}>
      <figcaption>{title}</figcaption>
      <div className={styles.frame} aria-hidden="true">
        <div className={styles.axis}>{[end, end / 2, 0].map((tick) => <span key={tick}>{tick.toLocaleString(language())}</span>)}</div>
        <div className={styles.plot} onPointerMove={look} onPointerDown={look} onPointerLeave={() => setAt(undefined)}>
          {points.map(([point, count], index) => (
            <div key={point} className={styles.band} data-at={index === at || undefined}>
              {count > 0 && <span style={{ height: `${(count / end) * 100}%` }} />}
            </div>
          ))}
          {at !== undefined && points[at] && (
            <p className={styles.tip} style={{ left: `${middle(at)}%`, transform: `translateX(-${middle(at)}%)` }}>
              <strong>{points[at][1].toLocaleString(language())}</strong> {dateOf(points[at][0], unit, false)}
            </p>
          )}
        </div>
        <div className={styles.dates}>
          {points.map(([point], index) => index % every === 0 && (
            <span key={point} style={{ left: `${middle(index)}%` }}>{dateOf(point, unit, true)}</span>
          ))}
        </div>
      </div>
      <details>
        <summary>{t('Show as a table')}</summary>
        <table>
          <tbody>{points.filter(([, count]) => count > 0).map(([point, count]) => (
            <tr key={point}><th scope="row">{dateOf(point, unit, false)}</th><td>{count.toLocaleString(language())}</td></tr>
          ))}</tbody>
        </table>
      </details>
    </figure>
  );
}
