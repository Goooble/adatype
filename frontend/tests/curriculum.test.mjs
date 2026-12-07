import assert from 'node:assert/strict';
import test from 'node:test';
import { keyboardRows, normalizeKeys, speakKey } from '../src/curriculum_keys.ts';

test('reachable letter sets accept one key and canonicalize repeated or mixed-case input', () => {
  assert.equal(normalizeKeys('  J, fF E/é  '), 'efj');
  assert.equal(normalizeKeys('J j'), 'j');
  assert.equal(normalizeKeys('123-é '), '');
});

test('the optional QWERTY map addresses every supported letter once', () => {
  assert.equal(normalizeKeys(keyboardRows.join('')), 'abcdefghijklmnopqrstuvwxyz');
  assert.equal(keyboardRows.join('').length, 26);
  assert.equal(speakKey(' '), 'Space');
});
