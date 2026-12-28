import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleAlert, Play, Square } from 'lucide-react';
import { apiGet, apiPost, ApiError } from '../lib/api';
import { useI18n, useT } from '../lib/i18n';
import { Button } from './Button';
import styles from './ReproduceMode.module.css';

interface Status { active: boolean; available: boolean; minutes: number; ends_at_utc: string | null }

const ADDRESS = '/api/v1/admin/reproduce';

/** DEBUG logging that ends by itself (cps/logger.py). With `onlyWhenActive` it is
 *  a notice with a Stop button, for pages that are not about reporting faults. */
export function ReproduceMode({ onlyWhenActive = false }: { onlyWhenActive?: boolean }) {
  const t = useT();
  const { locale } = useI18n();
  const client = useQueryClient();
  const { data } = useQuery({
    queryKey: ['reproduce-mode'], queryFn: () => apiGet<Status>(ADDRESS), staleTime: 0,
    refetchInterval: (query) => (query.state.data?.active ? 10_000 : false),
  });
  const change = useMutation({
    mutationFn: (on: boolean) => apiPost<Status>(ADDRESS, { on }),
    onSuccess: (status) => client.setQueryData(['reproduce-mode'], status),
  });
  if (!data || (!data.active && (onlyWhenActive || !data.available))) return null;

  return (
    <div className={styles.box}>
      {data.active && data.ends_at_utc
        ? <p role="status" className={styles.on}>
          <CircleAlert size={16} aria-hidden="true" focusable={false} />
          {t('Reproduce mode is on: logging at DEBUG until {time}.', {
            time: new Date(data.ends_at_utc).toLocaleTimeString(locale, { timeStyle: 'short' }),
          })}
        </p>
        : <p>{t('Logs at DEBUG for {minutes} minutes, then goes back to your log level. Repeat the problem, then get the support pack.', { minutes: data.minutes })}</p>}
      <Button variant="ghost" size="sm" disabled={change.isPending} onClick={() => change.mutate(!data.active)}>
        {data.active
          ? <><Square size={14} aria-hidden="true" focusable={false} /> {t('Stop reproduce mode')}</>
          : <><Play size={14} aria-hidden="true" focusable={false} /> {t('Start reproduce mode')}</>}
      </Button>
      {change.error && <p role="alert" className={styles.bad}>
        {change.error instanceof ApiError ? change.error.message : t('That did not work. Check the log.')}
      </p>}
    </div>
  );
}
