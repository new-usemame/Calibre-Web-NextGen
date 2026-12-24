import { useState, useEffect, useCallback, useLayoutEffect, useRef } from 'react';
import { Link, useSearch } from 'wouter';
import { X, ChevronLeft, ChevronRight } from 'lucide-react';
import { apiGet, apiUrl } from '../lib/api';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { VisuallyHidden } from '../components/VisuallyHidden';
import { useT } from '../lib/i18n';
import { useBook } from '../lib/queries';
import { useNativePlace, type NativePlace } from '../lib/useNativePlace';
import styles from './NativeReader.module.css';
import { withLookupMode, withViewerHash } from '../lib/readerTarget';

const AUDIO = new Set(['mp3', 'mp4', 'm4a', 'm4b', 'flac', 'ogg', 'opus', 'wav', 'aac']);
const COMIC = new Set(['cbz', 'cbr', 'cbt']);
const EBOOK = new Set(['epub', 'kepub', 'azw3', 'mobi', 'pdf', 'txt']);
const AUDIO_SAVE_EVERY = 10; // seconds of listening

/** Native in-browser reader for non-EPUB formats. PDF renders through the
 *  bundled pdf.js viewer (iframe), audiobooks in an <audio> player, plain text
 *  inline — all dependency-free. EPUB/KEPUB use the dedicated epub.js reader;
 *  comics and DjVu fall back to the server reader (image extraction needs
 *  server help). */
export function NativeReader({ id, format }: { id: string; format: string }) {
  const t = useT();
  const lookupMode = new URLSearchParams(useSearch()).get('lookup') === '1';
  const fmt = format.toLowerCase();
  const src = apiUrl(`/show/${id}/${fmt}`);
  // #1584 — never hand a PDF to the browser's native viewer. WebKit, which is
  // every browser on iOS and iPadOS, renders only the first page of a PDF
  // embedded in a subframe, so pointing this iframe at the raw file showed page
  // one and nothing else on iPad. The bundled pdf.js viewer (what the classic
  // reader has always used) paints to <canvas> and behaves the same on every
  // engine. url_for inside that template keeps it correct behind a subpath.
  // #2537 — the page's own #page=…/#zoom=… belongs to pdf.js, which reads it
  // from the iframe's hash. Follow later edits too: a fragment-only change of
  // the iframe src is a same-document navigation pdf.js answers on hashchange.
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const onHashChange = () => setHash(window.location.hash);
    window.addEventListener('hashchange', onHashChange);
    return () => window.removeEventListener('hashchange', onHashChange);
  }, []);
  const pdfSrc = apiUrl(withViewerHash(withLookupMode(`/read/${id}/pdf`, lookupMode), hash));
  const formats = useBook(id).data?.formats;
  // The viewer page behind the PDF iframe keeps the place itself (pdf-progress.js).
  const { saved, save } = useNativePlace(id, fmt, {
    active: !lookupMode && (COMIC.has(fmt) || AUDIO.has(fmt) || fmt === 'txt'),
    // How far a recording has played isn't a place in the e-book beside it.
    share: !(AUDIO.has(fmt) && formats?.some((other) => EBOOK.has(other.format.toLowerCase()))),
  });
  const [text, setText] = useState<string | null>(null);
  const [textErr, setTextErr] = useState(false);

  useEffect(() => {
    if (fmt !== 'txt') return;
    let alive = true;
    fetch(src, { credentials: 'include' })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))
      .then((tx) => { if (alive) setText(tx); })
      .catch(() => { if (alive) setTextErr(true); });
    return () => { alive = false; };
  }, [src, fmt]);

  return (
    <div className={styles.shell}>
      <VisuallyHidden as="h1">{t('{format} reader', { format: fmt.toUpperCase() })}</VisuallyHidden>
      <div className={styles.bar}>
        <Link href={`/book/${id}`} className={styles.close} title={t('Close reader')} aria-label={t('Close reader')}>
          <X size={18} aria-hidden="true" focusable={false} /> {t('Close')}
        </Link>
        <span className={styles.fmt}>{fmt.toUpperCase()}</span>
      </div>

      {/* The reader shell is position:fixed, so THIS div is the scroll container,
          not the document. A scrollable div with no tabindex and no focusable
          children is keyboard-unreachable in engines that don't implement
          keyboard-focusable scrollers -- Safari, i.e. every browser on iPadOS,
          the platform the PDF path was fixed for in #1584. TXT is the only
          branch with nothing focusable inside it (PDF has the iframe, audio has
          <audio controls>, comics have prev/next), so it is the only one that
          needs the container itself to take focus. F-f8fdc9. */}
      <div
        className={styles.body}
        {...(fmt === 'txt' ? { tabIndex: 0, role: 'region', 'aria-label': t('Book content') } : {})}
      >
        {fmt === 'pdf' && (
          <iframe className={styles.pdf} src={pdfSrc} title={t('PDF reader')} />
        )}

        {AUDIO.has(fmt) && (
          saved === undefined ? <SpinnerCentered size={36} />
            : <AudioPlayer key={`${id}/${fmt}`} src={src} saved={saved} save={save} />
        )}

        {fmt === 'txt' && (
          textErr ? <EmptyState message={t('Could not load this text file.')} />
            : text === null || saved === undefined ? <SpinnerCentered size={36} />
              : <TextViewer key={id} text={text} saved={saved} save={save} />
        )}

        {COMIC.has(fmt) && (saved === undefined ? <SpinnerCentered size={36} />
          : <ComicViewer key={`${id}/${fmt}`} id={id} format={fmt} saved={saved} save={save} />)}

        {!['pdf', 'txt'].includes(fmt) && !AUDIO.has(fmt) && !COMIC.has(fmt) && (
          // djvu / other — server reader handles rendering
          <div className={styles.fallback}>
            <p>{t('This format opens in the full-screen reader.')}</p>
            <a className={styles.fallbackBtn} href={apiUrl(withLookupMode(`/read/${id}/${fmt}`, lookupMode))}>{t('Open reader')}</a>
          </div>
        )}
      </div>
    </div>
  );
}

