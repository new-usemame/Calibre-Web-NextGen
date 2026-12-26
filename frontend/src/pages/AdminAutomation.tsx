import { Link } from 'wouter';
import { ServerSettings } from '../components/ServerSettings';
import { useT } from '../lib/i18n';
import { PAGE_ICONS } from '../lib/pageIcons';

/** What the classic "CWA Settings" and "Scheduled Tasks" hold (cps/api/admin_automation.py). */
export function AdminAutomation() {
  const t = useT();
  return <ServerSettings address="/api/v1/admin/automation" title={t('Import and automation')} icon={PAGE_ICONS.automation}
    hint={<>
      {t('What happens to new books, and what the server does by itself.')}
      {' '}{t('Folder names as tags are under')} <Link href="/admin#ingest-folder-labels">{t('Ingest folder labels')}</Link>.
    </>}
    resetQuestion={t('Put every setting on this page back to its default? Your current settings are lost.')} />;
}
