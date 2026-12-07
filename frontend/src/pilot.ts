import type { Exercise, Metrics } from './api';

export type PilotOrder = 'ab' | 'ba';
type Condition = 'off' | 'suggest';
type Block = 'baseline' | 'first' | 'second' | 'transfer';
type PilotExercise = Exercise & { block: Block; condition: Condition };
export type PilotScore = {
  exercise: PilotExercise;
  outcome: 'scored' | 'skipped' | 'pasted';
  metrics?: Metrics;
  elapsed?: number;
  correctionUnavailable: boolean;
};

const baseline = ['the lamps glowed along the hall', 'we put the folded maps on a shelf'];
const panelA = [
  'the red sail moved past the dock',
  'a small bird rested on the fence',
  'we left the spare keys on the desk',
];
const panelB = [
  'the blue boat drifted by the pier',
  'a gray cat slept beside the porch',
  'she set the brown bag by the chair',
];
const transfer = ['a soft breeze shook the tall trees', 'we watched the lights from a bench'];

export const pilotCode = /^[A-Za-z][A-Za-z0-9_-]{2,23}$/;

export function pilotPlan(order: PilotOrder): PilotExercise[] {
  const first = order === 'ab' ? 'off' : 'suggest';
  const blocks: [Block, Condition, string[]][] = [
    ['baseline', 'off', baseline], ['first', first, panelA],
    ['second', first === 'off' ? 'suggest' : 'off', panelB], ['transfer', 'off', transfer],
  ];
  return blocks.flatMap(([block, condition, phrases], blockIndex) =>
    phrases.map((text, index) => ({ id: blockIndex * 10 + index,
      text, reason: block === 'baseline' ? 'Baseline' : block === 'transfer' ? 'Unassisted transfer' :
        block === 'first' ? 'Practice block 1' : 'Practice block 2', block, condition })));
}

export function pilotCsv(code: string, order: PilotOrder, scores: PilotScore[]): string {
  if (!pilotCode.test(code)) throw new Error('Invalid participant code.');
  const columns = 'participant,order,block,condition,prompt_id,target_chars,outcome,elapsed_ms,effective_wpm,cer,manual_corrections,correction_unavailable';
  const rows = scores.map(({ exercise, outcome, elapsed, metrics, correctionUnavailable }) =>
    [code, order, exercise.block, exercise.condition, exercise.id, exercise.text.length, outcome,
      elapsed ?? '', metrics?.effective_wpm ?? '', metrics?.cer ?? '', metrics?.manual_corrections ?? '',
      Number(correctionUnavailable)].join(','));
  return [columns, ...rows, ''].join('\r\n');
}
