import type { Progress } from './api';

export type HistoryEntry = Progress & { source: 'browser' | 'profile' };
type BrowserScore = Progress & { attempt_id: string; finished_at_ms: number };

const storageKey = (profile: string) => `adatype-scores:${profile || 'guest'}`;

export function readScores(profile: string): BrowserScore[] {
  try {
    const data: unknown = JSON.parse(localStorage.getItem(storageKey(profile)) || '[]');
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export function rememberScore(profile: string, score: BrowserScore): boolean {
  try {
    const existing = readScores(profile).filter(entry => entry.attempt_id !== score.attempt_id);
    localStorage.setItem(storageKey(profile), JSON.stringify([...existing, score].slice(-200)));
    return true;
  } catch {
    return false;
  }
}

export function clearScores(profile: string) {
  localStorage.removeItem(storageKey(profile));
}

export function mergeHistory(profileEntries: Progress[], browserEntries: BrowserScore[]): HistoryEntry[] {
  const synced = new Set(profileEntries.map(entry => entry.attempt_id));
  const history: HistoryEntry[] = [
    ...profileEntries.map((entry): HistoryEntry => ({ ...entry, source: 'profile' })),
    ...browserEntries.filter(entry => !synced.has(entry.attempt_id))
      .map((entry): HistoryEntry => ({ ...entry, source: 'browser' })),
  ];
  return history.sort((a, b) => (a.finished_at_ms ?? 0) - (b.finished_at_ms ?? 0));
}

export function historyCsv(history: HistoryEntry[]): string {
  const rows = history.map(entry => [
    entry.finished_at_ms == null ? '' : new Date(entry.finished_at_ms).toISOString(),
    entry.effective_wpm.toFixed(1), (entry.cer * 100).toFixed(2), entry.manual_corrections,
    entry.assisted, entry.completion ?? '', entry.timing_method ?? '', entry.source,
  ].join(','));
  return ['finished_at_utc,effective_wpm,character_error_percent,manual_corrections,assisted,completion,timing_method,source',
    ...rows, ''].join('\r\n');
}
