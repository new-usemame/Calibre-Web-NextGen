import { BookOpen, Users, Layers, Tag } from 'lucide-react';
import { useAbout } from '../lib/queries';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { useT } from '../lib/i18n';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './About.module.css';

export function About() {
  const { data, isLoading, error } = useAbout();
  const t = useT();

  const layout = { width: 'text', title: t('About'), icon: PAGE_ICONS.about } as const;
  if (isLoading) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  if (error || !data) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={error instanceof Error ? error.message : t('Could not load stats.')} />
      </PageLayout>
    );
  }

  // Versions are admin-only and the server enforces that (#1287) -- it sends an
  // empty map to everyone else. Deriving the section from the payload keeps one
  // source of truth for the rule, so the UI cannot disagree with the API.
  const versions = Object.entries(data.versions ?? {});

  const stats = [
    { label: t('Books'), value: data.counts.books, icon: BookOpen },
    { label: t('Authors'), value: data.counts.authors, icon: Users },
    { label: t('Series'), value: data.counts.series, icon: Layers },
    { label: t('Tags'), value: data.counts.categories, icon: Tag },
  ];

  return (
    <PageLayout {...layout}>
      <div className={styles.statGrid}>
        {stats.map(({ label, value, icon: Icon }) => (
          <div key={label} className={styles.statCard}>
            <Icon size={20} className={styles.statIcon} />
            <span className={styles.statValue}>{value.toLocaleString()}</span>
            <span className={styles.statLabel}>{label}</span>
          </div>
        ))}
      </div>

      {versions.length > 0 && (
        <>
          <h2 className={styles.subTitle}>{t('Versions')}</h2>
          <dl className={styles.versions}>
            {versions.map(([name, ver]) => (
              <div key={name} className={styles.verRow}>
                <dt className={styles.verName}>{name}</dt>
                <dd className={styles.verVal}>{ver}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </PageLayout>
  );
}
