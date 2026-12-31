import { useEffect, useRef, type Dispatch, type SetStateAction } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import type { MagicRule, MagicRuleField, MagicRuleOperator, MagicRuleSchema, MagicRuleSet } from '../lib/queries';
import {
  blankValueFor, groupFromStored, leafCount, pickerOptions, removeNode, ruleValueText, someLeaf, updateNode,
} from '../lib/magicRuleTree';
import type { RuleGroup, RuleLeaf } from '../lib/magicRuleTree';
import { useT } from '../lib/i18n';
import { apiGet, type EntityList } from '../lib/api';
import { MetadataTypeahead, type TypeaheadField } from './MetadataTypeahead';
import styles from './RuleEditor.module.css';

let _rid = 0;
const nextKey = () => ++_rid;
const newRule = (): RuleLeaf => ({ kind: 'rule', key: nextKey(), id: 'title', operator: 'contains', value: '' });
const newGroup = (): RuleGroup => ({ kind: 'group', key: nextKey(), condition: 'AND', rules: [newRule()] });

/** Fields whose values the reader can browse, so their names can be suggested. */
const NAMED: Record<string, TypeaheadField> = { author: 'authors', series: 'series', publisher: 'publishers', tag: 'tags' };
const SUGGESTIONS = 25;

/** Names in the reader's library that hold every word typed, those that begin with it first. */
async function suggestNames(plural: TypeaheadField, query: string, signal: AbortSignal): Promise<string[]> {
  // Tags come as one list; the others can be thousands, and the server searches those.
  const { items } = await apiGet<EntityList>(plural === 'tags' ? '/api/v1/tags'
    : `/api/v1/${plural}?limit=${SUGGESTIONS * 4}&q=${encodeURIComponent(query)}`, { signal });
  const typed = query.toLowerCase();
  const words = typed.split(/\s+/).filter(Boolean);
  const names = items.map((item) => item.name).filter((name) => words.every((word) => name.toLowerCase().includes(word)));
  const first = names.filter((name) => name.toLowerCase().startsWith(typed));
  return [...first, ...names.filter((name) => !first.includes(name))].slice(0, SUGGESTIONS);
}

const hasValue = (value: MagicRule['value']) =>
  Array.isArray(value) ? value.some((item) => ruleValueText(item ?? '').trim()) : ruleValueText(value ?? '').trim().length > 0;

/** The tree to edit for stored rules, or for none yet. */
export function ruleTree(stored?: Partial<MagicRuleSet> | null): RuleGroup {
  const loaded = groupFromStored(stored, nextKey);
  return loaded.rules.length ? loaded : { ...loaded, rules: [newRule()] };
}

/** Whether there is anything to look up yet. With the fields given, a rule on a column that is gone doesn't count. */
export const hasRuleValue = (tree: RuleGroup, fields?: MagicRuleField[]) =>
  someLeaf(tree, (rule) => (hasValue(rule.value) || rule.operator.includes('empty'))
    && (!fields || fields.some((field) => field.id === rule.id)));

/** Conditions on books, in groups that nest to any depth. The server compiles
 *  them (cps/magic_shelf.py); smart shelves and My Library rules share them. */
