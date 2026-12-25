import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RotateCcw, Search, type LucideIcon } from 'lucide-react';
import { apiGet, apiPost, ApiError, type SidebarLink } from '../lib/api';
import { useT } from '../lib/i18n';
import { MetadataTypeahead } from './MetadataTypeahead';
import { PageLayout } from './PageLayout';
import { PasswordInput } from './PasswordInput';
import { RankingList, type Ranked } from './RankingList';
import { SectionError } from './SectionError';
import { SidebarLinksField } from './SidebarLinksField';
import { SpinnerCentered } from './Spinner';
import admin from '../pages/Admin.module.css';
import styles from './ServerSettings.module.css';

type Single = string | number | boolean | null;
type Value = Single | string[] | Ranked[] | SidebarLink[];

interface Field {
  key: string;
  type: 'bool' | 'text' | 'number' | 'choice' | 'several' | 'ranking' | 'links' | 'secret';
  label: string;
  help: string;
  value?: Value;
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  step?: number;
  /** The entries of a ranking can be turned off. */
  switchable?: boolean;
  placeholder?: string;
  required?: boolean;
  /** A text of several lines. */
  rows?: number;
  maxlength?: number;
  /** What to suggest while typing. */
  suggest?: 'tags';
  /** A text to open: lines of [text, example]. */
  details?: { title: string; lines: [string, string][] };
  /** Shown only while these other settings have this value, or one of these. */
  when?: [string, Single | Single[]][];
  /** Why it can't be changed here, for example set by the environment. */
  locked?: string;
  restart?: boolean;
  is_set?: boolean;
  removable?: boolean;
}

interface Section { key: string; title: string; fields: Field[] }
interface Settings { sections: Section[]; restarting?: boolean; notes?: string[] }

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
const pause = (ms: number) => new Promise((resolve) => { setTimeout(resolve, ms); });

/** Resolves once the server answers again after a restart; false after two minutes. */
async function serverIsBack(address: string): Promise<Settings | null> {
  const start = Date.now();
  let wasAway = false;
  while (Date.now() - start < 120_000) {
    await pause(2000);
    try {
      const settings = await apiGet<Settings>(address);
      // It answers for a moment longer before it goes down.
      if (wasAway || Date.now() - start > 12_000) return settings;
    } catch { wasAway = true; }
  }
  return null;
}

interface Props {
  /** Where the list comes from and is saved to; cps/api/settings_fields.py describes it. */
  address: string;
  title: string;
  icon: LucideIcon;
  hint?: ReactNode;
  /** Texts to show under a setting, by its key, that the page knows and the server's list doesn't. */
  help?: Record<string, string>;
  /** What to ask before everything goes back to its default, if the page offers that. */
  resetQuestion?: string;
}

