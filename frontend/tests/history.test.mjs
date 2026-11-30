import assert from 'node:assert/strict';
import test from 'node:test';

import { clearScores, historyCsv, mergeHistory, readScores, rememberScore } from '../src/history.ts';

test('guest and profile scores survive reading back and merge without duplicates', () => {
  const storage = new Map();
  const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
    getItem: key => storage.get(key),
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  }});
  try {
    const guest = { attempt_id: 'guest-score', finished_at_ms: 1000, cer: .1, effective_wpm: 15,
      manual_corrections: 0, assisted: false, timing_method: 'first_input', completion: 'automatic' };
    const profile = { ...guest, attempt_id: 'profile-score', finished_at_ms: 2000, cer: .05 };
    assert.equal(rememberScore('', guest), true);
    assert.equal(rememberScore('profile', profile), true);
    assert.equal(rememberScore('profile', profile), true);
    assert.deepEqual(readScores(''), [guest]);
    assert.deepEqual(readScores('profile'), [profile]);
    const saved = mergeHistory([profile], [...readScores('profile'), ...readScores('')]);
    assert.deepEqual(saved.map(entry => entry.source), ['browser', 'profile']);
    assert.match(historyCsv(saved), /15\.0,10\.00,0,false,automatic,first_input,browser/);
    assert.doesNotMatch(historyCsv(saved), /profile-score|guest-score/);
    clearScores('profile');
    assert.deepEqual(readScores('profile'), []);
    assert.deepEqual(readScores(''), [guest]);
  } finally {
    if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage);
    else delete globalThis.localStorage;
  }
});
