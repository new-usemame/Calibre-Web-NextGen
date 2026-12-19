import { useState } from 'react';
import { BookMarked, Check, Trash2 } from 'lucide-react';
import { Button } from './Button';
import { PasswordInput } from './PasswordInput';
import { ApiError } from '../lib/api';
import type { Account } from '../lib/api';
import { useUpdateHardcoverKey } from '../lib/queries';
import { useT } from '../lib/i18n';
import styles from '../pages/Account.module.css';

/** The reader's own Hardcover API key. The server never sends it back. */
export function HardcoverKeyCard({ state }: { state: NonNullable<Account['hardcover']> }) {
  const t = useT();
  const update = useUpdateHardcoverKey();
  const [key, setKey] = useState('');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const save = (value: string) => {
    setMsg(null);
    update.mutate(value, {
      onSuccess: (result) => {
        setKey('');
        setMsg({
          ok: true,
          text: !result.key_saved ? t('Hardcover key removed.')
            : result.checked ? t('Saved. Hardcover accepted the key.')
              : t('Saved, but Hardcover could not be reached to check the key.'),
        });
      },
      onError: (error) => setMsg({
        ok: false,
        text: error instanceof ApiError && error.detail?.code === 'key_rejected'
          ? t('Hardcover did not accept this key. It may have expired. Copy a new one from your Hardcover account.')
          : t('Could not save the Hardcover key.'),
      }),
    });
  };

  return (
    <form className={styles.card} aria-labelledby="account-hardcover-title"
      onSubmit={(event) => { event.preventDefault(); if (key.trim()) save(key); }}>
      <h2 id="account-hardcover-title" className={styles.cardTitle}>
        <BookMarked size={16} aria-hidden="true" focusable={false} /> Hardcover
      </h2>
      <p className={styles.hint}>
        {state.sends_progress
          ? t('With your own API key, your reading progress goes to your Hardcover account, and you can look up books there.')
          : t('With your own API key, you can look up books on Hardcover. Sending reading progress is turned off on this server.')}{' '}
        <a href="https://hardcover.app/account/api" target="_blank" rel="noopener noreferrer" className={styles.hintLink}>{t('Get your key')}</a>
      </p>
      <div className={styles.field}>
        <label className={styles.label} htmlFor="acc-hardcover">
          {state.key_saved ? t('Replace the saved key') : t('Hardcover API key')}
        </label>
        <PasswordInput id="acc-hardcover" autoComplete="off" className={styles.input}
          value={key} onChange={(event) => setKey(event.target.value)}
          aria-invalid={msg && !msg.ok ? true : undefined}
          aria-describedby={msg && !msg.ok ? 'acc-hardcover-msg' : undefined} />
      </div>
      <div className={`${styles.actions} ${styles.actionsWrap}`}>
        <Button type="submit" variant="ghost" disabled={update.isPending || !key.trim()}>
          <Check size={15} aria-hidden="true" focusable={false} /> {t('Save key')}
        </Button>
        {state.key_saved && (
          <Button type="button" variant="ghost" disabled={update.isPending}
            onClick={() => { if (window.confirm(t('Remove your Hardcover key?'))) save(''); }}>
            <Trash2 size={15} aria-hidden="true" focusable={false} /> {t('Remove key')}
          </Button>
        )}
        <span id="acc-hardcover-msg" role="status"
          className={msg ? (msg.ok ? styles.msgOk : styles.msgErr) : undefined}>{msg?.text}</span>
      </div>
    </form>
  );
}
