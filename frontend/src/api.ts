export type Exercise = { id: number; text: string; reason: string; estimated_seconds?: number | null };
export type Metrics = { cer: number; effective_wpm: number; manual_corrections: number };
export type Completion = 'automatic' | 'manual';
export type Progress = Metrics & {
  attempt_id?: string;
  finished_at_ms?: number | null;
  assisted: boolean;
  timing_method?: 'first_input' | 'simulated' | null;
  completion?: Completion | null;
};
export type Proposal = { replacement: string; automatic: boolean; margin: number; alternatives?: string[] };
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