/** A page of server settings, drawn from the list the server sends (#584). */
export function ServerSettings({ address, title, icon, hint, help: more, resetQuestion }: Props) {
  const t = useT();
  const client = useQueryClient();
  const query = ['server-settings', address];
  const { data, error, isLoading, refetch } = useQuery({
    queryKey: query, queryFn: () => apiGet<Settings>(address),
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

  const layout = { title, icon, width: 'text' as const, back: { href: '/admin', label: t('Admin') } };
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
      const untouched = field.type === 'secret' ? value === '' : same(value, field.value);
      if (untouched) delete next[field.key];
      return next;
    });
  };
  const applies = (field: Field) => (field.when ?? []).every(([key, value]) => (
    Array.isArray(value) ? value.includes(current(key) as Single) : current(key) === value));
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const found = (section: Section, field: Field) => {
    const options = field.type === 'several' || field.type === 'ranking' ? field.options?.map((option) => option.label).join(' ') : '';
    const text = `${section.title} ${field.label} ${field.help} ${options}`.toLocaleLowerCase();
    return words.every((word) => text.includes(word));
  };
  // A search also finds a setting that is hidden until another one is on.
  const visible = data.sections.map((section) => ({
    ...section,
    fields: section.fields.filter((field) => (words.length ? found(section, field) : applies(field))),
  })).filter((section) => section.fields.length > 0);

  const changed = Object.keys(changes);
  const restarts = changed.some((key) => fields.get(key)?.restart);

  const send = async (to: string, values: Record<string, unknown>, done: string) => {
    setBusy('saving');
    setResult(null);
    try {
      let saved = await apiPost<Settings>(to, { values });
      const notes = saved.notes ?? [];
      if (saved.restarting) {
        setBusy('restarting');
        const back = await serverIsBack(address);
        if (!back) {
          setResult({ ok: false, text: [t('Your settings are saved, but the server has not come back yet. Check its log.')] });
          return;
        }
        saved = back;
      }
      client.setQueryData(query, saved);
      setChanges({});
      setResult({ ok: true, text: [done, ...notes] });
      // Uploads, Kobo sync and others decide what the rest of the app shows.
      void client.invalidateQueries({ predicate: (other) => other.queryKey[0] !== query[0] });
    } catch (reason) {
      setResult({ ok: false, text: [reason instanceof ApiError ? reason.message : t('Could not save the settings.')] });
    } finally {
      setBusy(null);
    }
  };
  const save = () => send(address, Object.fromEntries(changed.map((key) => [
    key, fields.get(key)?.type === 'number' ? Number(changes[key]) : changes[key],
  ])), t('Settings saved.'));
  const reset = () => {
    if (resetQuestion && window.confirm(resetQuestion)) void send(`${address}/reset`, {}, t('Everything is back to its default.'));
  };

  const control = (field: Field) => {
    const about = more?.[field.key] ?? field.help;
    const help = [field.locked && `${field.key}-locked`, about && `${field.key}-help`].filter(Boolean).join(' ') || undefined;
    const common = { id: field.key, disabled: !!field.locked || !applies(field) || busy !== null, 'aria-describedby': help };
    const value = current(field.key);
    const notes = <>
      {field.locked && <p id={`${field.key}-locked`} className={admin.fieldHint}>{field.locked}</p>}
      {about && <p id={`${field.key}-help`} className={admin.fieldHint}>{about}</p>}
      {field.details && <details className={`${admin.fieldHint} ${styles.details}`}>
        <summary>{field.details.title}</summary>
        {field.details.lines.map(([text, example]) => <p key={text + example}>{text} {example && <code>{example}</code>}</p>)}
      </details>}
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
    if (field.type === 'several' || field.type === 'ranking') {
      const chosen = value as string[];
      const longest = Math.max(0, ...(field.options ?? []).map((option) => option.label.length));
      return <fieldset key={field.key} id={field.key} tabIndex={-1} className={`${admin.field} ${styles.setting} ${styles.group}`}
        disabled={common.disabled} aria-describedby={help}>
        <legend>{field.label}</legend>
        {field.type === 'ranking' ? (
          <RankingList names={new Map(field.options?.map((option) => [option.value, option.label]))}
            value={value as Ranked[]} switchable={field.switchable} disabled={common.disabled}
            onChange={(ranked) => change(field, ranked)} />
        ) : <div className={`${styles.options} ${longest < 9 ? styles.short : longest > 15 ? styles.long : ''}`}>
          {field.options?.map((option) => (
            <label key={option.value} className={admin.checkField}>
              <input type="checkbox" checked={chosen.includes(option.value)}
                onChange={(event) => change(field, (field.options ?? []).map((other) => other.value)
                  .filter((other) => (other === option.value ? event.target.checked : chosen.includes(other))))} />
              <span>{option.label}</span>
            </label>
          ))}
        </div>}
        {notes}
      </fieldset>;
    }
    if (field.type === 'links') {
      return <div key={field.key} id={field.key} className={styles.setting}>
        <SidebarLinksField links={value as SidebarLink[]} onChange={(links) => change(field, links)} />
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
      {field.type === 'text' && (field.suggest ? (
        <MetadataTypeahead id={field.key} field={field.suggest} multi maxLength={field.maxlength} disabled={common.disabled}
          aria-describedby={help} value={String(value ?? '')} onChange={(text) => change(field, text)} />
      ) : field.rows ? (
        <textarea {...common} rows={field.rows} maxLength={field.maxlength} value={String(value ?? '')}
          spellCheck={false} onChange={(event) => change(field, event.target.value)} />
      ) : (
        <input {...common} type="text" value={String(value ?? '')} placeholder={field.placeholder} autoComplete="off"
          required={field.required} maxLength={field.maxlength} spellCheck={false}
          onChange={(event) => change(field, event.target.value)} />
      ))}
      {field.type === 'number' && (
        <input {...common} type="number" min={field.min} max={field.max} step={field.step} required value={String(value ?? '')}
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
    <PageLayout {...layout} hint={hint}>
      <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <div className={styles.search} role="search">
          <Search size={16} aria-hidden="true" focusable={false} />
          <input type="search" value={search} placeholder={t('Find a setting')} aria-label={t('Find a setting')}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault(); }} />
        </div>
        <nav className={styles.sections} aria-label={t('Sections')}>
          {visible.map((section) => <a key={section.key} href={`#${section.key}`}>{section.title}</a>)}
        </nav>
        {visible.map((section) => (
          <section key={section.key} id={section.key} aria-labelledby={`${section.key}-title`}
            className={`${admin.newForm} ${admin.anchorSection}`}>
            <h2 id={`${section.key}-title`} className={admin.settingsTitle}>{section.title}</h2>
            {section.fields.map(control)}
          </section>
        ))}
        {visible.length === 0 && <p className={admin.fieldHint} role="status">{t('No setting matches.')}</p>}
        {resetQuestion && !words.length && (
          <button type="button" className={`${styles.plain} ${styles.reset}`} disabled={busy !== null} onClick={reset}>
            {t('Reset to defaults')}
          </button>
        )}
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
