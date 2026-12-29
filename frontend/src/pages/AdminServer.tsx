import { Settings } from 'lucide-react';
import { Link } from 'wouter';
import { ServerSettings } from '../components/ServerSettings';
import { useT } from '../lib/i18n';
import { SPA_ROUTES } from '../lib/routes';

/** What the classic "Basic Configuration" holds (cps/api/admin_server.py). */
export function AdminServer() {
  const t = useT();
  return <ServerSettings address="/api/v1/admin/server" title={t('Basic settings')} icon={Settings} hint={<>
    {t('Sign-in methods, HTTPS and proxies are under')} <Link href="/admin#security-settings">{t('Security')}</Link>.
    {' '}{t('Language, lists and tags for uploads are under')} <Link href={SPA_ROUTES.adminLibrary}>{t('Library and display')}</Link>.
  </>} />;
}
