import { useEffect, useState } from 'react';
import { apiGet } from '../lib/api';
import { useT } from '../lib/i18n';
import { RankingList } from './RankingList';
import styles from './SeriesNumbering.module.css';

export interface NumberedBook { id: number; title: string; series?: string | null; series_index?: number | string | null }

const MOST = 200;
const parse = (text: string) => {
  const value = Number(text.trim().replace(',', '.'));
  return text.trim() && Number.isFinite(value) ? value : null;
};
const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

/** Number the selected books in their series: put them in order, say where to start and how far
 *  apart they are (#3443). Reports the number of each book, or null while there is none to save. */
export function SeriesNumbering({ ids, books, series, onChange, disabled }: {
  ids: number[]; books: readonly NumberedBook[]; series: string; disabled?: boolean;
  onChange: (numbers: Map<number, number> | null) => void;
}) {
  const t = useT();
  const [on, setOn] = useState(false);
  const [order, setOrder] = useState<number[]>([]);
  const [start, setStart] = useState('1');
  const [step, setStep] = useState('1');
  const byId = new Map(books.map((book) => [book.id, book]));
  const chosen = ids.map((id) => byId.get(id)).filter((book): book is NumberedBook => !!book);
  const own = chosen[0]?.series ?? '';
  const together = !!own && chosen.every((book) => same(book.series ?? '', own));
  const name = series.trim() || (together ? own : '');
  const known = chosen.length === ids.length && ids.length <= MOST;
  const selection = ids.join();

  const members = (of: string) => (of ? chosen.filter((book) => same(book.series ?? '', of)) : []);
  const place = (book: NumberedBook) => Number(book.series_index ?? 0);

  // Books already in the series come first, as numbered there; the others in the order they were chosen.
  useEffect(() => {
    if (!on) return;
    const inside = members(name).sort((a, b) => place(a) - place(b));
    setOrder([...inside, ...chosen.filter((book) => !inside.includes(book))].map((book) => book.id));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on, selection]);

  // Books that join a series follow its last number; with one already in it, they begin where that one is.
  useEffect(() => {
    if (!on || !name) return;
    const inside = members(name);
    if (inside.length) { setStart(String(Math.min(...inside.map(place)))); return; }
    let current = true;
    const timer = setTimeout(() => {
      apiGet<{ next: number | null }>(`/api/v1/metadata/next-series-index?${new URLSearchParams({ series: name })}`)
        .then(({ next }) => { if (current) setStart(String(next ?? 1)); })
        .catch(() => { /* the field keeps its number */ });
    }, 350);
    return () => { current = false; clearTimeout(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [on, name, selection]);

  const from = parse(start);
  const by = parse(step);
  const valid = on && known && !!name && from !== null && from >= 0 && by !== null && by > 0;
  const number = (place: number) => Math.round((from! + place * by!) * 100) / 100;
  const report = valid ? order.map((id, place) => `${id}:${number(place)}`).join() : '';
  useEffect(() => {
    onChange(report ? new Map(report.split(',').map((pair) => pair.split(':').map(Number) as [number, number])) : null);
  }, [report, onChange]);

  return (
    <div className={styles.numbering}>
      <label className={styles.toggle}>
        <input type="checkbox" checked={on} disabled={disabled} onChange={(event) => setOn(event.target.checked)} />
        <span>{t('Number these books in the series')}</span>
      </label>
      {on && (!known
        ? <p className={styles.hint}>{ids.length > MOST
          ? t('Choose at most {n} books to number them.', { n: MOST })
          : t('Some of the chosen books aren’t loaded yet. Scroll down to load them, or choose fewer.')}</p>
        : !name
          ? <p className={styles.hint}>{t('Fill in the series above first.')}</p>
          : <>
            <div className={styles.fields}>
              <label>{t('Start at')}<input inputMode="decimal" value={start} disabled={disabled}
                aria-invalid={from === null || from < 0} onChange={(event) => setStart(event.target.value)} /></label>
              <label>{t('Step')}<input inputMode="decimal" value={step} disabled={disabled}
                aria-invalid={by === null || by <= 0} onChange={(event) => setStep(event.target.value)} /></label>
            </div>
            <div className={styles.books} data-numbering>
              <RankingList names={new Map(chosen.map((book) => [String(book.id), book.title]))} disabled={disabled}
                value={order.map((id) => [String(id), true])}
                onChange={(value) => setOrder(value.map(([id]) => Number(id)))}
                place={(place) => (valid ? String(number(place)) : '–')} />
            </div>
          </>)}
    </div>
  );
}
