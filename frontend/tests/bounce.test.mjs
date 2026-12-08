import test from 'node:test';
import assert from 'node:assert/strict';
import { BounceFilter, initialBounce, printableCode, resolveThreshold } from '../src/bounce.ts';

test('a physical release defines the gap, including releases inside a suppressed burst', () => {
  const filter = new BounceFilter();
  assert.equal(filter.press('KeyA', 0, 40), false);
  filter.release('KeyA', 10);
  assert.equal(filter.press('KeyA', 20, 40), true);
  filter.release('KeyA', 45);
  assert.equal(filter.press('KeyA', 65, 40), true);
  filter.release('KeyA', 75);
  assert.equal(filter.press('KeyA', 115, 40), false);
});

test('missing releases, another key, and a focus boundary break a bounce sequence', () => {
  const filter = new BounceFilter();
  filter.press('KeyA', 0, 90);
  assert.equal(filter.press('KeyA', 5, 90), false);
  filter.release('KeyA', 10);
  assert.equal(filter.press('KeyA', 15, 90), false);
  filter.release('KeyA', 20);
  filter.press('KeyB', 22, 90);
  filter.release('KeyB', 25);
  assert.equal(filter.press('KeyA', 30, 90), false);
  filter.release('KeyA', 35);
  filter.clear();
  assert.equal(filter.press('KeyA', 40, 90), false);
});

test('the shared resolver distinguishes three sources and preserves a calibrated zero', () => {
  const profile = { ...initialBounce, default_ms: 30, personal_ms: 55, keys: { KeyL: 0 } };
  assert.deepEqual(resolveThreshold(profile, 'KeyL'), { source: 'key', ms: 0 });
  assert.deepEqual(resolveThreshold(profile, 'KeyZ'), { source: 'personal', ms: 55 });
  assert.deepEqual(resolveThreshold({ ...profile, personal_ms: null }, 'Space'), { source: 'global', ms: 30 });
  assert.equal(printableCode.test('Numpad1'), true);
  assert.equal(printableCode.test('Backspace'), false);
});
