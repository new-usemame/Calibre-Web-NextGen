import { useState, useCallback } from 'react';
import { Link } from 'wouter';
import { UploadCloud, CheckCircle2, AlertCircle, Loader2 } from 'lucide-react';
import { useUploadBooks, useMe } from '../lib/queries';
import { useImportWatch } from '../lib/uploadImportStore';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { canUploadBooks } from '../lib/permissions';
import type { UploadResult } from '../lib/api';
import { ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Upload.module.css';

export function Upload() {
  const t = useT();
  const me = useMe().data;
  const upload = useUploadBooks();
  const watch = useImportWatch();
  const [dragover, setDragover] = useState(false);
  const [result, setResult] = useState<UploadResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const send = useCallback(
    (files: File[]) => {
      if (files.length === 0 || upload.isPending) return;
      setError(null);
      setResult(null);
      upload.mutate(files, {
        onSuccess: (r) => setResult(r),
        onError: (e) => setError(e instanceof ApiError ? e.message : t('Upload failed.')),
      });
    },
    [upload, t],
  );

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragover(false);
    if (upload.isPending) return;
    send(Array.from(e.dataTransfer.files));
  };

  // #1288 (cross-family review): hiding the links that point here is not the
  // same as gating the page. A bookmark, browser history, or an admin turning
  // "Enable Uploads" off while this page is already open all left a fully
  // working dropzone whose every request the server would refuse. Say so
  // instead — canUploadBooks is meant to gate ALL upload controls, this
  // included. (Rendered before the dropzone so drag-and-drop is gone too, not
  // merely the file input.)
  const layout = { width: 'text', title: t('Upload books'), icon: PAGE_ICONS.upload } as const;
  if (!canUploadBooks(me)) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={t('Uploading is not available for your account on this server.')} />
        <div className={styles.afterActions}>
          <Link href="/"><Button variant="ghost">{t('Back to library')}</Button></Link>
        </div>
      </PageLayout>
    );
  }

  return (
    <PageLayout {...layout} hint={t("Files are queued for the library's ingest process and appear once imported.")}>
      <label
        className={dragover ? styles.dropzoneActive : styles.dropzone}
        onDragOver={(e) => { e.preventDefault(); if (!upload.isPending) setDragover(true); }}
        onDragLeave={() => setDragover(false)}
        onDrop={onDrop}
      >
        {upload.isPending ? (
          <span className={styles.spin}><Loader2 size={40} aria-hidden="true" focusable={false} /></span>
        ) : (
          <UploadCloud size={40} className={styles.dropIcon} aria-hidden="true" focusable={false} />
        )}
        <p className={styles.dropText}>
          {upload.isPending ? t('Uploading…') : t('Drop files here, or click to choose')}
        </p>
        <input
          type="file"
          multiple
          className={styles.fileInput}
          disabled={upload.isPending}
          aria-label={t('Choose books to upload')}
          onChange={(e) => {
            send(Array.from(e.target.files ?? []));
            e.target.value = '';
          }}
        />
      </label>

      <div className={error ? styles.banner : styles.statusEmpty} role="alert">
        {error && <><AlertCircle size={16} aria-hidden="true" focusable={false} /> {error}</>}
      </div>

      <div className={result ? styles.results : styles.statusEmpty} role="status" aria-live="polite">
        {result && <>
          {result.queued.length > 0 && (
            <div className={styles.queued}>
              <p className={styles.resultHeading}>
                <CheckCircle2 size={16} aria-hidden="true" focusable={false} />{' '}
                {result.queued.length === 1
                  ? t('{count} file queued for import', { count: result.queued.length })
                  : t('{count} files queued for import', { count: result.queued.length })}
              </p>
              <ul>{result.queued.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          )}
          {result.errors.length > 0 && (
            <div className={styles.failed}>
              <p className={styles.resultHeading}>
                <AlertCircle size={16} aria-hidden="true" focusable={false} />{' '}
                {result.errors.length === 1
                  ? t('{count} file rejected', { count: result.errors.length })
                  : t('{count} files rejected', { count: result.errors.length })}
              </p>
              <ul>{result.errors.map((e) => <li key={e.filename}>{e.filename} — {e.error}</li>)}</ul>
            </div>
          )}
          {result.queued.length > 0 && watch && (
            // Quiet while the count climbs, so a large batch does not have a
            // screen reader announcing every update; the end is announced.
            <p className={styles.importProgress} aria-live={watch.status === 'watching' ? 'off' : 'polite'}>
              {t('{done} of {total} imported', { done: watch.imported, total: watch.expected })}
              {watch.status === 'stalled' && (
                <>{' '}{t('No new books have appeared for a while; {count} not imported yet.', { count: watch.expected - watch.imported })}</>
              )}
            </p>
          )}
          {result.queued.length > 0 && (
            <div className={styles.afterActions}>
              <Link href="/"><Button variant="ghost">{t('Back to library')}</Button></Link>
              <Link href="/tasks"><Button variant="ghost">{t('See what happened to each file')}</Button></Link>
            </div>
          )}
        </>}
      </div>
    </PageLayout>
  );
}
