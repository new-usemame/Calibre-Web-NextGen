import { useState, useEffect, useRef } from 'react';
import { useLocation } from 'wouter';
import { Wand2 } from 'lucide-react';
import {
  useMagicShelfPreview, useCreateMagicShelf, useEditMagicShelf,
  useMagicShelfBooks, useMagicShelfRuleSchema, useMe,
} from '../lib/queries';
import { groupToStored } from '../lib/magicRuleTree';
import type { RuleGroup } from '../lib/magicRuleTree';
import { SORT_OPTIONS } from '../lib/bookSortOptions';
import { saveShelfOrder } from '../lib/magicShelfSort';
import { RuleEditor, hasRuleValue, ruleTree } from '../components/RuleEditor';
import { ShelfOptions } from '../components/ShelfOptions';
import { Button } from '../components/Button';
import { useT } from '../lib/i18n';
import { ApiError } from '../lib/api';
import { SpinnerCentered } from '../components/Spinner';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './MagicShelf.module.css';

/** Native smart-collection (magic shelf) rule builder: name + icon, AND/OR
 *  match, field/operator/value rules and nested rule groups, live preview, save.
 *  Consumes the legacy /magicshelf/preview + /magicshelf endpoints (rule engine
 *  stays server-side). */
export function MagicShelf({ editId }: { editId?: string }) {
  const t = useT();
  const me = useMe().data;
  const [, navigate] = useLocation();
  const preview = useMagicShelfPreview();
  const create = useCreateMagicShelf();
  const edit = useEditMagicShelf(editId ?? '');
  const schemaQuery = useMagicShelfRuleSchema();
  // In edit mode, load the existing shelf's name/icon/rules to seed the form.
  const existing = useMagicShelfBooks(editId ?? '', 1);

  const [name, setName] = useState('');
  const [icon, setIcon] = useState('🪄');
  const [isSystem, setIsSystem] = useState(false);
  const [isPublic, setPublic] = useState(false);
  const [koboSync, setKobo] = useState(false);
  const [opdsExpose, setOpds] = useState(false);
  const [order, setOrder] = useState<string | null>(null);
  const [tree, setTree] = useState<RuleGroup>(() => ruleTree());
  const [seeded, setSeeded] = useState(false);

  useEffect(() => {
    if (!editId || seeded || !existing.data) return;
    const d = existing.data;
    setName(d.name || '');
    setIcon(d.icon || '🪄');
    setIsSystem(Boolean(d.is_system));
    setPublic(d.is_public);
    setKobo(!!d.kobo_sync);
    setOpds(!!d.opds_expose);
    setOrder(d.default_sort ?? null);
    setTree(ruleTree(d.rules));
    setSeeded(true);
  }, [editId, seeded, existing.data]);
  const [previewData, setPreviewData] = useState<{ count: number; sample: string[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const debounce = useRef<ReturnType<typeof setTimeout> | null>(null);

  const ruleSet = () => groupToStored(tree);

  // Live preview (debounced) whenever the rules change and have at least one value.
  useEffect(() => {
    if (!schemaQuery.data || !hasRuleValue(tree, schemaQuery.data.fields)) { setPreviewData(null); return; }
    if (debounce.current) clearTimeout(debounce.current);
    debounce.current = setTimeout(() => {
      preview.mutate(ruleSet(), {
        onSuccess: (d) => { if (d.success) setPreviewData({ count: d.count, sample: d.sample_books }); },
        onError: () => setPreviewData(null),
      });
    }, 500);
    return () => { if (debounce.current) clearTimeout(debounce.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(tree), !!schemaQuery.data]);

  const onCancel = () => {
    // Discard edits and go back where the user came from; fall back to the shelf
    // view (editing) or the shelves list (creating) on a direct/bookmarked load.
    if (window.history.length > 1) window.history.back();
    else navigate(editId ? `/magic/${editId}` : '/magic');
  };

  const onSave = () => {
    setErr(null);
    if (!name.trim()) { setErr(t('Give your smart shelf a name.')); return; }
    const owner = !editId || existing.data?.is_owner;
    const payload = { name: name.trim(), icon: icon || '🪄', rules: ruleSet(), is_public: isPublic,
      ...(owner ? { kobo_sync: koboSync } : {}), opds_expose: opdsExpose, default_sort: order };
    if (editId) {
      edit.mutate(payload, {
        onSuccess: (d) => {
          if (!d.success) { setErr(d.message || t('Could not save the shelf.')); return; }
          // A new order for the shelf also replaces the one picked here before.
          if (order !== (existing.data?.default_sort ?? null)) saveShelfOrder(editId, null);
          navigate(`/magic/${editId}`);
        },
        onError: (e) => setErr(e instanceof ApiError ? e.message : t('Could not save the shelf.')),
      });
    } else {
      create.mutate(payload, {
        onSuccess: (d) => d.success ? navigate(d.shelf_id ? `/magic/${d.shelf_id}` : '/') : setErr(d.message || t('Could not create the shelf.')),
        onError: (e) => setErr(e instanceof ApiError ? e.message : t('Could not create the shelf.')),
      });
    }
  };
  const saving = create.isPending || edit.isPending;

  const orderOptions = [
    ...SORT_OPTIONS.filter(({ value }) => value !== 'recent').map(({ value, label }) => ({ value: value as string, label: t(label) })),
    ...(schemaQuery.data?.custom_sort_options ?? []),
  ];
  if (order && !orderOptions.some(({ value }) => value === order)) {
    orderOptions.push({ value: order, label: t('Custom field, not available now') });
  }

  const layout = {
    width: 'text', title: editId ? t('Edit smart shelf') : t('New smart shelf'), icon: PAGE_ICONS.smartShelves,
    back: { href: editId ? `/magic/${editId}` : '/magic', label: t('Back') },
  } as const;
  if (editId && !existing.isLoading && (existing.error || !existing.data?.can_edit)) {
    return <PageLayout {...layout}><p role="alert">{t('You are not allowed to edit this shelf')}</p></PageLayout>;
  }
  if (schemaQuery.isLoading || (editId && !seeded)) {
    return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  }
  if (!schemaQuery.data?.fields.length) {
    return <PageLayout {...layout}><p role="alert">{t('Could not load smart-shelf rules.')}</p></PageLayout>;
  }

  return (
    <PageLayout {...layout}>
      <div className={styles.topRow}>
        <label className={styles.iconField}>
          <span>{t('Icon')}</span>
          <input value={icon} onChange={(e) => setIcon(e.target.value)} maxLength={4} className={styles.iconInput} />
        </label>
        <label className={styles.nameField}>
          <span>{t('Name')}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} disabled={isSystem}
            placeholder={t('e.g. Unread sci-fi')} aria-invalid={err ? true : undefined}
            aria-describedby={err ? 'magic-shelf-error' : undefined} />
        </label>
      </div>

      <ShelfOptions me={me} smart showSharing={!isSystem} owner={!editId || !!existing.data?.is_owner}
        canShare={!editId || existing.data?.is_owner ? !!me?.role.share_shelfs : !!me?.role.edit_shelfs}
        isPublic={isPublic} koboSync={koboSync} opdsExpose={opdsExpose}
        onPublic={setPublic} onKobo={setKobo} onOpds={setOpds} />

      <RuleEditor tree={tree} setTree={setTree} schema={schemaQuery.data} />

      <div className={styles.orderRow}>
        <label htmlFor="shelf-order">{t('Sort order')}</label>
        <select id="shelf-order" value={order ?? 'new'} aria-describedby="shelf-order-hint"
          onChange={(e) => setOrder(e.target.value)}>
          {orderOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
        </select>
        <p id="shelf-order-hint">{t('How the shelf opens, here and in OPDS apps. Everyone can still sort it another way for themselves.')}</p>
      </div>

      <div className={previewData ? styles.preview : undefined} role="status">
        {previewData && (
          <>
            <strong>{previewData.count}</strong> {previewData.count === 1 ? t('book matches') : t('books match')}
            {previewData.sample.length > 0 && (
              <span className={styles.sample}> — {previewData.sample.slice(0, 5).join(', ')}…</span>
            )}
          </>
        )}
      </div>

      {err && <p className={styles.err} role="alert" id="magic-shelf-error">{err}</p>}

      <div className={styles.actions}>
        <Button onClick={onSave} disabled={saving}>
          <Wand2 size={16} aria-hidden="true" focusable={false} /> {saving ? t('Saving…') : (editId ? t('Save changes') : t('Create smart shelf'))}
        </Button>
        <Button variant="ghost" onClick={onCancel} disabled={saving}>{t('Cancel')}</Button>
      </div>
    </PageLayout>
  );
}
