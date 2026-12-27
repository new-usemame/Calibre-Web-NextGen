import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { RuleEditor, hasRuleValue, ruleTree } from '../components/RuleEditor';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiPost, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { groupToStored, type RuleGroup } from '../lib/magicRuleTree';
import { PAGE_ICONS } from '../lib/pageIcons';
import { refreshLibraryViews, useMagicShelfRuleSchema, useMe, type MagicRuleSet } from '../lib/queries';
import styles from './LibraryRule.module.css';

interface Rule { name: string; rules: MagicRuleSet | null; removes: boolean; writes: boolean; matches: number | null }
interface Books { count: number; titles: string[] }
interface Preview { matches: Books; adds: Books; takes_out: Books }

/** The rule that fills a My Library (#3271): one's own, or `userId`'s for an admin. */
export function LibraryRule({ userId }: { userId?: number }) {
  const t = useT();
  const client = useQueryClient();
  const address = userId ? `/api/v1/admin/users/${userId}/library-rule` : '/api/v1/account/library-rule';
  const stored = useQuery({ queryKey: ['library-rule', address], queryFn: () => apiGet<Rule>(address), staleTime: 0 });
  const schema = useMagicShelfRuleSchema();
  const me = useMe().data;
  const [tree, setTree] = useState<RuleGroup | null>(null);
  const [removes, setRemoves] = useState(false);
  const [writes, setWrites] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const failed = (error: unknown) => setMessage({ ok: false, text: error instanceof ApiError ? error.message : t('Could not save.') });

  useEffect(() => {
    if (!stored.data || tree) return;
    setTree(ruleTree(stored.data.rules));
    setRemoves(stored.data.removes);
    setWrites(stored.data.writes);
  }, [stored.data, tree]);

  const save = useMutation({
    mutationFn: (rules: MagicRuleSet | null) => apiPost<Rule>(address, { rules, removes, writes }),
    onSuccess: (rule) => {
      client.setQueryData(['library-rule', address], rule);
      setMessage({ ok: true, text: rule.rules
        ? t('Saved. The library now follows this rule.') : t('The rule is off. The books it added stay in the library.') });
      if (!rule.rules) { setTree(ruleTree()); setRemoves(false); setWrites(false); }
      void refreshLibraryViews(client);
      for (const key of ['me', 'account', 'admin-users', 'managed-library']) void client.invalidateQueries({ queryKey: [key] });
    },
    onError: failed,
  });

  // What saving would do, a moment after the last change.
  const wanted = tree && hasRuleValue(tree) ? JSON.stringify({ rules: groupToStored(tree), removes, preview: true }) : '';
  const saved = stored.dataUpdatedAt;
  useEffect(() => {
    if (!wanted) { setPreview(null); return undefined; }
    let current = true;
    const timer = window.setTimeout(() => {
      apiPost<Preview>(address, JSON.parse(wanted)).then((answer) => { if (current) setPreview(answer); })
        .catch(() => { if (current) setPreview(null); });
    }, 500);
    return () => { current = false; window.clearTimeout(timer); };
  }, [address, wanted, saved]);

  const name = stored.data?.name ?? '';
  const layout = {
    width: 'text', icon: PAGE_ICONS.smartShelves,
    title: userId ? t("Rule for {name}'s library", { name }) : t('Rule for My Library'),
    back: userId ? { href: '/admin', label: t('Admin') } : { href: '/account', label: t('Account') },
  } as const;
  const error = stored.error ?? schema.error;
  if (error) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load smart-shelf rules.')}
      onRetry={() => { void stored.refetch(); void schema.refetch(); }} /></PageLayout>;
  }
  if (!tree || !schema.data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  // "This column is that value", in a column that holds several: then a book added
  // by hand can get the value too, next to those of other accounts.
  const only = tree.rules.length === 1 && tree.rules[0].kind === 'rule' && tree.rules[0].operator === 'equal' ? tree.rules[0] : null;
  const column = only && schema.data.fields.find(({ id, multiple }) => multiple && id === only.id);
  const value = column && only ? String(only.value ?? '').trim() : '';
  const canWrite = !!value && !/[,|]/.test(value) && (!!userId || !!me?.role?.edit);

  // The nearest rule that could: any condition here on a column that holds several values.
  const several = (!!userId || !!me?.role?.edit) && schema.data.fields.find(({ id, multiple }) =>
    multiple && tree.rules.some((rule) => rule.kind === 'rule' && rule.id === id && String(rule.value ?? '').trim()));

  const examples = preview && (preview.adds.count ? preview.adds : preview.takes_out);
  return (
    <PageLayout {...layout}
      hint={t('Books that match join the library by themselves, now and whenever a book starts to match. A book taken out by hand stays out.')}>
      {stored.data?.rules && stored.data.matches === null && <p className={styles.error} role="alert">
        {t("This rule can't be used any more. Its column may have been deleted. The library stays as it is until you change the rule.")}</p>}
      <RuleEditor tree={tree} schema={schema.data} setTree={(next) => {
        setMessage(null);
        setTree((now) => (now && typeof next === 'function' ? next(now) : next as RuleGroup));
      }} />
      <label className={styles.option}>
        <input type="checkbox" checked={removes} onChange={(event) => { setMessage(null); setRemoves(event.target.checked); }} />
        <span><strong>{t('Also take books out when they stop matching')}</strong>
          <small>{t("They also leave the account's own shelves, and its Kobo at the next sync. Highlights, notes and reading progress are kept. Books that never matched stay.")}</small></span>
      </label>
      {canWrite && column && <label className={styles.option}>
        <input type="checkbox" checked={writes} onChange={(event) => { setMessage(null); setWrites(event.target.checked); }} />
        <span><strong>{t('Set “{value}” in {column} when a book is added by hand', { value, column: t(column.label) })}</strong>
          <small>{t('And clear it when a book is taken out by hand. Everyone on this server sees that column. Its other values stay.')}</small></span>
      </label>}
      {!canWrite && several && <p className={styles.note}>
        {t('A book added by hand can get the value by itself, too. For that, the rule has to be one condition only: “{column}”, “{is}” and the whole value.', { column: t(several.label), is: t('is') })}
      </p>}
      <div role="status">
        {preview && <p className={styles.preview}>
          <strong>{preview.matches.count === 1 ? t('1 book matches.') : t('{count} books match.', { count: preview.matches.count })}</strong>{' '}
          {preview.adds.count || preview.takes_out.count
            ? t('Saving adds {adds} and takes out {out}.', { adds: preview.adds.count, out: preview.takes_out.count })
            : t('Saving changes nothing in the library now.')}
          {examples && examples.titles.length > 0 && <span className={styles.titles}>{examples.titles.join(', ')}{examples.count > examples.titles.length && '…'}</span>}
        </p>}
        {message?.ok && <p className={styles.saved}>{message.text}</p>}
      </div>
      {message && !message.ok && <p className={styles.error} role="alert">{message.text}</p>}
      <div className={styles.actions}>
        <Button disabled={save.isPending} onClick={() => save.mutate(groupToStored(tree))}>{save.isPending ? t('Saving…') : t('Save rule')}</Button>
        {stored.data?.rules && <Button variant="ghost" disabled={save.isPending} onClick={() => save.mutate(null)}>{t('Turn off the rule')}</Button>}
      </div>
    </PageLayout>
  );
}
