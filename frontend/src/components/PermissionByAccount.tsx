import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiPost, type AdminUser } from '../lib/api';
import { useT } from '../lib/i18n';
import styles from './PermissionByAccount.module.css';

interface Props {
  users: AdminUser[];
  permissions: { key: string; label: string }[];
  /** What visitors who are not signed in can be allowed. */
  guest: string[];
}

/** One permission and everyone who has it, to change it for many accounts at once. */
export function PermissionByAccount({ users, permissions, guest }: Props) {
  const t = useT();
  const client = useQueryClient();
  // Administrators are chosen one by one, on the account itself.
  const offered = permissions.filter(({ key }) => key !== 'admin');
  const [permission, setPermission] = useState(offered[0].key);
  const save = useMutation({
    mutationFn: (body: { ids: number[]; allowed: boolean }) => apiPost('/api/v1/admin/users/permission', { permission, ...body }),
    onSettled: () => client.invalidateQueries({ queryKey: ['admin-users'] }),
  });
  const shown = users.filter((user) => !user.is_guest || guest.includes(permission));
  const have = shown.filter((user) => user.roles[permission]);
  const everyone = (allowed: boolean) => save.mutate({ ids: shown.filter((user) => user.roles[permission] !== allowed).map(({ id }) => id), allowed });
  return (
    <section className={styles.box}>
      <div className={styles.top}>
        <label>{t('Permission')}{' '}
          <select value={permission} onChange={(event) => { setPermission(event.target.value); save.reset(); }}>
            {offered.map(({ key, label }) => <option key={key} value={key}>{t(label)}</option>)}
          </select>
        </label>
        <button type="button" disabled={save.isPending || have.length === shown.length} onClick={() => everyone(true)}>{t('Allow all of them')}</button>
        <button type="button" disabled={save.isPending || !have.length} onClick={() => everyone(false)}>{t('Allow none')}</button>
      </div>
      <p role="status" className={styles.count}>{t('{count} of {total} accounts have it.', { count: have.length, total: shown.length })}</p>
      {save.isError && <p role="alert" className={styles.failed}>{t('Update failed.')}</p>}
      <ul>{shown.map((user) => (
        <li key={user.id}><label>
          <input type="checkbox" checked={!!user.roles[permission]} disabled={save.isPending}
            onChange={(event) => save.mutate({ ids: [user.id], allowed: event.target.checked })} />
          <span>{user.name}{user.is_guest && <small> {t('Visitors who are not signed in')}</small>}</span>
        </label></li>))}</ul>
    </section>
  );
}
