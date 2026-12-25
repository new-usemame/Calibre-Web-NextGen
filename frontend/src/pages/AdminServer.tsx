import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Search, Settings } from 'lucide-react';
import { Link } from 'wouter';
import { apiGet, apiPost, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PasswordInput } from '../components/PasswordInput';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import admin from './Admin.module.css';
import styles from './AdminServer.module.css';

type Value = string | number | boolean | null;

interface Field {
  key: string;
  type: 'bool' | 'text' | 'int' | 'choice' | 'secret';
  label: string;
  help: string;
  value?: Value;
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  placeholder?: string;
  /** Shown only while these other settings have these values. */
  when?: [string, Value][];
  /** Why it can't be changed here, for example set by the environment. */
  locked?: string;
  restart?: boolean;
  is_set?: boolean;
  removable?: boolean;
}

interface Section { key: string; title: string; fields: Field[] }
interface ServerSettings { sections: Section[]; restarting?: boolean; notes?: string[] }

const QUERY = ['admin-server'];
const ADDRESS = '/api/v1/admin/server';
const pause = (ms: number) => new Promise((resolve) => { setTimeout(resolve, ms); });

/** Resolves once the server answers again after a restart; false after two minutes. */
async function serverIsBack(): Promise<ServerSettings | null> {
  const start = Date.now();
  let wasAway = false;
  while (Date.now() - start < 120_000) {
    await pause(2000);
    try {
      const settings = await apiGet<ServerSettings>(ADDRESS);
      // It answers for a moment longer before it goes down.
      if (wasAway || Date.now() - start > 12_000) return settings;
    } catch { wasAway = true; }
  }
  return null;
}

/** The server's own settings (#584): what the classic "Basic Configuration"
 *  holds, drawn from the list the server sends (cps/api/admin_server.py). */