interface PlaceProps { saved: string | null; save: (place: NativePlace) => void }

function AudioPlayer({ src, saved, save }: PlaceProps & { src: string }) {
  const t = useT();
  const start = Number(saved) || 0;
  const heard = useRef(start);
  const keep = (audio: HTMLAudioElement, always = true) => {
    const at = audio.currentTime;
    if (!Number.isFinite(audio.duration) || audio.duration <= 0) return;
    if (!always && Math.abs(at - heard.current) < AUDIO_SAVE_EVERY) return;
    if (at === heard.current) return;
    heard.current = at;
    save({ bookmark: at.toFixed(1), percentage: Math.min(100, (at / audio.duration) * 100) });
  };
  const player = useRef<HTMLAudioElement>(null);
  const keepRef = useRef(keep);
  keepRef.current = keep;
  // Closing the reader while it plays: the last seconds count too.
  useLayoutEffect(() => {
    const audio = player.current;
    return () => { if (audio) keepRef.current(audio); };
  }, []);
  return (
    <div className={styles.audioWrap}>
      <audio ref={player} className={styles.audio} controls preload="metadata" src={src}
        onLoadedMetadata={({ currentTarget: audio }) => {
          // A recording heard to the end starts over.
          if (start > 0 && start < audio.duration - 3) audio.currentTime = start;
        }}
        onTimeUpdate={(event) => keep(event.currentTarget, false)}
        onPause={(event) => keep(event.currentTarget)}
        onSeeked={(event) => {
          // Jumping to the saved place is not a new one.
          if (Math.abs(event.currentTarget.currentTime - heard.current) > 1) keep(event.currentTarget);
        }}>
        {t('Your browser cannot play this audio format.')}
      </audio>
    </div>
  );
}

/** The place is the share of the text above the window, so it holds when the
 *  window or the letters change size. */
function TextViewer({ text, saved, save }: PlaceProps & { text: string }) {
  const ref = useRef<HTMLPreElement>(null);
  useLayoutEffect(() => {
    const scroller = ref.current?.parentElement;
    if (!scroller) return;
    const share = Number(saved);
    if (share > 0 && share < 1) scroller.scrollTop = share * scroller.scrollHeight;
    let at = scroller.scrollTop;
    const onScroll = () => {
      const { scrollTop, scrollHeight, clientHeight } = scroller;
      if (Math.abs(scrollTop - at) < 2) return;
      at = scrollTop;
      const end = scrollTop + clientHeight >= scrollHeight - 2;
      save({
        bookmark: (scrollTop / scrollHeight).toFixed(6),
        percentage: end ? 100 : ((scrollTop + clientHeight) / scrollHeight) * 100,
      });
    };
    scroller.addEventListener('scroll', onScroll, { passive: true });
    return () => scroller.removeEventListener('scroll', onScroll);
    // The saved place is where this opens; later saves must not scroll it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, save]);
  return <pre ref={ref} className={styles.text}>{text}</pre>;
}

/** Native comic viewer: server extracts pages; we show one <img> at a time with
 *  prev/next + arrow-key nav. No client archive lib needed. */
function ComicViewer({ id, format, saved, save }: PlaceProps & { id: string; format: string }) {
  const t = useT();
  const [pages, setPages] = useState<number | null>(null);
  // Counted from 0, as the classic comic reader stores it.
  const [page, setPage] = useState(() => Math.max(0, Number.parseInt(saved ?? '', 10) || 0));
  const shown = useRef(page);
  const [err, setErr] = useState(false);

  const comicPath = `/api/v1/books/${id}/comic`;
  const query = new URLSearchParams({ format }).toString();

  useEffect(() => {
    let alive = true;
    apiGet<{ pages: number }>(`${comicPath}?format=${encodeURIComponent(format)}`)
      .then((d) => {
        if (!alive) return;
        setPages(d.pages);
        setPage((p) => Math.min(p, Math.max(0, d.pages - 1)));
      })
      .catch(() => { if (alive) setErr(true); });
    return () => { alive = false; };
  }, [comicPath, query]);

  const go = useCallback((d: number) => {
    setPage((p) => Math.min(Math.max(0, p + d), (pages ?? 1) - 1));
  }, [pages]);

  useEffect(() => {
    if (!pages || page >= pages || page === shown.current) return;
    shown.current = page;
    save({ bookmark: String(page), percentage: ((page + 1) / pages) * 100 });
  }, [page, pages, save]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight') go(1);
      if (e.key === 'ArrowLeft') go(-1);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [go]);

  if (err) return <EmptyState message={t('Could not read this comic archive.')} />;
  if (pages === null) return <SpinnerCentered size={36} />;
  if (pages === 0) return <EmptyState message={t('No pages found in this comic.')} />;

  return (
    <div className={styles.comic}>
      <button className={styles.comicNav} onClick={() => go(-1)} disabled={page === 0}
        aria-label={t('Previous page')}><ChevronLeft size={28} /></button>
      <img className={styles.comicPage} src={apiUrl(`${comicPath}/${page}?${query}`)}
        alt={t('Page {number}', { number: page + 1 })} />
      <button className={styles.comicNav} onClick={() => go(1)} disabled={page >= pages - 1}
        aria-label={t('Next page')}><ChevronRight size={28} /></button>
      <div className={styles.comicPager}>{page + 1} / {pages}</div>
    </div>
  );
}
