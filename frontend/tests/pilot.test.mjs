import assert from 'node:assert/strict';
import test from 'node:test';
import { pilotCsv, pilotPlan } from '../src/pilot.ts';

test('pilot counterbalances assistance across the same matched blocks', () => {
  const ab = pilotPlan('ab');
  const ba = pilotPlan('ba');
  assert.deepEqual(ab.map(p => p.text), ba.map(p => p.text));
  assert.equal(new Set(ab.map(p => p.text)).size, 10);
  assert.deepEqual(ab.map(p => p.condition), ['off', 'off', 'off', 'off', 'off', 'suggest', 'suggest', 'suggest', 'off', 'off']);
  assert.deepEqual(ba.map(p => p.condition), ['off', 'off', 'suggest', 'suggest', 'suggest', 'off', 'off', 'off', 'off', 'off']);
  for (let i = 0; i < 3; i++) assert.ok(Math.abs(ab[2 + i].text.length - ab[5 + i].text.length) <= 2);
});

test('pilot exports metrics and a skip, with no prompt or entered text', () => {
  const plan = pilotPlan('ab');
  const csv = pilotCsv('P001', 'ab', [
    { exercise: plan[0], outcome: 'scored', elapsed: 4321,
      metrics: { effective_wpm: 35, cer: 0, manual_corrections: 1 }, correctionUnavailable: false },
    { exercise: plan[1], outcome: 'skipped', correctionUnavailable: true },
  ]);
  assert.match(csv, /P001,ab,baseline,off,0,31,scored,4321,35,0,1,0/);
  assert.match(csv, /P001,ab,baseline,off,1,33,skipped,,,,,1/);
  assert.ok(!csv.includes(plan[0].text));
  assert.throws(() => pilotCsv('=SUM(1)', 'ab', []));
});
