import { useId, useState } from 'react';
import { KeyRound } from 'lucide-react';
import { coverApi, useProviderKeys, type ProviderKey, type ProviderStatus } from '../lib/coverPicker';
import type { SearchLogData } from '../lib/api';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import { PasswordInput } from './PasswordInput';
import styles from './MetadataSources.module.css';

const answered = (p: ProviderStatus) => p.status === 'ok' || p.status === 'empty';
const asked = (providers: ProviderStatus[]) => providers.filter((p) => p.status !== 'disabled');

/** "7 of 9 sources answered". Finding nothing is an answer; refusing is not. */
export function SourceSummary({ providers }: { providers?: ProviderStatus[] }) {
  const t = useT();
  const all = asked(providers ?? []);
  if (!all.length) return null;
  return <>{t('{ok} of {total} sources answered', { ok: all.filter(answered).length, total: all.length })}</>;
}

/** What each source did. One that failed stays in view with what to do about
 *  it; the ones that answered are a click away. */
export function SourceReport({ providers }: { providers: ProviderStatus[] }) {
  const t = useT();
  const failed = asked(providers).filter((p) => !answered(p));
  const fine = providers.filter(answered);
  return (
    <>
      {failed.length > 0 && (
        <ul className={styles.list}>{failed.map((p) => <SourceRow key={p.id} p={p} />)}</ul>
      )}
      {fine.length > 0 && (
        <details className={styles.details}>
          <summary className={styles.summary}>{t('Source details')}</summary>
          <ul className={styles.list}>{fine.map((p) => <SourceRow key={p.id} p={p} />)}</ul>
        </details>
      )}
    </>
  );
}

function SourceRow({ p }: { p: ProviderStatus }) {
  const t = useT();
  const label = {
    ok: t('{n} found', { n: p.count }),
    empty: t('No match'),
    rate_limited: t('Too many requests'),
    blocked: t('Blocked'),
    missing_key: t('Needs a key'),
    error: t('Failed'),
    disabled: t('Off'),
  }[p.status];
  return (
    <li className={styles.row}>
      <span className={styles.name}>{p.name}</span>
      <span className={styles.pill} data-status={p.status}>{label ?? p.status}</span>
      {!answered(p) && p.message && <span className={styles.message}>{t(p.message)}</span>}
    </li>
  );
}

/** The server's own log of this search, for when a source's one-line reason is
 *  not enough. */
export function SearchLog({ log }: { log?: SearchLogData }) {
  const t = useT();
  if (!log?.lines.length) return null;
  return (
    <details className={styles.details}>
      <summary className={styles.summary}>{t('Search log')}</summary>
      <p className={styles.muted}>{t('These lines are marked [search {id}] in the server log.', { id: log.id })}</p>
      <pre className={styles.log} tabIndex={0} aria-label={t('Search log')}>{log.lines.join('\n')}</pre>
    </details>
  );
}

/** Which sources take an API key and whether one is set. The server never sends
 *  the key itself, and only an admin can change one. */
export function ApiKeysPanel({ hint }: { hint: string }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const keys = useProviderKeys(open);
  return (
    <details className={styles.panel} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className={styles.panelSummary}>
        <KeyRound size={15} aria-hidden="true" /> {t('API keys')}
        <span className={styles.panelHint}>{hint}</span>
      </summary>
      <div className={styles.panelBody}>
        {keys.isLoading ? <p className={styles.muted}>{t('Loading…')}</p>
          : keys.isError ? <p className={styles.problem} role="alert">{t('Could not load providers.')}</p>
          : !keys.data?.length ? <p className={styles.muted}>{t('No sources need a key.')}</p>
          : <ul className={styles.keys}>{keys.data.map((k) => <KeyRow key={k.id} k={k} />)}</ul>}
      </div>
    </details>
  );
}

