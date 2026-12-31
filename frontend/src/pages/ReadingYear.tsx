import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { Download, Image as ImageIcon, Share2 } from 'lucide-react';
import { Link, useSearch } from 'wouter';
import { BookCover } from '../components/BookCover';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { Spinner } from '../components/Spinner';
import { useAnnouncer } from '../lib/a11y/announcer';
import { resourceUrl } from '../lib/api';
import { useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';
import { useMe } from '../lib/queries';
import { useReadingYear, useSetFinishedOn, type YearBook, type YearInBooks } from '../lib/readingYear';
import { SPA_ROUTES } from '../lib/routes';
import { drawYear } from '../lib/yearPicture';
import styles from './ReadingYear.module.css';
import { formatDate } from '../lib/dateFormat';

/** So many on one day were marked as read together, not finished then. */
const IN_ONE_GO = 8;

/** A calendar day, so no time zone may move it. */
const onDay = (day: string, how: Intl.DateTimeFormatOptions) =>
  formatDate(`${day}T12:00:00Z`, { ...how, utc: true });

function mostRead(books: YearBook[]) {
  const times = new Map<string, number>();
  for (const author of books.flatMap((book) => book.authors)) times.set(author, (times.get(author) ?? 0) + 1);
  const [first, second] = [...times].sort((a, b) => b[1] - a[1]);
  return first && first[1] > 1 && first[1] > (second?.[1] ?? 0) ? first : null;
}

function Figures({ data }: { data: YearInBooks }) {
  const t = useT();
  const author = mostRead(data.books);
  const hours = Math.round(data.kobo_minutes / 60);
  const crosspoint = data.crosspoint_minutes;
  return (
    <dl className={styles.figures}>
      <div><dd>{data.books.length}</dd><dt>{t('Books finished')}</dt></div>
      {data.highlights > 0 && <div><dd>{data.highlights}</dd><dt>{t('Highlights')}</dt></div>}
      {hours > 0 && <div><dd>{hours}</dd><dt>{t('Hours read on a Kobo')}</dt></div>}
      {!!crosspoint && <div><dd>{crosspoint < 60 ? crosspoint : Math.round(crosspoint / 60)}</dd>
        <dt>{crosspoint < 60 ? t('Minutes read on CrossPoint') : t('Hours read on CrossPoint')}</dt></div>}
      {author && <div><dd className={styles.author}>{author[0]}</dd><dt>{t('Most read author, {count} books', { count: author[1] })}</dt></div>}
    </dl>
  );
}

/** The covers as one picture to send around. A tap leaves a book out of it. */
function Picture({ data }: { data: YearInBooks }) {
  const t = useT();
  const announce = useAnnouncer();
  const from = useMe().data?.instance_name ?? '';
  const [left, setLeft] = useState<number[]>([]);
  const [picture, setPicture] = useState<{ url: string; file: File }>();
  const [failed, setFailed] = useState(false);
  const books = useMemo(() => data.books.filter(({ id }) => !left.includes(id)), [data.books, left]);
  const heading = t('My {year} in books', { year: data.year });
  const line = books.length === 1 ? t('{count} book', { count: 1 }) : t('{count} books', { count: books.length });

  useEffect(() => {
    if (!books.length) { setPicture(undefined); return; }
    let url = '';
    let gone = false;
    drawYear(books, heading, line, from).then((blob) => {
      if (gone) return;
      url = URL.createObjectURL(blob);
      setPicture({ url, file: new File([blob], `${data.year}.jpg`, { type: blob.type }) });
      setFailed(false);
    }).catch(() => { if (!gone) setFailed(true); });
    return () => { gone = true; if (url) URL.revokeObjectURL(url); };
  }, [books, heading, line, from, data.year]);

  const shares = !!picture && !!navigator.canShare?.({ files: [picture.file] });
  return (
    <div className={styles.picture}>
      {failed && <p role="alert">{t('The picture could not be made.')}</p>}
      {picture && <img src={picture.url} alt={`${heading}, ${line}`} width={1080} height={1350} />}
      <div className={styles.beside}>
        <div className={styles.buttons}>
          {shares && (
            <Button onClick={() => void navigator.share({ files: [picture.file] }).catch(() => {})}>
              <Share2 size={16} aria-hidden="true" /> {t('Share')}
            </Button>
          )}
          {picture && (
            <a className={styles.save} href={picture.url} download={picture.file.name}>
              <Download size={16} aria-hidden="true" /> {t('Save the picture')}
            </a>
          )}
        </div>
        <p id="leave-out" className={styles.quiet}>{t('Tap a cover to leave that book out of the picture.')}</p>
        <ul className={styles.choices} aria-labelledby="leave-out">
          {data.books.map((book) => {
            const shown = !left.includes(book.id);
            return (
              <li key={book.id}>
                <button type="button" aria-pressed={shown} aria-label={book.title} title={book.title}
                  onClick={() => {
                    setLeft(shown ? [...left, book.id] : left.filter((id) => id !== book.id));
                    announce(shown ? t('Left out of the picture.') : t('Back in the picture.'));
                  }}>
                  {book.cover_url ? <img src={resourceUrl(book.cover_url)} alt="" loading="lazy" /> : <span>{book.title}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

function WhenFinished({ book, onDone }: { book: YearBook; onDone: () => void }) {
  const t = useT();
  const announce = useAnnouncer();
  const save = useSetFinishedOn();
  const [day, setDay] = useState(book.finished_on);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => field.current?.focus(), []);
  const send = (date: string | null) => save.mutate({ ids: [book.id], date }, {
    onSuccess: () => { announce(t('Saved.')); onDone(); },
  });
  return (
    <form className={styles.when} onSubmit={(event: FormEvent) => { event.preventDefault(); if (day) send(day); }}>
      <label htmlFor="finished-on">{t('When did you finish {title}?', { title: book.title })}</label>
      <div>
        <input id="finished-on" ref={field} type="date" required value={day} max={new Date().toLocaleDateString('en-CA')}
          onChange={(event) => setDay(event.target.value)} />
        <Button type="submit" disabled={save.isPending}>{t('Save')}</Button>
        <Button variant="ghost" disabled={save.isPending} onClick={() => send(null)}>{t("I don't know when")}</Button>
        <Button variant="ghost" onClick={onDone}>{t('Cancel')}</Button>
      </div>
      {save.isError && <p role="alert">{t('Could not complete the action.')}</p>}
    </form>
  );
}

interface Heap { day: string; ids: number[] }

function heapsIn(books: YearBook[]): Heap[] {
  const days = new Map<string, number[]>();
  for (const { finished_on: day, id } of books) days.set(day, [...(days.get(day) ?? []), id]);
  return [...days].filter(([, ids]) => ids.length >= IN_ONE_GO).map(([day, ids]) => ({ day, ids }));
}

/** What someone read in one year, and when. Only they can see it. */
export function ReadingYear() {
  const t = useT();
  const asked = Number(new URLSearchParams(useSearch()).get('year'));
  const year = Number.isInteger(asked) && asked > 1900 && asked < 9999 ? asked : new Date().getFullYear();
  const { data, isLoading, isError, refetch } = useReadingYear(year);
  const [drawing, setDrawing] = useState(false);
  const [changing, setChanging] = useState<number>();
  const [leftOut, setLeftOut] = useState<Heap>();
  const setDate = useSetFinishedOn();
  const announce = useAnnouncer();
  const undo = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (leftOut) undo.current?.focus(); }, [leftOut]);
  const months = useMemo(() => {
    const all = new Map<string, YearBook[]>();
    for (const book of data?.books ?? []) {
      const month = book.finished_on.slice(0, 7);
      all.set(month, [...(all.get(month) ?? []), book]);
    }
    return [...all];
  }, [data]);

  return (
    <PageLayout width="wide" title={t('Your {year} in books', { year })} icon={PAGE_ICONS.readingYear}
      hint={t('Only you can see this page.')}>
      {isLoading && <Spinner />}
      {data && data.years.length > 1 && (
        <nav className={styles.years} aria-label={t('Year')}>
          {data.years.map((other) => (
            <Link key={other} href={`${SPA_ROUTES.readingYear}?year=${other}`} aria-current={other === year ? 'page' : undefined}
              onClick={() => { setDrawing(false); setChanging(undefined); setLeftOut(undefined); }}>{other}</Link>
          ))}
        </nav>
      )}
      {leftOut && (
        <p className={styles.heap}>{t('{count} books no longer count for {year}.', { count: leftOut.ids.length, year })}{' '}
          <button ref={undo} type="button" disabled={setDate.isPending} onClick={() => setDate.mutate({ ids: leftOut.ids, date: leftOut.day }, {
            onSuccess: () => { setLeftOut(undefined); document.getElementById('main')?.focus(); },
          })}>{t('Undo')}</button></p>
      )}
      {setDate.isError && <p role="alert" className={styles.heap}>{t('Could not complete the action.')}</p>}
      {isError ? <SectionError message={t('Your year could not be loaded.')} onRetry={() => void refetch()} />
        : data && !data.books.length ? (<>
          {!!data.crosspoint_minutes && <Figures data={data} />}
          <EmptyState message={t('No books finished in {year}. A book counts once you finish it on a connected e-reader or mark it as read.', { year })} />
        </>) : data && (<>
          <Figures data={data} />
          <Button variant="ghost" aria-expanded={drawing} onClick={() => setDrawing(!drawing)}>
            <ImageIcon size={16} aria-hidden="true" /> {t('Make a picture to share')}
          </Button>
          {drawing && <Picture key={data.year} data={data} />}
          <div className={styles.months}>{months.map(([month, books]) => {
            const open = books.find(({ id }) => id === changing);
            return (
              <section key={month} className={styles.month} aria-labelledby={`month-${month}`}>
                <h2 id={`month-${month}`}>{onDay(`${month}-01`, { month: 'long' })} <span>{books.length}</span></h2>
                {open && <WhenFinished key={open.id} book={open} onDone={() => {
                  setChanging(undefined);
                  requestAnimationFrame(() => (document.getElementById(`day-${open.id}`) ?? document.getElementById('main'))?.focus());
                }} />}
                {heapsIn(books).map((heap) => (
                  <p key={heap.day} className={styles.heap}>
                    {t('{count} books have the date {date}. Did you mark them as read in one go?', {
                      count: heap.ids.length, date: onDay(heap.day, { dateStyle: 'long' }) })}{' '}
                    <button type="button" disabled={setDate.isPending} onClick={() => setDate.mutate({ ids: heap.ids, date: null }, {
                      onSuccess: () => { setLeftOut(heap); announce(t('{count} books no longer count for {year}.', { count: heap.ids.length, year })); },
                    })}>{t('Leave them out')}</button>
                  </p>
                ))}
                <ul className={styles.books}>
                  {books.map((book) => (
                    <li key={book.id}>
                      <Link href={`/book/${book.id}`}><BookCover coverUrl={book.cover_url} title={book.title} authors={book.authors} /></Link>
                      <button type="button" id={`day-${book.id}`} className={styles.day}
                        aria-label={t('{title}, finished {date}. Change the date', { title: book.title, date: onDay(book.finished_on, { dateStyle: 'long' }) })}
                        onClick={() => setChanging(book.id)}>{onDay(book.finished_on, { day: 'numeric', month: 'short' })}</button>
                    </li>
                  ))}
                </ul>
              </section>
            );
          })}</div>
          <p className={styles.quiet}>{t('Is a date wrong? Tap it to change it.')}</p>
        </>)}
    </PageLayout>
  );
}
