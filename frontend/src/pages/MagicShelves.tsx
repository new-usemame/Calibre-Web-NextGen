import { useState } from 'react';
import { Link } from 'wouter';
import { ArrowDownAZ, GripVertical, Plus, Settings, Eye, EyeOff, Globe, Lock } from 'lucide-react';
import { useMagicShelves, useMagicShelfVisibility, useMe, useReorderMagicShelves } from '../lib/queries';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { useT } from '../lib/i18n';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useGridSort } from '../lib/useGridSort';
import styles from './Shelves.module.css';

export function MagicShelves() {
  const t = useT();
  const announce = useAnnouncer();
  const me = useMe().data;
  const { data, isLoading, error } = useMagicShelves(true);
  const visibility = useMagicShelfVisibility();
  const [actionError, setError] = useState<string>();
  const shelves = data?.items ?? [];
  const nameOf = (id: number) => shelves.find((shelf) => shelf.id === id)?.name ?? '';
  const reorder = useReorderMagicShelves(() => {
    sort.reset();
    announce(t('Could not save the new order. The shelves are back where they were.'), { assertive: true, show: true });
  });
  const sort = useGridSort({
    ids: shelves.map((shelf) => shelf.id),
    onPickUp: (id) => announce(t('Picked up {label}. Drag to reorder, release to drop.', { label: nameOf(id) })),
    onReorder: (ids, moved) => {
      reorder.mutate(ids);
      announce(t('{label} moved to position {pos} of {total}', {
        label: nameOf(moved), pos: ids.indexOf(moved) + 1, total: ids.length,
      }));
    },
  });
  const canReorder = !!me?.id && !me.role.anonymous && shelves.length > 1;
  return <div className={styles.container}>
    <div className={styles.header}>
      <h1 className={styles.title}>{t('Smart shelves')}</h1>
      {data && <span className={styles.count}>{data.items.length}</span>}
      {me?.id && !me.role.anonymous && <Link href="/magic/new" className={styles.createButton}>
        <Plus size={16} aria-hidden="true" focusable={false} /> {t('Create smart shelf')}
      </Link>}
    </div>
    <p className={styles.hint}>{t('Smart shelves collect books automatically using rules. Hidden shelves stay here so you can show them again.')}</p>
    {canReorder && <div className={styles.orderRow}>
      <p className={styles.hint}>{t('Drag shelves into the order you want. The sidebar uses the same order.')}</p>
      {data?.order_mode && data.order_mode !== 'name_asc' && <button type="button" className={styles.sortButton}
        disabled={reorder.isPending}
        onClick={() => reorder.mutate(null, { onSuccess: () => announce(t('Shelves sorted A–Z.')) })}>
        <ArrowDownAZ size={16} aria-hidden="true" focusable={false} /> {t('Sort A–Z')}
      </button>}
    </div>}
    <p role="alert" className={styles.formError}>{actionError}</p>
    {isLoading ? <SpinnerCentered size={36} /> : error ? <EmptyState message={error.message} />
      : !data?.items.length ? <EmptyState message={t('No smart shelves yet. Create one to collect books automatically.')} /> :
        <ul className={styles.grid}>{shelves.map((shelf, i) => <li key={shelf.id}
          className={`${styles.tile}${canReorder ? ` ${styles.sortable}` : ''}${sort.draggingId === shelf.id ? ` ${styles.dragging}` : ''}`}
          {...(canReorder ? sort.itemProps(shelf.id) : {})}>
          <Link href={`/magic/${shelf.id}`} className={styles.card} draggable={canReorder ? false : undefined}>
            <div className={styles.cardTop}>
              <span className={styles.shelfName}><span aria-hidden="true">{shelf.icon} </span>{shelf.name}</span>
              <span className={styles.visibility} role="img" aria-label={shelf.is_public ? t('Public shelf') : t('Private shelf')}>
                {shelf.is_public ? <Globe size={14} aria-hidden="true" /> : <Lock size={14} aria-hidden="true" />}
              </span>
            </div>
            <span className={styles.bookCount}>{shelf.is_hidden ? t('Hidden from navigation') : shelf.is_system ? t('Built-in smart shelf') : t('Smart shelf')}</span>
          </Link>
          {canReorder && <button type="button" className={styles.dragHandle} {...sort.handleProps(shelf.id)}
            aria-label={t('Reorder {label} (position {pos} of {total}). Use arrow keys to move.', {
              label: shelf.name, pos: i + 1, total: shelves.length,
            })}>
            <GripVertical size={18} aria-hidden="true" focusable={false} />
          </button>}
          <div className={styles.tileActions}>
            {shelf.can_edit && <Link href={`/magic/${shelf.id}/edit`} className={styles.settingsButton}
              aria-label={t('Settings for {name}', { name: shelf.name })}>
              <Settings size={16} aria-hidden="true" focusable={false} /> {t('Settings')}
            </Link>}
            {shelf.can_hide && <button className={styles.settingsButton} disabled={visibility.isPending}
              aria-label={shelf.is_hidden ? t('Show {name}', { name: shelf.name }) : t('Hide {name}', { name: shelf.name })}
              onClick={() => {
                setError(undefined);
                visibility.mutate({ id: shelf.id, visible: !!shelf.is_hidden }, {
                  onSuccess: () => announce(t('Shelf visibility saved.')),
                  onError: (e) => setError(e.message),
                });
              }}>
              {shelf.is_hidden ? <Eye size={16} aria-hidden="true" focusable={false} /> : <EyeOff size={16} aria-hidden="true" focusable={false} />}
              {shelf.is_hidden ? t('Show') : t('Hide')}
            </button>}
          </div>
        </li>)}</ul>}
  </div>;
}
