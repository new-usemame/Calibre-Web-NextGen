import { useState } from 'react';
import type { FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, CircleAlert, Download, Trash2 } from 'lucide-react';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { PasswordInput } from '../components/PasswordInput';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiDelete, apiGet, apiPost, apiUrl, ApiError } from '../lib/api';
import { formatDateTime } from '../lib/dateFormat';
import { useI18n, useT } from '../lib/i18n';
import styles from './AdminBackups.module.css';

interface Backup {
  name: string; size: number; readable: boolean; created: string | null; version: string; encrypted: boolean;
  options: { fonts?: boolean; annotations?: boolean }; secrets: 'included' | 'left_out' | 'none';
  unhealthy: string[]; missing: string[];
}
interface Folder { present: boolean; bytes: number }
interface Backups {
  backups: Backup[]; free: number | null; has_sensitive: boolean;
  options: { fonts: Folder; annotations: Folder }; passphrase: { min: number; max: number };
}

const ADDRESS = '/api/v1/admin/backups';

/** Configuration backups: the databases and settings, not the books (cps/api/admin_backup.py). */
export function AdminBackups() {
  const t = useT();
  const { locale } = useI18n();
  const client = useQueryClient();
  const { data, error, refetch } = useQuery({ queryKey: ['admin-backups'], queryFn: () => apiGet<Backups>(ADDRESS), staleTime: 0 });
  const [passphrase, setPassphrase] = useState('');
  const [fonts, setFonts] = useState(true);
  const [annotations, setAnnotations] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [said, setSaid] = useState<{ at: string; ok: boolean; text: string } | null>(null);

  const layout = { title: t('Backups'), icon: Archive, back: { href: '/admin', label: t('Admin') } } as const;
  if (error && !data) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the backups.')}
      onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const megabytes = (bytes: number) => (bytes < 1073741824
    ? t('{n} MB', { n: new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(bytes / 1048576) })
    : new Intl.NumberFormat(locale, { style: 'unit', unit: 'gigabyte', maximumFractionDigits: 1 }).format(bytes / 1073741824));
  const when = (iso: string | null) => (iso ? formatDateTime(iso) : '');
  const act = async (at: string, work: () => Promise<string>) => {
    setBusy(at);
    setSaid(null);
    try {
      setSaid({ at, ok: true, text: await work() });
    } catch (reason) {
      setSaid({ at, ok: false, text: reason instanceof ApiError ? reason.message : t('That did not work. Check the log.') });
    } finally { setBusy(null); }
  };
  const note = (at: string) => <p role="status" className={said?.at === at && !said.ok ? styles.bad : styles.note}>{said?.at === at ? said.text : ''}</p>;

  const tooShort = passphrase !== '' && passphrase.length < data.passphrase.min;
  const make = (event: FormEvent) => {
    event.preventDefault();
    if (tooShort) return;
    void act('make', async () => {
      await apiPost(ADDRESS, { passphrase: passphrase || null, fonts, annotations });
      setPassphrase('');
      await client.invalidateQueries({ queryKey: ['admin-backups'] });
      return t('The backup is ready.');
    });
  };
  const remove = (backup: Backup) => {
    if (!window.confirm(t('Delete this backup? It cannot be brought back.'))) return;
    void act(backup.name, async () => {
      await apiDelete(`${ADDRESS}/${encodeURIComponent(backup.name)}`);
      await client.invalidateQueries({ queryKey: ['admin-backups'] });
      return '';
    });
  };

  return (
    <PageLayout {...layout}>
      <section className={styles.section} aria-labelledby="backups-make">
        <h2 id="backups-make">{t('Make a backup')}</h2>
        <p className={styles.lead}>{t('Saves the databases and settings: users, shelves, reading progress, devices and the library details. The books themselves are not in it.')}</p>
        <form className={styles.form} onSubmit={make}>
          {data.has_sensitive && <div className={styles.field}>
            <label htmlFor="backup-passphrase">{t('Passphrase (optional)')}</label>
            <PasswordInput id="backup-passphrase" value={passphrase} autoComplete="new-password" maxLength={data.passphrase.max}
              onChange={(event) => setPassphrase(event.target.value)} aria-invalid={tooShort} />
            <p className={tooShort ? styles.bad : styles.hint}>
              {tooShort ? t('Use at least {n} characters.', { n: data.passphrase.min })
                : t('With a passphrase the backup also holds the encryption keys, the Google files and the Calibre plugins, locked with it. Without one they are left out: saved email passwords have to be entered again after a restore, and Book sources cannot open its saved connections without their key. There is no way to recover a forgotten passphrase.')}
            </p>
          </div>}
          {data.options.fonts.present && <label className={styles.check}>
            <input type="checkbox" checked={fonts} onChange={(event) => setFonts(event.target.checked)} />
            <span>{t('Include the reader fonts ({size})', { size: megabytes(data.options.fonts.bytes) })}</span>
          </label>}
          {data.options.annotations.present && <label className={styles.check}>
            <input type="checkbox" checked={annotations} onChange={(event) => setAnnotations(event.target.checked)} />
            <span>{t('Include the saved copies of highlights and notes ({size})', { size: megabytes(data.options.annotations.bytes) })}</span>
          </label>}
          <p className={styles.hint}>{t('A backup always holds the password hashes and device tokens of your users. Keep it somewhere private.')}</p>
          <div className={styles.actions}>
            <Button type="submit" disabled={busy !== null || tooShort}>
              <Archive size={15} aria-hidden="true" focusable={false} /> {busy === 'make' ? t('Making the backup…') : t('Make a backup')}</Button>
            {data.free != null && <span className={styles.note}>{t('Free space: {size}', { size: megabytes(data.free) })}</span>}
          </div>
          {note('make')}
        </form>
      </section>

      <section className={styles.section} aria-labelledby="backups-list">
        <h2 id="backups-list">{t('Your backups')}</h2>
        {data.backups.length === 0 && <p className={styles.lead}>{t('There are no backups yet.')}</p>}
        {data.backups.map((backup) => (
          <article key={backup.name} className={styles.backup} aria-labelledby={`backup-${backup.name}`}>
            <div className={styles.what}>
              <h3 id={`backup-${backup.name}`}>{backup.readable ? when(backup.created) : backup.name}</h3>
              <p>{[
                megabytes(backup.size),
                backup.version && t('Version {version}', { version: backup.version }),
                backup.secrets === 'included' && t('Key files included, locked with a passphrase'),
                backup.secrets === 'left_out' && t('Key files left out'),
                backup.options.fonts === false && t('Without reader fonts'),
                backup.options.annotations === false && t('Without saved highlights'),
              ].filter(Boolean).join(' · ')}</p>
            </div>
            <a className={styles.download} href={apiUrl(`${ADDRESS}/${encodeURIComponent(backup.name)}`)} download
              aria-label={`${t('Download')}: ${backup.readable ? when(backup.created) : backup.name}`}>
              <Download size={15} aria-hidden="true" focusable={false} /> {t('Download')}</a>
            <Button variant="ghost" size="sm" disabled={busy !== null} onClick={() => remove(backup)}
              aria-label={`${t('Delete')}: ${backup.readable ? when(backup.created) : backup.name}`}>
              <Trash2 size={14} aria-hidden="true" focusable={false} /> {t('Delete')}</Button>
            {!backup.readable && <p className={styles.warn}><CircleAlert size={16} aria-hidden="true" focusable={false} />{t('This file is not a readable backup.')}</p>}
            {backup.unhealthy.length > 0 && <p className={styles.warn}><CircleAlert size={16} aria-hidden="true" focusable={false} />
              {t('A database failed its check when this backup was made: {names}', { names: backup.unhealthy.join(', ') })}</p>}
            {backup.missing.length > 0 && <p className={styles.warn}><CircleAlert size={16} aria-hidden="true" focusable={false} />
              {t('Not in this backup: {names}', { names: backup.missing.join(', ') })}</p>}
            {note(backup.name)}
          </article>
        ))}
      </section>
    </PageLayout>
  );
}
