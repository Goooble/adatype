export type BounceProfile = {
  default_ms: number;
  enabled: boolean;
  personal_ms: number | null;
  keys: Record<string, number>;
  intentional: number;
  accidental: number;
  filtered: number;
  likely_accidental_filtered: number;
  checks: number;
  generation: number;
  recent: 'collecting' | 'kept' | 'updated';
};

export const initialBounce: BounceProfile = {
  default_ms: 33, enabled: false, personal_ms: null, keys: {}, intentional: 0, accidental: 0,
  filtered: 0, likely_accidental_filtered: 0, checks: 0, generation: 0, recent: 'collecting',
};

export type PhysicalEvent = {
  kind: 'down' | 'up' | 'boundary' | 'edit';
  key: string;
  ms: number;
  code?: string;
  repeat?: boolean;
  eligible?: boolean;
  decision?: 'accepted' | 'bounce' | 'held';
  threshold_ms?: number;
  at_end?: boolean;
  edit?: { start: number; removed: string; inserted: string; after: string };
};

export type BounceTrace = {
  version: 1;
  session_id: string;
  generation: number;
  events: PhysicalEvent[];
  truncated: boolean;
};

export const printableCode = /^(Key[A-Z]|Digit[0-9]|Backquote|Minus|Equal|BracketLeft|BracketRight|Backslash|IntlBackslash|Semicolon|Quote|Comma|Period|Slash|Space|Numpad[0-9]|Numpad(?:Add|Subtract|Multiply|Divide|Decimal|Equal|Comma))$/;

export function resolveThreshold(profile: BounceProfile, code: string) {
  if (Object.hasOwn(profile.keys, code)) return { ms: profile.keys[code], source: 'key' } as const;
  if (profile.personal_ms !== null) return { ms: profile.personal_ms, source: 'personal' } as const;
  return { ms: profile.default_ms, source: 'global' } as const;
}

export class BounceFilter {
  private stroke: { code: string; ms: number; released?: number } | undefined;

  clear() {
    this.stroke = undefined;
  }

  release(code: string, ms: number) {
    if (this.stroke?.code !== code) return;
    if (this.stroke.released !== undefined || ms < this.stroke.ms || !Number.isFinite(ms)) {
      this.clear();
      return;
    }
    this.stroke.released = ms;
  }

  press(code: string, ms: number, threshold: number) {
    const prior = this.stroke;
    this.stroke = undefined;
    if (!Number.isFinite(ms) || (prior && ms < prior.ms)) return false;
    // An overlapping duplicate down starts no timing opportunity until a fresh down follows.
    if (prior?.code === code && (prior.released === undefined || ms < prior.released)) return false;
    this.stroke = { code, ms };
    return prior?.code === code && prior.released !== undefined
      && ms >= prior.released && ms - prior.released < threshold;
  }
}
