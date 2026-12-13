import { useEffect, useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, Loader2, UploadCloud, X } from 'lucide-react';
import { ApiError, type UploadResult } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT } from '../lib/i18n';
import { canUploadBooks } from '../lib/permissions';
import { useMe, useUploadBooks } from '../lib/queries';
import { useImportWatch } from '../lib/uploadImportStore';
import styles from './LibraryDropZone.module.css';

const DISMISS_MS = 8000;

/** Books dropped anywhere on the library upload right away (#3105). Lives in
 *  the app shell so the outcome survives moving to another page.
 *
 *  A page with its own file picker (Upload, a cover, a font) keeps its drops. */
export function LibraryDropZone() {
  const t = useT();
  const announce = useAnnouncer();
  const allowed = canUploadBooks(useMe().data);
  const upload = useUploadBooks();
  const watch = useImportWatch();
  const [over, setOver] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const busy = upload.isPending;

  const send = (files: File[]) => {
    if (files.length === 0) return;
    setError(null);
    setResult(null);
    announce(t('Uploading…'));
    upload.mutate(files, {
      onSuccess: (r) => {
        setResult(r);
        announce([queuedText(r), rejectedText(r)].filter(Boolean).join('. '), { assertive: r.errors.length > 0 });
      },
      onError: (e) => {
        const message = e instanceof ApiError ? e.message : t('Upload failed.');
        setError(message);
        announce(message, { assertive: true });
      },
    });
  };

  const queuedText = (r: UploadResult) => r.queued.length === 0 ? '' : r.queued.length === 1
    ? t('{count} file queued for import', { count: 1 })
    : t('{count} files queued for import', { count: r.queued.length });
  const rejectedText = (r: UploadResult) => r.errors.length === 0 ? '' : r.errors.length === 1
    ? t('{count} file rejected', { count: 1 })
    : t('{count} files rejected', { count: r.errors.length });

  const latest = useRef({ send, busy });
  latest.current = { send, busy };

  useEffect(() => {
    if (!allowed) return;
    // Chrome also reports "Files" when a cover is dragged out of the page.
    let fromPage = false;
    const accepts = (event: DragEvent) => !fromPage
      && !!event.dataTransfer?.types.includes('Files')
      && !document.querySelector('input[type="file"], [aria-modal="true"]');
    const onStart = () => { fromPage = true; };
    const onEnd = () => { fromPage = false; };
    const onOver = (event: DragEvent) => {
      if (!accepts(event)) return;
      event.preventDefault();
      event.dataTransfer!.dropEffect = latest.current.busy ? 'none' : 'copy';
      setOver(!latest.current.busy);
    };
    const onLeave = (event: DragEvent) => {
      // Only leaving the window itself has nowhere to go.
      if (!event.relatedTarget) setOver(false);
    };
    const onDrop = (event: DragEvent) => {
      setOver(false);
      if (!accepts(event)) return;
      event.preventDefault();
      if (!latest.current.busy) latest.current.send(Array.from(event.dataTransfer!.files));
    };
    window.addEventListener('dragstart', onStart);
    window.addEventListener('dragend', onEnd);
    // A card recycled mid-drag never gets its dragend; no pointer moves during one.
    window.addEventListener('pointermove', onEnd);
    window.addEventListener('dragover', onOver);
    window.addEventListener('dragleave', onLeave);
    window.addEventListener('drop', onDrop);
    return () => {
      setOver(false);
      window.removeEventListener('dragstart', onStart);
      window.removeEventListener('dragend', onEnd);
      window.removeEventListener('pointermove', onEnd);
      window.removeEventListener('dragover', onOver);
      window.removeEventListener('dragleave', onLeave);
      window.removeEventListener('drop', onDrop);
    };
  }, [allowed]);

  // A clean upload clears itself once its books are in; a problem stays until read.
  const finished = !!result && result.errors.length === 0 && watch?.status === 'done';
  useEffect(() => {
    if (!finished) return;
    const timer = window.setTimeout(() => setResult(null), DISMISS_MS);
    return () => window.clearTimeout(timer);
  }, [finished]);

  return (
    <>
      {over && (
        <div className={styles.overlay} aria-hidden="true" data-testid="library-drop-overlay">
          <div className={styles.prompt}>
            <UploadCloud size={40} focusable={false} />
            <span>{t('Drop books to upload')}</span>
          </div>
        </div>
      )}
      {(busy || result || error) && (
        <section className={styles.toast} aria-label={t('Upload books')} data-testid="library-drop-result">
          <div className={styles.body}>
            {busy && <p><span className={styles.spin}><Loader2 size={16} aria-hidden="true" focusable={false} /></span> {t('Uploading…')}</p>}
            {error && <p className={styles.bad}><AlertCircle size={16} aria-hidden="true" /> {error}</p>}
            {result && result.queued.length > 0 && (
              <>
                <p><CheckCircle2 size={16} className={styles.good} aria-hidden="true" /> {queuedText(result)}</p>
                {watch && (
                  <div className={styles.detail}>
                    {t('{done} of {total} imported', { done: watch.imported, total: watch.expected })}
                    {watch.status === 'stalled' && (
                      <>{' '}{t('No new books have appeared for a while; {count} not imported yet.', { count: watch.expected - watch.imported })}</>
                    )}
                  </div>
                )}
              </>
            )}
            {result && result.errors.length > 0 && (
              <>
                <p className={styles.bad}><AlertCircle size={16} aria-hidden="true" /> {rejectedText(result)}</p>
                <ul className={styles.detail}>
                  {result.errors.map((e) => <li key={e.filename}>{e.filename}: {e.error}</li>)}
                </ul>
              </>
            )}
          </div>
          {!busy && (
            <button type="button" className={styles.close} aria-label={t('Dismiss')}
              onClick={() => { setResult(null); setError(null); }}>
              <X size={18} aria-hidden="true" />
            </button>
          )}
        </section>
      )}
    </>
  );
}
