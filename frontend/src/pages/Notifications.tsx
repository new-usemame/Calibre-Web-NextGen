import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, Send } from 'lucide-react';
import { Button } from '../components/Button';
import { EmptyState } from '../components/EmptyState';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { useAnnouncer } from '../lib/a11y/announcer';
import { ApiError, apiDelete, apiGet, apiPost, BASE_PREFIX } from '../lib/api';
import { formatDateTime, NUMERIC_DATE_TIME } from '../lib/dateFormat';
import { useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';
import { useMe } from '../lib/queries';
import styles from './Notifications.module.css';

type Kind = 'ntfy' | 'json';
interface Address {
  id: number; managed: boolean; kind: Kind; url: string; token_saved: boolean; events: string[]; enabled: boolean;
  last_at: string | null; last_error: string | null;
}
interface Listing { items: Address[]; events: string[]; server_events: string[] }
interface Draft { id: number | null; kind: Kind; url: string; token: string; tokenSaved: boolean; events: string[] }

const KEY = ['notifications'] as const;
const PATH = '/api/v1/notifications';
type T = ReturnType<typeof useT>;

function eventLabel(t: T, name: string) {
  switch (name) {
    case 'started': return t('I start a book');
    case 'finished': return t('I finish a book');
    case 'rated': return t('I rate a book');
    case 'shelf_added': return t('A book is added to one of my shelves');
    case 'request_arrived': return t('A book I asked for arrives');
    case 'book_added': return t('A book is added to the library');
    case 'import_failed': return t("A file can't be imported");
    case 'request_waiting': return t('A request needs approval');
    default: return name;
  }
}

function problem(t: T, code: string) {
  switch (code) {
    case 'timeout': return t("It didn't answer in time.");
    case 'unreachable': return t("The library's server can't reach it. Check the address.");
    case 'certificate': return t('Its certificate is not trusted.');
    case 'redirect': return t('It points to another address. Enter that one instead.');
    case 'http_401': case 'http_403': return t('It refused the message. Check the access token.');
    case 'http_404': return t('Nothing is there. Check the address.');
    default: return t('It answered with error {code}.', { code: code.replace('http_', '') });
  }
}

/** A topic is public to whoever knows its name, so the suggestion can't be guessed. */
function suggestedTopic() {
  const letters = 'abcdefghjkmnpqrstuvwxyz23456789';
  return `https://ntfy.sh/books-${[...crypto.getRandomValues(new Uint8Array(12))].map((n) => letters[n % letters.length]).join('')}`;
}

export function Notifications() {
  const t = useT();
  const announce = useAnnouncer();
  const client = useQueryClient();
  const me = useMe().data;
  const heading = useRef<HTMLHeadingElement>(null);
  const list = useQuery({ queryKey: KEY, queryFn: () => apiGet<Listing>(PATH), retry: false });
  const [draft, setDraft] = useState<Draft | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string; id?: number } | null>(null);
  const say = (ok: boolean, text: string, id?: number) => { setMessage({ ok, text, id }); announce(text, { assertive: !ok }); };
  const failed = (error: unknown) => say(false, error instanceof ApiError ? error.message : t('Could not save.'));
  const refresh = () => client.invalidateQueries({ queryKey: KEY });
  const open = (next: Draft) => { setMessage(null); setDraft(next); requestAnimationFrame(() => heading.current?.focus()); };

  const test = useMutation({
    mutationFn: (id: number) => apiPost<Address>(`${PATH}/${id}/test`, {}),
    onSuccess: (row) => {
      say(!row.last_error, row.last_error ? problem(t, row.last_error) : t('Test sent. It should be there now.'), row.id);
      void refresh();
    },
    onError: failed,
  });
  const save = useMutation({
    mutationFn: (value: Draft) => apiPost<Address>(value.id ? `${PATH}/${value.id}` : PATH, {
      kind: value.kind, url: value.url, events: value.events, link_base: window.location.origin + BASE_PREFIX,
      ...(value.token || !value.tokenSaved ? { token: value.token } : {}),
    }),
    // A saved address is tried at once: that is the only way to know it works.
    onSuccess: (row) => { setDraft(null); void refresh(); test.mutate(row.id); },
    onError: failed,
  });
  const toggle = useMutation({
    mutationFn: (row: Address) => apiPost<Address>(`${PATH}/${row.id}`, { enabled: !row.enabled }),
    onSuccess: () => { setMessage(null); void refresh(); },
    onError: failed,
  });
  const remove = useMutation({
    mutationFn: (id: number) => apiDelete(`${PATH}/${id}`),
    onSuccess: () => { setDraft(null); say(true, t('Removed.')); void refresh(); document.getElementById('main')?.focus(); },
    onError: failed,
  });

  const items = list.data?.items ?? [];
  const events = (list.data?.events ?? []).filter((name) => name !== 'request_arrived' || me?.acquisition_access);
  const serverEvents = list.data?.server_events ?? [];
  const blank = (): Draft => ({
    id: null, kind: 'ntfy', url: suggestedTopic(), token: '', tokenSaved: false,
    events: serverEvents.length ? ['book_added', 'import_failed'] : ['finished'],
  });
  const tick = (name: string, on: boolean) => setDraft((value) => value && ({
    ...value, events: on ? [...value.events, name] : value.events.filter((other) => other !== name),
  }));
  const choices = (names: string[]) => names.map((name) => (
    <label key={name} className={styles.choice}>
      <input type="checkbox" checked={!!draft?.events.includes(name)} onChange={(event) => tick(name, event.target.checked)} />
      <span>{eventLabel(t, name)}</span>
    </label>
  ));
  const chooseKind = (kind: Kind) => setDraft((value) => {
    if (!value || value.kind === kind) return value;
    // Only a suggestion is replaced, never something typed.
    const suggested = value.url === '' || value.url.startsWith('https://ntfy.sh/books-');
    return { ...value, kind, url: suggested ? (kind === 'ntfy' ? suggestedTopic() : '') : value.url };
  });
  const result = (id?: number) => message && message.id === id && (
    <p className={message.ok ? styles.ok : styles.bad}>{message.text}</p>
  );

  return (
    <PageLayout width="text" title={t('Notifications')} icon={PAGE_ICONS.notifications}
      back={{ href: '/account', label: t('Account') }}
      hint={t('Hear from your library when something happens, on your phone or in another program.')}
      actions={list.data && !draft && items.length > 0 && (
        <Button type="button" onClick={() => open(blank())}><Plus size={16} aria-hidden="true" focusable={false} /> {t('Add')}</Button>
      )}>
      {list.isPending && <SpinnerCentered />}
      {list.isError && (list.error instanceof ApiError && list.error.status === 403
        ? <EmptyState message={list.error.message} />
        : <SectionError message={t('Could not load your notifications.')} onRetry={() => void list.refetch()} />)}

      {draft && (
        <form className={styles.form} onSubmit={(event) => { event.preventDefault(); if (!save.isPending) save.mutate(draft); }}>
          <h2 ref={heading} tabIndex={-1} className={styles.heading}>{draft.id ? t('Change') : t('Add')}</h2>
          <fieldset className={styles.group}>
            <legend>{t('Send it to')}</legend>
            <label className={styles.choice}>
              <input type="radio" name="kind" checked={draft.kind === 'ntfy'} onChange={() => chooseKind('ntfy')} />
              <span><strong>{t('A phone or computer, with ntfy')}</strong>
                <small>{t('ntfy is a free app. Subscribe in it to the address below, and messages show up there.')}</small></span>
            </label>
            <label className={styles.choice}>
              <input type="radio" name="kind" checked={draft.kind === 'json'} onChange={() => chooseKind('json')} />
              <span><strong>{t('Discord or another program')}</strong>
                <small>{t('A Discord webhook gets a readable message. Anything else gets the details as JSON, one call for each book.')}</small></span>
            </label>
          </fieldset>
          <label className={styles.field}>
            <span>{t('Address')}</span>
            <input type="text" inputMode="url" autoCapitalize="none" autoCorrect="off" spellCheck={false} required
              value={draft.url} onChange={(event) => setDraft({ ...draft, url: event.target.value })} />
          </label>
          {draft.kind === 'ntfy' && draft.url.includes('//ntfy.sh/') && (
            <p className={styles.note}>{t('Anyone who knows this address can read along, so keep it hard to guess.')}</p>
          )}
          <label className={styles.field}>
            <span>{t('Access token (only if it needs one)')}</span>
            <input type="password" autoComplete="off" value={draft.token}
              placeholder={draft.tokenSaved ? t('Saved. Type a new one to replace it.') : undefined}
              onChange={(event) => setDraft({ ...draft, token: event.target.value })} />
          </label>
          <fieldset className={styles.group}><legend>{t('Tell me when')}</legend>{choices(events)}</fieldset>
          {serverEvents.length > 0 && (
            <fieldset className={styles.group}><legend>{t('For the whole server')}</legend>{choices(serverEvents)}</fieldset>
          )}
          {result()}
          <div className={styles.actions}>
            <Button type="submit" disabled={save.isPending || !draft.events.length}>{t('Save and send a test')}</Button>
            <Button type="button" variant="ghost" onClick={() => { setDraft(null); setMessage(null); }}>{t('Cancel')}</Button>
            {draft.id && <Button type="button" variant="danger" className={styles.last} disabled={remove.isPending}
              onClick={() => remove.mutate(draft.id as number)}>{t('Remove')}</Button>}
          </div>
        </form>
      )}

      {!draft && result()}
      {!draft && list.data && items.length === 0 && (
        <EmptyState icon={PAGE_ICONS.notifications} message={t('Nothing set up yet.')}>
          <Button type="button" onClick={() => open(blank())}>{t('Set up notifications')}</Button>
        </EmptyState>
      )}
      {!draft && items.length > 0 && (
        <ul className={styles.list}>
          {items.map((row) => (
            <li key={row.id} className={styles.row}>
              <div className={styles.what}>
                <strong className={styles.address}>{row.url.replace(/^https?:\/\//, '')}</strong>
                <span className={styles.meta}>{row.events.map((name) => eventLabel(t, name)).join(' · ')}</span>
                {message?.id === row.id ? result(row.id) : row.last_error
                  ? <p className={styles.bad}>{problem(t, row.last_error)}</p>
                  : row.last_at && <span className={styles.meta}>{t('Last sent {when}', { when: formatDateTime(row.last_at, NUMERIC_DATE_TIME) })}</span>}
              </div>
              <div className={styles.actions}>
                <label className={styles.switch}>
                  <input type="checkbox" checked={row.enabled} disabled={row.managed || toggle.isPending} onChange={() => toggle.mutate(row)}
                    aria-label={t('Send to {address}', { address: row.url })} />
                  <span>{row.enabled ? t('On') : t('Off')}</span>
                </label>
                <Button type="button" variant="ghost" size="sm" disabled={test.isPending} onClick={() => test.mutate(row.id)}>
                  <Send size={14} aria-hidden="true" focusable={false} /> {t('Send a test')}</Button>
                {row.managed ? <span className={styles.meta}>{t('Set in the config file')}</span> :
                  <Button type="button" variant="ghost" size="sm" onClick={() => open({
                    id: row.id, kind: row.kind, url: row.url, token: '', tokenSaved: row.token_saved, events: row.events,
                  })}>{t('Change')}</Button>}
              </div>
            </li>
          ))}
        </ul>
      )}
    </PageLayout>
  );
}
