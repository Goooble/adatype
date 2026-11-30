import assert from 'node:assert/strict';
import test from 'node:test';

import { localMetrics, reachedPhraseEnd } from '../src/practice.ts';

const phrase = 'a robin landed near the garden gate';

test('auto-finish accepts errors before and in the last word', () => {
  for (const input of [
    'a robim landed near the garden gate',
    'a robin landed near the garden gtae',
    'a robin landed near the garden gzte',
    'a robin landed near the garden gaate',
    'a robin landed near the garden gat ',
    'a robin landed near the gate',
    'arobin landed near thegarden gate',
  ]) {
    assert.equal(reachedPhraseEnd(phrase, input), true, input);
    assert.ok(localMetrics(phrase, input.trim(), 7000, 0).cer > 0, input);
  }
});

test('unfinished fragments do not end an attempt', () => {
  for (const input of [
    '', 'gate', 'a robin landed ', 'a robin landed near the garden ',
    'a robin landed near the garden ga', 'a robin landed near the garden gat',
    'a robin landed near the garden gaat',
  ]) assert.equal(reachedPhraseEnd(phrase, input), false, input);
  assert.equal(reachedPhraseEnd('we left the field to return to', 'we left the field to'), false);
  assert.equal(reachedPhraseEnd('go go go', 'go go'), false);
});
