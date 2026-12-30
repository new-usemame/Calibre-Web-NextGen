import { useId, useState } from 'react';
import { KeyRound, Copy, Pencil, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiDelete, apiGet, apiPost } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { copyText } from '../lib/clipboard';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import styles from './ServiceTokensAdmin.module.css';
import { formatDateTime, NUMERIC_DATE_TIME } from '../lib/dateFormat';

// #548: scoped API tokens for services such as an invitation manager. The
// server decides what a token can reach (cps/services/service_tokens.py); this
// panel only makes, lists, changes and revokes them. A token's secret is in the
// create response and nowhere else, so it lives in component state until
// dismissed. #3350: an admin can let a token manage accounts with these roles.

interface ServiceToken {
  id: number;
  label: string;
  scopes: string[];
  managed_roles: string[];
  created_at: string | null;
  last_used_at: string | null;
}

interface ServiceTokenList {
  items: ServiceToken[];
  scopes: { name: string; description: string }[];
  manageable_roles: string[];
}

const QUERY_KEY = ['admin-service-tokens'] as const;

function formatStamp(value: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : formatDateTime(date, NUMERIC_DATE_TIME);
}

function roleLabel(t: ReturnType<typeof useT>, role: string): string {
  if (role === 'upload') return t('Upload books');
  if (role === 'edit') return t('Edit metadata');
  if (role === 'delete_books') return t('Delete books');
  return role;
}

function RolePicker({ roles, value, onChange }: {
  roles: string[];
  value: string[];
  onChange: (next: string[]) => void;
}) {
  const t = useT();
  const warningId = useId();
  return (
    <fieldset className={styles.roles} aria-describedby={warningId}>
      <legend>{t('Also manage accounts that can:')}</legend>
      {roles.map((role) => (
        <label key={role} className={styles.role}>
          <input type="checkbox" checked={value.includes(role)}
            onChange={(e) => onChange(e.target.checked
              ? [...value, role] : value.filter((r) => r !== role))} />
          <span>{roleLabel(t, role)}</span>
        </label>
      ))}
      <p id={warningId} className={styles.warning}>
        {t('Whoever holds this token can sign in as any account it manages. With “Delete books” ticked, a leaked token can delete books.')}
      </p>
    </fieldset>
  );
}

