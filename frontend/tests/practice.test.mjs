import assert from 'node:assert/strict';
import test from 'node:test';

import { localMetrics } from '../src/practice.ts';

test('the final score keeps substitutions, omitted characters, and transpositions', () => {
  const phrase = 'a robin landed near the garden gate';
  const scored = localMetrics(phrase, 'a robim landed near the garden gtae', 7000, 2);
  assert.equal(scored.cer, 2 / phrase.length);
  assert.equal(scored.manual_corrections, 2);
  assert.ok(localMetrics(phrase, 'a robin landed near the garden gat', 7000, 0).cer > 0);
});
