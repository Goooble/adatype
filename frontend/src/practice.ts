import type { Metrics } from './api';

function editDistance(target: string, text: string): number {
  const expected = Array.from(target);
  const typed = Array.from(text);
  const scores = Array.from({ length: expected.length + 1 }, (_, row) =>
    Array.from({ length: typed.length + 1 }, (_, column) => row ? (column ? 0 : row) : column));
  for (let row = 1; row <= expected.length; row++) {
    for (let column = 1; column <= typed.length; column++) {
      scores[row][column] = Math.min(
        scores[row - 1][column] + 1, scores[row][column - 1] + 1,
        scores[row - 1][column - 1] + Number(expected[row - 1] !== typed[column - 1]),
      );
      if (row > 1 && column > 1 && expected[row - 1] === typed[column - 2]
        && expected[row - 2] === typed[column - 1]) {
        scores[row][column] = Math.min(scores[row][column], scores[row - 2][column - 2] + 1);
      }
    }
  }
  return scores[expected.length][typed.length];
}

export function reachedPhraseEnd(target: string, input: string): boolean {
  const expected = target.trim().toLowerCase().split(/\s+/);
  const typed = input.trim().toLowerCase().split(/\s+/);
  const enteredLast = typed.at(-1) ?? '';
  const expectedLast = expected.at(-1) ?? '';
  if (!enteredLast || !expectedLast || expected.join(' ').startsWith(`${typed.join(' ')} `)) return false;

  const wordBoundary = /\s$/.test(input);
  if (!wordBoundary && enteredLast.length < expectedLast.length) return false;
  const lastDistance = editDistance(expectedLast, enteredLast);
  const nearLastWord = lastDistance <= (expectedLast.length >= 7 ? 2 : 1);
  if (!nearLastWord && !(wordBoundary && typed.length === expected.length)) return false;

  // The earlier words must account for enough of the prompt to distinguish its
  // ending from a similar word encountered before the user gets there.
  const expectedPrefix = expected.slice(0, -1).join(' ');
  const enteredPrefix = typed.slice(0, -1).join(' ');
  return editDistance(expectedPrefix, enteredPrefix) <= Math.max(3, Math.ceil(expectedPrefix.length * .3));
}

export function localMetrics(target: string, text: string, ms: number, manualCorrections: number): Metrics {
  const errors = editDistance(target, text);
  const characters = Array.from(target).length;
  return {
    cer: errors / characters,
    effective_wpm: Math.max(0, characters - errors) * 12000 / ms,
    manual_corrections: manualCorrections,
  };
}
