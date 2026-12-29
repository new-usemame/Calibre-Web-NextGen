import { ServerSettings } from '../components/ServerSettings';
import { PAGE_ICONS } from '../lib/pageIcons';
import { passwordRequirementsText } from '../lib/passwordPolicy';
import { useAccount, useAdminUsers } from '../lib/queries';
import { useT } from '../lib/i18n';

/** One account's settings, for an administrator (cps/api/admin_user.py). */
export function AdminUser({ userId }: { userId: number }) {
  const t = useT();
  const user = useAdminUsers().data?.items.find((item) => item.id === userId);
  const rules = passwordRequirementsText(useAccount().data?.password_policy, t);
  return <ServerSettings address={`/api/v1/admin/users/${userId}/settings`} title={user?.name ?? t('Account')}
    icon={PAGE_ICONS.adminUsers} hint={user?.is_guest
      ? t('What visitors who are not signed in can see.')
      : t('Permissions and My Library are on the list of accounts.')}
    help={rules ? { password: rules } : undefined} />;
}
