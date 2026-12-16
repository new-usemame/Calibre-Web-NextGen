import { useState } from 'react';
import { KeyRound, Copy, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, apiDelete, apiGet, apiPost } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { copyText } from '../lib/clipboard';
import { useT } from '../lib/i18n';
import { Button } from './Button';
import styles from './ServiceTokensAdmin.module.css';

// #548: scoped API tokens for services such as an invitation manager. The
// server decides what a token can reach (cps/services/service_tokens.py); this
// panel only makes, lists and revokes them. A token's secret is in the create
// response and nowhere else, so it lives in component state until dismissed.

interface ServiceToken {
  id: number;
  label: string;
  scopes: string[];
  created_at: string | null;
  last_used_at: string | null;
}

interface ServiceTokenList {
  items: ServiceToken[];
  scopes: { name: string; description: string }[];
}

const QUERY_KEY = ['admin-service-tokens'] as const;

function formatStamp(value: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString();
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
  const [created, setCreated] = useState<{ id: number; label: string; token: string } | null>(null);
  const [message, setMessage] = useState<{ text: string; error: boolean } | null>(null);

  const report = (text: string, isError: boolean) => {
    setMessage({ text, error: isError });
    announce(text, { assertive: isError });
  };
  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY });

  const create = useMutation({
    mutationFn: (newLabel: string) =>
      apiPost<ServiceToken & { token: string }>('/api/v1/admin/service-tokens', { label: newLabel }),
    onSuccess: (row) => {
      setCreated({ id: row.id, label: row.label, token: row.token });
      setLabel('');
      report(t('Token created. Copy it now: it won’t be shown again.'), false);
      void refresh();
    },
    onError: (err) => report(err instanceof ApiError ? err.message : t('Could not create the token.'), true),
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
    create.mutate(trimmed);
  };

  const scopeText = (name: string) =>
    data?.scopes.find((s) => s.name === name)?.description ?? name;

  return (
    <section className={styles.section} aria-labelledby="service-tokens-title">
      <h2 id="service-tokens-title" className={styles.heading}>
        <KeyRound size={16} aria-hidden="true" focusable={false} /> {t('Service tokens')}
      </h2>
      <p className={styles.hint}>
        {t('Let an invitation service such as Wizarr create and manage reader accounts for you. A token can only list, create, update, delete and reset passwords of reader accounts. It can’t see or change the Guest account or anyone who can administer the server or upload, edit or delete books, can’t grant those rights, and can’t use any other part of the app.')}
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
                <span className={styles.meta}>
                  {t('Created {when}', { when: formatStamp(row.created_at) })}
                  {' · '}
                  {row.last_used_at
                    ? t('Last used {when}', { when: formatStamp(row.last_used_at) })
                    : t('Never used')}
                </span>
              </div>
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
