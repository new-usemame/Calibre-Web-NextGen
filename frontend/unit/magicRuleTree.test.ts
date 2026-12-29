import assert from 'node:assert/strict';
import test from 'node:test';
import {
  blankValueFor, groupFromStored, groupToStored, leafCount, pickerOptions, removeNode, ruleValueText, someLeaf, updateNode,
} from '../src/lib/magicRuleTree.ts';
import type { RuleGroup, RuleLeaf } from '../src/lib/magicRuleTree.ts';

// Exactly what the classic builder's getRules() returns after "Add group" (#2257).
const classic = {
  condition: 'AND',
  rules: [
    { id: 'tag', field: 'tag', type: 'string', input: 'text', operator: 'not_contains', value: 'Horror' },
    {
      condition: 'OR',
      rules: [
        { id: 'tag', field: 'tag', type: 'string', input: 'text', operator: 'contains', value: 'Fiction' },
        { condition: 'AND', rules: [{ id: 'series', operator: 'is_empty', value: null }] },
      ],
    },
  ],
  valid: true,
};

const keys = () => { let n = 0; return () => ++n; };

test('a nested rule set survives load and save with every group, condition and rule intact', () => {
  const saved = groupToStored(groupFromStored(classic as never, keys()));
  assert.deepEqual(saved, {
    condition: 'AND',
    rules: [
      { id: 'tag', operator: 'not_contains', value: 'Horror' },
      {
        condition: 'OR',
        rules: [
          { id: 'tag', operator: 'contains', value: 'Fiction' },
          { condition: 'AND', rules: [{ id: 'series', operator: 'is_empty', value: null }] },
        ],
      },
    ],
  });
});

test('walking a tree with groups and a malformed rule never throws', () => {
  const tree = groupFromStored({ condition: 'or', rules: [{ condition: 'AND', rules: [{} as never] }] } as never, keys());
  assert.equal(tree.condition, 'OR');
  assert.equal(leafCount(tree), 1);
  assert.equal(someLeaf(tree, (rule) => rule.operator.includes('empty')), false);
  assert.equal(someLeaf(groupFromStored(classic as never, keys()), (rule) => rule.operator.includes('empty')), true);
});

test('editing reaches a nested rule and removing its last rule removes the emptied group', () => {
  const tree = groupFromStored(classic as never, keys());
  const inner = tree.rules[1] as RuleGroup;
  const fiction = inner.rules[0] as RuleLeaf;
  const edited = updateNode(tree, fiction.key, (node) => ({ ...node, value: 'Fantasy' }) as RuleLeaf);
  assert.equal(((edited.rules[1] as RuleGroup).rules[0] as RuleLeaf).value, 'Fantasy');
  assert.equal((tree.rules[1] as RuleGroup).rules[0], fiction, 'the original tree is not mutated');

  const deepest = (inner.rules[1] as RuleGroup).rules[0];
  const pruned = removeNode(tree, deepest.key);
  assert.deepEqual(groupToStored(pruned).rules[1], {
    condition: 'OR', rules: [{ id: 'tag', operator: 'contains', value: 'Fiction' }],
  });
  assert.equal(leafCount(pruned), 2);
});

test('stored rule values retain their JSON types when no rule is edited', () => {
  const values = [8, 0, false, null, [1, 2], { future: ['value', null] }];
  const stored = { condition: 'AND', rules: values.map((value, index) => ({
    id: `custom_column_${9000 + index}`, operator: 'future_operator', value,
  })) };
  assert.deepEqual(groupToStored(groupFromStored(stored as never, keys())), stored);
});


test('JSON value display avoids object coercion hooks and keeps visible primitives', () => {
  assert.equal(ruleValueText({ toString: null }), '{"toString":null}');
  assert.equal(ruleValueText({ toString: 'stored text' }), '{"toString":"stored text"}');
  assert.equal(ruleValueText([{ toString: null }, false, 0]), '[{"toString":null},false,0]');
  assert.equal(ruleValueText(null), 'null');
  assert.equal(ruleValueText(false), 'false');
  assert.equal(ruleValueText('literal'), 'literal');
});

const format = {
  id: 'format', label: 'Format', type: 'string' as const, input: 'select' as const,
  values: { EPUB: 'EPUB', PDF: 'PDF' }, operators: ['equal', 'not_equal', 'is_empty', 'is_not_empty'],
};
const is = { type: 'equal', label: 'is', nb_inputs: 1 };

test('a new picker rule holds the option it displays, so saving it untouched works (#1285)', () => {
  assert.equal(blankValueFor(format, is), pickerOptions(format, blankValueFor(format, is))[0][0]);
  assert.equal(blankValueFor(format, is), 'EPUB');
  assert.equal(blankValueFor(format, { type: 'is_empty', label: 'is empty', nb_inputs: 0 }), '');
  assert.equal(blankValueFor({ ...format, values: {} }, is), '');
  assert.equal(blankValueFor({ id: 'title', label: 'Title', type: 'string', operators: ['equal'] }, is), '');
});

test('a saved format the library no longer has stays selected when the shelf is edited (#1285)', () => {
  assert.deepEqual(pickerOptions(format, 'PDF').map(([value]) => value), ['EPUB', 'PDF']);
  assert.deepEqual(pickerOptions(format, 'CBZ').map(([value]) => value), ['CBZ', 'EPUB', 'PDF']);
});