export function RuleEditor({ tree, setTree, schema }: {
  tree: RuleGroup; setTree: Dispatch<SetStateAction<RuleGroup>>; schema: MagicRuleSchema;
}) {
  const t = useT();
  const { fields } = schema;
  const operatorMap = new Map((schema.operators).map((operator) => [operator.type, operator]));
  const fieldFor = (id: string) => fields.find((field) => field.id === id);
  const operatorsFor = (id: string) => (fieldFor(id)?.operators ?? [])
    .map((operatorId) => operatorMap.get(operatorId))
    .filter((operator): operator is MagicRuleOperator => Boolean(operator));
  const inputType = (field: MagicRuleField, operator: MagicRuleOperator) => {
    if (operator.type === 'in_last_days' || operator.type === 'not_in_last_days') return 'number';
    if (field.type === 'date' || field.type === 'datetime') return 'date';
    if (field.type === 'integer' || field.type === 'double') return 'number';
    return 'text';
  };
  const setRule = (k: number, patch: Partial<MagicRule>) =>
    setTree((current) => updateNode(current, k, (node) => ({ ...node, ...patch }) as RuleLeaf));
  const setGroupCondition = (k: number, next: 'AND' | 'OR') =>
    setTree((current) => updateNode(current, k, (node) => ({ ...node, condition: next }) as RuleGroup));
  const appendTo = (k: number, node: RuleLeaf | RuleGroup) =>
    setTree((current) => updateNode(current, k, (group) => ({ ...group, rules: [...(group as RuleGroup).rules, node] }) as RuleGroup));
  const totalRules = leafCount(tree);
  const rootAddRule = useRef<HTMLButtonElement>(null);
  const focusAfterRemoval = useRef(false);
  useEffect(() => {
    if (!focusAfterRemoval.current) return;
    focusAfterRemoval.current = false;
    rootAddRule.current?.focus();
  }, [tree]);

  const removeUnsupportedRule = (key: number) => {
    focusAfterRemoval.current = true;
    setTree((current) => {
      const next = removeNode(current, key);
      return leafCount(next) ? next : { ...next, rules: [newRule()] };
    });
  };

  const renderRuleValue = (rule: RuleLeaf, field: MagicRuleField, operator: MagicRuleOperator) => {
    if (operator.nb_inputs === 0) return <span className={styles.noValue} aria-hidden="true" />;
    if (field.input === 'select' || field.input === 'radio') {
      return (
        <select aria-label={`${t(field.label)} ${t('value')}`} value={ruleValueText(rule.value ?? '')}
          onChange={(event) => setRule(rule.key, { value: event.target.value })}>
          {pickerOptions(field, rule.value).map(([value, label]) => (
            <option key={value} value={value}>{t(label)}</option>
          ))}
        </select>
      );
    }
    if (operator.nb_inputs === 2) {
      const values = Array.isArray(rule.value) ? rule.value : ['', ''];
      return (
        <span className={styles.rangeInputs} role="group" aria-label={`${t(field.label)} ${t(operator.label)}`}>
          {[0, 1].map((index) => (
            <input key={index} value={ruleValueText(values[index] ?? '')}
              aria-label={`${t(field.label)} ${index + 1}`}
              onChange={(event) => {
                const next = [...values];
                next[index] = event.target.value;
                setRule(rule.key, { value: next });
              }}
              type={inputType(field, operator)} />
          ))}
        </span>
      );
    }
    const named = NAMED[field.id];
    if (named) {
      return (
        <MetadataTypeahead key={named} field={named} multi={false} value={ruleValueText(rule.value ?? '')}
          suggest={(query, signal) => suggestNames(named, query, signal)}
          onChange={(value) => setRule(rule.key, { value })}
          aria-label={`${t(field.label)} ${t('value')}`} placeholder={t('value')} />
      );
    }
    return (
      <input value={ruleValueText(rule.value ?? '')}
        onChange={(event) => setRule(rule.key, { value: event.target.value })}
        aria-label={`${t(field.label)} ${t('value')}`} placeholder={t('value')}
        type={inputType(field, operator)}
        min={operator.type === 'in_last_days' || operator.type === 'not_in_last_days' ? 1 : undefined} />
    );
  };

  const renderRule = (r: RuleLeaf) => {
    const ops = operatorsFor(r.id);
    const field = fieldFor(r.id);
    const operator = ops.find((candidate) => candidate.type === r.operator);
    if (!field || !operator) {
      return (
        <div key={r.key} className={styles.unsupportedRule} role="group" aria-label={t('Unsupported rule')}>
          <div className={styles.unsupportedDetails}>
            <strong>{field ? t(field.label) : r.id}</strong>
            <p>{t('This rule cannot be edited here. It will be kept unless you remove it.')}</p>
            <dl>
              <dt>{t('Rule field')}</dt><dd>{r.id}</dd>
              <dt>{t('Rule operator')}</dt><dd>{r.operator}</dd>
              <dt>{t('value')}</dt><dd>{ruleValueText(r.value)}</dd>
            </dl>
          </div>
          <button className={styles.removeRule} onClick={() => removeUnsupportedRule(r.key)} aria-label={t('Remove rule')}>
            <Trash2 size={15} aria-hidden="true" focusable={false} />
          </button>
        </div>
      );
    }
    return (
      <div key={r.key} className={styles.ruleRow}>
        <select aria-label={t('Rule field')} value={r.id} onChange={(e) => {
          const id = e.target.value;
          const nextOperator = operatorsFor(id)[0];
          if (!nextOperator) return;
          setRule(r.key, { id, operator: nextOperator.type, value: blankValueFor(fieldFor(id), nextOperator) });
        }}>
          {fields.map((f) => <option key={f.id} value={f.id}>{t(f.label)}</option>)}
        </select>
        <select aria-label={t('Rule operator')} value={operator.type} onChange={(e) => {
          const nextOperator = operatorMap.get(e.target.value);
          if (nextOperator) setRule(r.key, { operator: nextOperator.type, value: blankValueFor(field, nextOperator) });
        }}>
          {ops.map((o) => <option key={o.type} value={o.type}>{t(o.label)}</option>)}
        </select>
        {renderRuleValue(r, field, operator)}
        <button className={styles.removeRule} onClick={() => setTree((current) => removeNode(current, r.key))}
          disabled={totalRules === 1} aria-label={t('Remove rule')}>
          <Trash2 size={15} aria-hidden="true" focusable={false} />
        </button>
      </div>
    );
  };

  // Groups nest to any depth, as the classic builder allows; the root group's
  // match selector lives in the row above the rules.
  const renderGroup = (group: RuleGroup, nested: boolean) => (
    <div key={group.key} className={nested ? styles.group : styles.rules}
      role={nested ? 'group' : undefined} aria-label={nested ? t('Rule group') : undefined}>
      {nested && (
        <div className={styles.groupHeader}>
          {t('Match')}
          <select aria-label={t('Match condition')} value={group.condition}
            onChange={(e) => setGroupCondition(group.key, e.target.value as 'AND' | 'OR')}>
            <option value="AND">{t('all rules')}</option>
            <option value="OR">{t('any rule')}</option>
          </select>
          <button className={styles.removeRule} onClick={() => setTree((current) => removeNode(current, group.key))}
            disabled={leafCount(group) === totalRules} aria-label={t('Remove group')}>
            <Trash2 size={15} aria-hidden="true" focusable={false} />
          </button>
        </div>
      )}
      {group.rules.map((node) => (node.kind === 'group' ? renderGroup(node, true) : renderRule(node)))}
      <div className={styles.addRow}>
        <button ref={nested ? undefined : rootAddRule} className={styles.addRule} onClick={() => appendTo(group.key, newRule())}>
          <Plus size={15} aria-hidden="true" focusable={false} /> {t('Add rule')}
        </button>
        <button className={styles.addRule} onClick={() => appendTo(group.key, newGroup())}>
          <Plus size={15} aria-hidden="true" focusable={false} /> {t('Add group')}
        </button>
      </div>
    </div>
  );

  return (
    <>
      <div className={styles.matchRow}>
        {t('Match')}
        <select aria-label={t('Match condition')} value={tree.condition}
          onChange={(e) => setGroupCondition(tree.key, e.target.value as 'AND' | 'OR')}>
          <option value="AND">{t('all rules')}</option>
          <option value="OR">{t('any rule')}</option>
        </select>
      </div>

      {renderGroup(tree, false)}
    </>
  );
}
