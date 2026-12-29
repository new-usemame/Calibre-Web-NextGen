import { SlidersHorizontal } from 'lucide-react';
import { ServerSettings } from '../components/ServerSettings';
import { useT } from '../lib/i18n';

/** What the classic "UI Configuration" holds (cps/api/admin_display.py). */
export function AdminLibrary() {
  const t = useT();
  return <ServerSettings address="/api/v1/admin/display" title={t('Library and display')} icon={SlidersHorizontal}
    hint={t('How lists and book pages look for everyone, and what new accounts start with.')} />;
}