function KeyRow({ k }: { k: ProviderKey }) {
  const t = useT();
  const helpId = useId();
  const isEmail = k.kind === 'email';
  const [value, setValue] = useState(k.value ?? '');
  const [configured, setConfigured] = useState(k.configured);
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'failed'>('idle');
  // A blank email + Save clears it; a blank secret key is not a valid save.
  const canSave = isEmail ? (value.trim().length > 0 || configured) : !!value.trim();
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setState('saving');
    try {
      const trimmed = value.trim();
      setConfigured((await coverApi.saveKey(k.id, trimmed)).configured);
      setValue(isEmail ? trimmed : '');
      setState('saved');
    } catch {
      setState('failed');
    }
  };
  return (
    <li className={styles.key}>
      <div className={styles.keyHead}>
        <span className={styles.name}>{k.name}</span>
        <span className={configured ? styles.keyOn : styles.keyOff}>
          {configured ? t('Configured') : t('Not configured')}
        </span>
        {k.can_edit && k.signup && (
          <a className={styles.keyLink} href={k.signup} target="_blank" rel="noreferrer">
            {t(k.signup_label || 'Get key')} {'\u2192'}
          </a>
        )}
      </div>
      {k.can_edit && (
        <>
          <form className={styles.keyForm} onSubmit={save}>
            {isEmail ? (
              <input type="email" className={`${styles.keyWrap} ${styles.keyInput}`} value={value}
                placeholder={k.placeholder || 'you@example.org'} autoComplete="email"
                aria-describedby={helpId}
                aria-label={t(k.label || '{name} contact email', { name: k.name })}
                onChange={(e) => { setValue(e.target.value); setState('idle'); }} />
            ) : (
              <PasswordInput wrapClassName={styles.keyWrap} className={styles.keyInput} value={value}
                placeholder="••••••" autoComplete="new-password" aria-describedby={helpId}
                aria-label={t(k.label || '{name} API key', { name: k.name })}
                onChange={(e) => { setValue(e.target.value); setState('idle'); }} />
            )}
            <Button type="submit" size="sm" variant="ghost" disabled={state === 'saving' || !canSave}>{t('Save')}</Button>
          </form>
          <p id={helpId} className={styles.muted}>{k.help}</p>
          {k.id === 'openlibrary' && <SaveDataToggle enabled={!!k.save_data} />}
        </>
      )}
      <span role="status" className={state === 'failed' ? styles.problem : styles.keyOn}>
        {state === 'saved'
          ? (isEmail ? t('Saved. Search again to use it.') : t('Key saved. Search again to use it.'))
          : state === 'failed'
            ? (isEmail ? t('The contact email could not be saved.') : t('The key could not be saved.'))
            : ''}
      </span>
    </li>
  );
}

function SaveDataToggle({ enabled: initial }: { enabled: boolean }) {
  const t = useT();
  const helpId = useId();
  const [enabled, setEnabled] = useState(initial);
  const [state, setState] = useState<'idle' | 'saving' | 'saved' | 'failed'>('idle');
  const toggle = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const next = e.target.checked;
    setState('saving');
    try {
      const resp = await coverApi.saveOpenLibrarySaveData(next);
      setEnabled(resp.save_data);
      setState('saved');
    } catch {
      setState('failed');
    }
  };
  return (
    <div className={styles.toggleBlock}>
      <label className={styles.toggle}>
        <input type="checkbox" checked={enabled} disabled={state === 'saving'}
          aria-describedby={helpId} onChange={toggle} />
        <span>{t('Save Open Library data with books')}</span>
      </label>
      <p id={helpId} className={styles.muted}>
        {t("When enabled, metadata searches and applies archive the Open Library edition and MARC records in the book's folder.")}
      </p>
      <span role="status" className={state === 'failed' ? styles.problem : styles.keyOn}>
        {state === 'saved'
          ? (enabled ? t('Saved.') : t('Off.'))
          : state === 'failed'
            ? t('The Open Library setting could not be saved.')
            : ''}
      </span>
    </div>
  );
}
