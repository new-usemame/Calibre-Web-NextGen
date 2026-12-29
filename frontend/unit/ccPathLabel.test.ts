import test from 'node:test';
import assert from 'node:assert/strict';
import { ccPathLabel } from '../src/lib/ccPath.ts';

const leaf = (name: string, path: string) => ({ name, path, children: [] });

test('a nested category reads as its trail of names (#1809)', () => {
  const nodes = [
    { name: 'Fiction', path: 'Fiction', children: [
      leaf('Fantasy', 'Fiction.Fantasy'),
      { name: 'Horror', path: 'Fiction.Horror', children: [leaf('Gothic', 'Fiction.Horror.Gothic')] },
    ] },
  ];
  assert.equal(ccPathLabel(nodes, 'Fiction.Horror'), 'Fiction › Horror');
  assert.equal(ccPathLabel(nodes, 'Fiction.Horror.Gothic'), 'Fiction › Horror › Gothic');
  assert.equal(ccPathLabel(nodes, 'Fiction'), 'Fiction');
});

test('a flat value keeps its dots, and an unknown path is shown as it is', () => {
  assert.equal(ccPathLabel([leaf('778.9', '778.9')], '778.9'), '778.9');
  assert.equal(ccPathLabel([], 'Gone.Value'), 'Gone.Value');
});
