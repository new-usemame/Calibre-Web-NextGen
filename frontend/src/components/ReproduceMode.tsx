import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Play, Square } from 'lucide-react';
import { apiPost, ApiError } from '../lib/api';
import { useI18n, useT } from '../lib/i18n';
import { REPRODUCE_ADDRESS, REPRODUCE_KEY, useReproduceMode, type ReproduceStatus } from '../lib/useReproduceMode';
import { Button } from './Button';
import styles from '../pages/AdminTools.module.css';

/** The Tools row for DEBUG logging that ends by itself. */
export function ReproduceMode() {
  const t = useT();
  const { locale } = useI18n();
  const client = useQueryClient();
  const data = useReproduceMode();
  const change = useMutation({
    mutationFn: (on: boolean) => apiPost<ReproduceStatus>(REPRODUCE_ADDRESS, { on }),
    onSuccess: (status) => client.setQueryData(REPRODUCE_KEY, status),
  });
  if (!data) return null;

  return (
    <article className={styles.tool} aria-labelledby="tool-reproduce">
      <div className={styles.what}>
        <h3 id="tool-reproduce">{t('Reproduce mode')}</h3>
        <p role="status">
          {data.active && data.ends_at_utc
            ? t('Reproduce mode is on: logging at DEBUG until {time}.', {
              time: new Date(data.ends_at_utc).toLocaleTimeString(locale, { timeStyle: 'short' }),
            })
            : data.available
              ? t('Logs at DEBUG for {minutes} minutes, then goes back to your log level. Repeat the problem, then get the support pack.', { minutes: data.minutes })
              : t('The log level is already DEBUG.')}
        </p>
      </div>
      <Button variant="ghost" size="sm" disabled={change.isPending || !(data.active || data.available)}
        onClick={() => change.mutate(!data.active)}>
        {data.active
          ? <><Square size={14} aria-hidden="true" focusable={false} /> {t('Stop')}</>
          : <><Play size={14} aria-hidden="true" focusable={false} /> {t('Start')}</>}
      </Button>
      {change.error && <p role="alert" className={styles.bad}>
        {change.error instanceof ApiError ? change.error.message : t('That did not work. Check the log.')}
      </p>}
    </article>
  );
}
