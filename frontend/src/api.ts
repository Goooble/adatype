export type ExerciseExplanation = {
  strategy: 'fixed' | 'weak' | 'adaptive';
  eligible_attempts: number;
  calibration_attempts: number;
  capitalization_evidence_met?: boolean;
  observed_pace_ms: number | null;
  pace_budget_seconds: number | null;
  signals: { kind: 'letter' | 'transition' | 'capital' | 'repeat'; label: string; observations: number; errors: number }[];
};

export type Exercise = {
  id: number;
  text: string;
  reason: string;
  estimated_seconds?: number | null;
  explanation?: ExerciseExplanation;
};
export type Metrics = { cer: number; effective_wpm: number; manual_corrections: number };
export type Completion = 'automatic' | 'manual';
export type Progress = Metrics & {
  attempt_id?: string;
  finished_at_ms?: number | null;
  assisted: boolean;
  timing_method?: 'first_input' | 'simulated' | null;
  completion?: Completion | null;
};
export type CorrectionExplanation = {
  margin: number;
  minimum_margin: number;
  automatic_rule: 'common_transposition' | 'margin_and_uncommon_input' | null;
  personal_edit_observations: number;
  preceding_word_pair_count: number;
  edit_kinds: string[];
  uses_runtime_priors?: boolean;
};

export type Proposal = {
  replacement: string;
  automatic: boolean;
  margin: number;
  explanation?: CorrectionExplanation;
};
export type KeyEvent = { kind: 'down' | 'up' | 'edit' | 'boundary'; key: string; ms: number; repeat?: boolean };

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export async function api<T>(path: string, method = 'GET', payload?: unknown): Promise<T> {
  const response = await fetch('/api/v1/profiles' + path, {
    method,
    signal: AbortSignal.timeout(5000),
    headers: payload === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(typeof body?.detail === 'string' ? body.detail : 'The request could not be completed.', response.status);
  }
  return response.status === 204 ? undefined as T : response.json();
}
