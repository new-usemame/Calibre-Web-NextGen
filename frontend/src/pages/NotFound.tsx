import { Link } from 'wouter';
import { BASE_PREFIX } from '../lib/api';
import { useT } from '../lib/i18n';
import { classicFallbackPath } from '../lib/classicFallback';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';

/** Graceful in-SPA 404. Reached when no route matches (e.g. an old bookmark or a
 *  not-yet-built page) — shows a clear message + a way home instead of a blank
 *  content area. Also links to the legacy UI in case the path exists there. */
export function NotFound() {
  const t = useT();
  // The path after the <prefix>/app base, so the legacy-UI suggestion points at
  // the equivalent classic route the user may have been looking for. Keep the
  // reverse-proxy mount prefix so the classic link stays under the same subpath.
  // Plain string slice (not a RegExp) so a dotted prefix like /app.v2 is matched
  // literally rather than as a wildcard.
  const legacyPath = classicFallbackPath(window.location.pathname, BASE_PREFIX);
  return (
    <PageLayout width="text" icon={PAGE_ICONS.notFound}
      title={legacyPath ? t("This page doesn't exist here.") : t('This page is not available to this account.')}>
      {legacyPath && <p style={{ color: 'var(--text-muted)' }}>
        {t('It may have moved, or it might still live in the classic interface.')}
      </p>}
      <div style={{ display: 'flex', gap: 12, marginTop: 20, flexWrap: 'wrap' }}>
        <Link href="/" style={{ color: 'var(--accent)', fontWeight: 600 }}>{t('Go to your library')}</Link>
        {legacyPath && <a href={legacyPath} style={{ color: 'var(--text-muted)' }}>{t('Open the classic interface')}</a>}
      </div>
    </PageLayout>
  );
}

/** Find books for an account that can't use it: how to get it, instead of "no such page". */
export function FindBooksOff({ admin }: { admin: boolean }) {
  const t = useT();
  return (
    <PageLayout width="text" icon={PAGE_ICONS.findBooks} title={t('Find books')}>
      <p style={{ color: 'var(--text-muted)' }}>
        {admin
          ? t('Search free catalogs or your own indexers from here, and add what you find to the library. Your account has no access yet. You turn it on under Book sources.')
          : t('Your account cannot use this yet. Ask your administrator for access.')}
      </p>
      <div style={{ display: 'flex', gap: 12, marginTop: 20, flexWrap: 'wrap' }}>
        {admin && <Link href="/admin/acquisition" style={{ color: 'var(--accent)', fontWeight: 600 }}>{t('Set up Book sources')}</Link>}
        <Link href="/" style={{ color: 'var(--accent)', fontWeight: 600 }}>{t('Go to your library')}</Link>
      </div>
    </PageLayout>
  );
}