export function AdminServer() {
  const t = useT();
  const client = useQueryClient();
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: QUERY, queryFn: () => apiGet<ServerSettings>(ADDRESS),
  });
  const [changes, setChanges] = useState<Record<string, Value>>({});
  const [search, setSearch] = useState('');
  const [busy, setBusy] = useState<'saving' | 'restarting' | null>(null);
  const [result, setResult] = useState<{ ok: boolean; text: string[] } | null>(null);

  // A link to one setting (#config_kobo_sync) finds it once the list is here.
  const shown = useRef(false);
  useEffect(() => {
    if (!data || shown.current) return;
    shown.current = true;
    const target = document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
    if (!target) return;
    target.scrollIntoView({ block: 'center' });
    target.focus({ preventScroll: true });
  }, [data]);

  const layout = {
    title: t('Basic settings'), icon: Settings, width: 'text' as const,
    back: { href: '/admin', label: t('Admin') },
  };
  if (error) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the settings.')} onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (isLoading || !data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const fields = new Map(data.sections.flatMap((section) => section.fields).map((field) => [field.key, field]));
  const current = (key: string) => (key in changes ? changes[key] : fields.get(key)?.value ?? null);
  const change = (field: Field, value: Value) => {
    setResult(null);
    setChanges((before) => {
      const next = { ...before, [field.key]: value };
      const untouched = field.type === 'secret' ? value === '' : value === field.value;
      if (untouched) delete next[field.key];
      return next;
    });
  };
  const applies = (field: Field) => (field.when ?? []).every(([key, value]) => current(key) === value);
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const found = (section: Section, field: Field) => {
    const text = `${section.title} ${field.label} ${field.help}`.toLocaleLowerCase();
    return words.every((word) => text.includes(word));
  };
  // A search also finds a setting that is hidden until another one is on.
  const visible = data.sections.map((section) => ({
    ...section,
    fields: section.fields.filter((field) => (words.length ? found(section, field) : applies(field))),
  })).filter((section) => section.fields.length > 0);

  const changed = Object.keys(changes);
  const restarts = changed.some((key) => fields.get(key)?.restart);

  const save = async () => {
    setBusy('saving');
    setResult(null);
    try {
      let saved = await apiPost<ServerSettings>(ADDRESS, {
        values: Object.fromEntries(changed.map((key) => [
          key, fields.get(key)?.type === 'int' ? Number(changes[key]) : changes[key],
        ])),
      });
      const notes = saved.notes ?? [];
      if (saved.restarting) {
        setBusy('restarting');
        const back = await serverIsBack();
        if (!back) {
          setResult({ ok: false, text: [t('Your settings are saved, but the server has not come back yet. Check its log.')] });
          return;
        }
        saved = back;
      }
      client.setQueryData(QUERY, saved);
      setChanges({});
      setResult({ ok: true, text: [t('Settings saved.'), ...notes] });
      // Uploads, Kobo sync and others decide what the rest of the app shows.
      void client.invalidateQueries({ predicate: (query) => query.queryKey[0] !== QUERY[0] });
    } catch (reason) {
      setResult({ ok: false, text: [reason instanceof ApiError ? reason.message : t('Could not save the settings.')] });
    } finally {
      setBusy(null);
    }
  };

  const control = (field: Field) => {
    const help = [field.locked && `${field.key}-locked`, field.help && `${field.key}-help`].filter(Boolean).join(' ') || undefined;
    const common = { id: field.key, disabled: !!field.locked || !applies(field) || busy !== null, 'aria-describedby': help };
    const value = current(field.key);
    const notes = <>
      {field.locked && <p id={`${field.key}-locked`} className={admin.fieldHint}>{field.locked}</p>}
      {field.help && <p id={`${field.key}-help`} className={admin.fieldHint}>{field.help}</p>}
    </>;
    if (field.type === 'bool') {
      return <div key={field.key} className={styles.setting}>
        <label className={`${admin.checkField} ${styles.check}`}>
          <input type="checkbox" {...common} checked={value === true}
            onChange={(event) => change(field, event.target.checked)} />
          <span>{field.label}</span>
        </label>
        {notes}
      </div>;
    }
    return <div key={field.key} className={`${admin.field} ${styles.setting}`}>
      <label htmlFor={field.key}>{field.label}</label>
      {field.type === 'choice' && (
        <select {...common} value={String(value)} onChange={(event) => change(field, event.target.value)}>
          {field.options?.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          {!field.options?.some((option) => option.value === value) && <option value={String(value)}>{String(value)}</option>}
        </select>
      )}
      {field.type === 'text' && (
        <input {...common} type="text" value={String(value ?? '')} placeholder={field.placeholder} autoComplete="off"
          spellCheck={false} onChange={(event) => change(field, event.target.value)} />
      )}
      {field.type === 'int' && (
        <input {...common} type="number" min={field.min} max={field.max} required value={String(value ?? '')}
          onChange={(event) => change(field, event.target.value === String(field.value) ? field.value ?? '' : event.target.value)} />
      )}
      {field.type === 'secret' && <div className={styles.secret}>
        <PasswordInput {...common} wrapClassName={styles.secretInput} autoComplete="new-password"
          value={typeof changes[field.key] === 'string' ? String(changes[field.key]) : ''}
          placeholder={changes[field.key] === null ? t('Removed when you save')
            : field.is_set ? t('Saved. Type a new one to replace it.') : ''}
          onChange={(event) => change(field, event.target.value)} />
        {field.is_set && field.removable && !field.locked && (
          <button type="button" className={styles.plain} disabled={common.disabled}
            onClick={() => change(field, changes[field.key] === null ? '' : null)}>
            {changes[field.key] === null ? t('Undo') : t('Remove')}
          </button>
        )}
      </div>}
      {notes}
    </div>;
  };

  return (
    <PageLayout {...layout} hint={<>
      {t('Sign-in methods, HTTPS and proxies are under')} <Link href="/admin#security-settings">{t('Security')}</Link>.
      {' '}{t('Language, lists and tags for uploads are under')} <Link href="/admin#library-settings">{t('Library')}</Link>.
    </>}>
      <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <div className={styles.search} role="search">
          <Search size={16} aria-hidden="true" focusable={false} />
          <input type="search" value={search} placeholder={t('Find a setting')} aria-label={t('Find a setting')}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault(); }} />
        </div>
        {visible.map((section) => (
          <section key={section.key} id={section.key} aria-labelledby={`${section.key}-title`}
            className={`${admin.newForm} ${admin.anchorSection}`}>
            <h2 id={`${section.key}-title`} className={admin.settingsTitle}>{section.title}</h2>
            {section.fields.map(control)}
          </section>
        ))}
        {visible.length === 0 && <p className={admin.fieldHint} role="status">{t('No setting matches.')}</p>}
        <div className={changed.length || busy || result ? styles.bar : undefined} role="status">
          {(changed.length > 0 || busy) && <>
            <span className={styles.count}>
              {busy === 'restarting' ? t('Saved. The server is restarting…')
                : changed.length === 1 ? t('1 change') : t('{count} changes', { count: changed.length })}
              {restarts && !busy && <small><RotateCcw size={12} aria-hidden="true" focusable={false} /> {t('Saving restarts the server.')}</small>}
            </span>
            <button type="button" className={styles.plain} disabled={busy !== null}
              onClick={() => { setChanges({}); setResult(null); }}>{t('Discard')}</button>
            <button type="submit" className={admin.submitBtn} disabled={busy !== null}>
              {busy === 'saving' ? t('Saving…') : t('Save settings')}
            </button>
          </>}
          {result && !busy && <div className={`${styles.result} ${result.ok ? styles.ok : styles.bad}`}>
            {result.text.map((line) => <p key={line}>{line}</p>)}
          </div>}
        </div>
      </form>
    </PageLayout>
  );
}