export function ServiceTokensAdmin() {
  const t = useT();
  const announce = useAnnouncer();
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery<ServiceTokenList>({
    queryKey: QUERY_KEY,
    queryFn: () => apiGet<ServiceTokenList>('/api/v1/admin/service-tokens'),
  });
  const [label, setLabel] = useState('');
  const [newRoles, setNewRoles] = useState<string[]>([]);
  const [editing, setEditing] = useState<{ id: number; roles: string[] } | null>(null);
  const [created, setCreated] = useState<{ id: number; label: string; token: string } | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  const report = (text: string, isError: boolean) => {
    setMessage({ text, error: isError });
    announce(text, { assertive: isError });
  };
  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY });

  const create = useMutation({
    mutationFn: (body: { label: string; managed_roles: string[] }) =>
      apiPost<ServiceToken & { token: string }>('/api/v1/admin/service-tokens', body),
    onSuccess: (row) => {
      setCreated({ id: row.id, label: row.label, token: row.token });
      setLabel('');
      setNewRoles([]);
      report(t('Token created. Copy it now: it won’t be shown again.'), false);
      void refresh();
    },
    onError: (err) => report(err instanceof ApiError ? err.message : t('Could not create the token.'), true),
  });

  const update = useMutation({
    mutationFn: ({ id, roles }: { id: number; roles: string[] }) =>
      apiPost<ServiceToken>(`/api/v1/admin/service-tokens/${id}`, { managed_roles: roles }),
    onSuccess: () => {
      setEditing(null);
      report(t('Token updated.'), false);
      void refresh();
    },
    onError: (err) => report(err instanceof ApiError ? err.message : t('Could not update the token.'), true),
  });

  const revoke = useMutation({
    mutationFn: (id: number) => apiDelete(`/api/v1/admin/service-tokens/${id}`),
    onSuccess: (_result, id) => {
      // Keep a new token on screen when a different one is revoked: replacing a
      // token means making the new one first, and its secret is shown only here.
      setCreated((current) => (current?.id === id ? null : current));
      report(t('Token revoked.'), false);
      void refresh();
    },
    onError: (err) => report(err instanceof ApiError ? err.message : t('Could not revoke the token.'), true),
  });

  const onCopy = async (token: string) => {
    try {
      await copyText(token);
      report(t('Copied to clipboard.'), false);
    } catch {
      report(t('Could not copy. Select the token and copy it manually.'), true);
    }
  };

  const onCreate = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = label.trim();
    if (!trimmed || create.isPending) return;
    setMessage(null);
    create.mutate({ label: trimmed, managed_roles: newRoles });
  };

  const scopeText = (name: string) =>
    data?.scopes.find((s) => s.name === name)?.description ?? name;

  return (
    <section className={styles.section} aria-labelledby="service-tokens-title">
      <h2 id="service-tokens-title" className={styles.heading}>
        <KeyRound size={16} aria-hidden="true" focusable={false} /> {t('Service tokens')}
      </h2>
      <p className={styles.hint}>
        {t('Let an invitation service such as Wizarr create and manage reader accounts for you. A token can only list, create, update, delete and reset passwords of reader accounts. It can’t see or change the Guest account or anyone who can administer the server, and can’t use any other part of the app. Accounts that can upload, edit or delete books are off limits too, unless you allow them for that token.')}
      </p>

      {created && (
        <div className={styles.tokenBox} role="status">
          <p>{t('New token for “{label}”. Copy it now: it won’t be shown again.', { label: created.label })}</p>
          <div className={styles.tokenRow}>
            <code className={styles.token}>{created.token}</code>
            <Button type="button" variant="ghost"
              onClick={() => void onCopy(created.token)}>
              <Copy size={14} aria-hidden="true" focusable={false} /> {t('Copy')}
            </Button>
          </div>
          <p className={styles.hint}>{t('The service sends it as: Authorization: Bearer <token>')}</p>
        </div>
      )}

      {isLoading && <p className={styles.hint}>{t('Loading…')}</p>}
      {error && <p className={styles.error}>{error instanceof Error ? error.message : t('Could not load service tokens.')}</p>}
      {data && data.items.length === 0 && <p className={styles.hint}>{t('No service tokens yet.')}</p>}
      {data && data.items.length > 0 && (
        <ul className={styles.list}>
          {data.items.map((row) => (
            <li key={row.id} className={styles.row}>
              <div className={styles.name}>
                <strong>{row.label}</strong>
                <span className={styles.meta}>{row.scopes.map(scopeText).join('; ')}</span>
                {row.managed_roles.length > 0 && (
                  <span className={styles.meta}>
                    {t('Also manages accounts that can: {roles}', {
                      roles: row.managed_roles.map((role) => roleLabel(t, role)).join(', '),
                    })}
                  </span>
                )}
                <span className={styles.meta}>
                  {t('Created {when}', { when: formatStamp(row.created_at) })}
                  {' · '}
                  {row.last_used_at
                    ? t('Last used {when}', { when: formatStamp(row.last_used_at) })
                    : t('Never used')}
                </span>
              </div>
              <Button type="button" variant="ghost"
                aria-expanded={editing?.id === row.id}
                aria-label={t('Change roles for {label}', { label: row.label })}
                onClick={() => {
                  setMessage(null);
                  setEditing(editing?.id === row.id ? null : { id: row.id, roles: row.managed_roles });
                }}>
                <Pencil size={14} aria-hidden="true" focusable={false} /> {t('Change roles')}
              </Button>
              <Button type="button" variant="ghost"
                disabled={revoke.isPending}
                aria-label={t('Revoke {label}', { label: row.label })}
                onClick={() => {
                  if (revoke.isPending) return;
                  if (!window.confirm(t('Revoke the token “{label}”? The service using it loses access immediately, and the token can’t be recovered.', { label: row.label }))) return;
                  revoke.mutate(row.id);
                }}>
                <Trash2 size={14} aria-hidden="true" focusable={false} /> {t('Revoke')}
              </Button>
              {editing?.id === row.id && (
                <form className={styles.edit}
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!update.isPending) update.mutate(editing);
                  }}>
                  <RolePicker roles={data.manageable_roles} value={editing.roles}
                    onChange={(roles) => setEditing({ id: row.id, roles })} />
                  <div className={styles.actions}>
                    <Button type="submit" disabled={update.isPending}>{t('Save')}</Button>
                    <Button type="button" variant="ghost" onClick={() => setEditing(null)}>{t('Cancel')}</Button>
                  </div>
                </form>
              )}
            </li>
          ))}
        </ul>
      )}

      <form className={styles.form} onSubmit={onCreate}>
        <label className={styles.field}>
          <span>{t('Token label')}</span>
          <input type="text" value={label} maxLength={64}
            onChange={(e) => setLabel(e.target.value)}
            placeholder={t('e.g. Wizarr')} />
        </label>
        {data && <RolePicker roles={data.manageable_roles} value={newRoles} onChange={setNewRoles} />}
        <Button type="submit" disabled={create.isPending || !label.trim()}>
          <KeyRound size={15} aria-hidden="true" focusable={false} /> {t('Create token')}
        </Button>
      </form>
      {message && (
        <p className={`${styles.message} ${message.error ? styles.error : ''}`}>{message.text}</p>
      )}
    </section>
  );
}
