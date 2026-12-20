import assert from 'node:assert/strict';
import test from 'node:test';
import { shouldRetryQuery } from '../src/lib/queryClient.ts';

const answered = (status: number) => Object.assign(new Error('answered'), { status });

test('an answer from the server is final, and a fault is tried again', () => {
  for (const status of [400, 401, 403, 404, 410]) assert.equal(shouldRetryQuery(0, answered(status)), false);
  for (const error of [answered(500), answered(503), answered(408), answered(429), new TypeError('Failed to fetch')]) {
    assert.equal(shouldRetryQuery(0, error), true);
    assert.equal(shouldRetryQuery(3, error), false);
  }
});
