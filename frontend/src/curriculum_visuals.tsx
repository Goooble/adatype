import { useState } from 'react';
import { keyboardRows, normalizeKeys, speakKey } from './curriculum_keys';

export type KeyEvidence = { key: string; opportunities: number; correct: number; estimate: number };
type Metric = 'observed' | 'estimate' | 'coverage';
type TransferScore = { attempted: number; correct: number; target_characters: number };

const pct = (rate: number) => `${Math.round(rate * 100)}%`;
const metricLabels: Record<Metric, string> = {
  observed: 'Observed accuracy', estimate: 'Model estimate', coverage: 'Practice volume',
};

export function KeyPicker({ keys, onChange, disabled }: {
  keys: string; onChange: (keys: string) => void; disabled: boolean;
}) {
  return <div className="visual-keyboard key-picker" role="group" aria-label="Choose reachable keys on a QWERTY keyboard">
    {keyboardRows.map(row => <div className="visual-key-row" key={row}>
      {[...row].map(key => {
        const selected = keys.includes(key);
        return <button key={key} type="button" disabled={disabled}
          aria-label={speakKey(key)} aria-pressed={selected}
          onClick={() => onChange(selected ? keys.replace(key, '') : normalizeKeys(keys + key))}>
          {speakKey(key)}{selected && <span aria-hidden="true">✓</span>}
        </button>;
      })}
    </div>)}
  </div>;
}

export function KeyHeatmap({ evidence }: { evidence: KeyEvidence[] }) {
  const [metric, setMetric] = useState<Metric>('observed');
  const [inspected, setInspected] = useState<string>();
  const byKey = new Map(evidence.map(item => [item.key, item]));
  const maxVolume = Math.max(1, ...evidence.map(item => item.opportunities));
  const detail = inspected ? byKey.get(inspected) : undefined;

  function cell(item?: KeyEvidence) {
    if (!item?.opportunities) return { label: item ? 'No observations' : 'Outside this key set', display: item ? '–' : '', level: null };
    if (metric === 'coverage') return { label: `${item.opportunities} observations`, display: String(item.opportunities), level: item.opportunities / maxVolume };
    const rate = metric === 'observed' ? item.correct / item.opportunities : item.estimate;
    return { label: pct(rate), display: pct(rate), level: rate };
  }

  return <section className="learn-heatmap" aria-labelledby="key-heatmap">
    <h3 id="key-heatmap">Key heatmap</h3>
    <div className="visual-switch" role="group" aria-label="Heatmap measure">
      {(Object.keys(metricLabels) as Metric[]).map(name => <button type="button" key={name}
        aria-pressed={metric === name} onClick={() => setMetric(name)}>{metricLabels[name]}</button>)}
    </div>
    <div className="visual-keyboard heat-keys" role="group" aria-label={metricLabels[metric] + ' by key'}>
      {keyboardRows.map(row => <div key={row} className="visual-key-row">
        {[...row].map(key => {
          const item = byKey.get(key);
          const value = cell(item);
          const shade = value.level === null ? 'none' : String(Math.min(4, Math.floor(value.level * 5)));
          return item ? <button key={key} type="button" data-heat={shade}
            aria-label={`${speakKey(key)}. ${value.label}`} aria-pressed={inspected === key}
            onClick={() => setInspected(key)}>
            <strong>{speakKey(key)}</strong><span>{value.display}</span>
          </button> : <span key={key} className="heat-unselected" aria-hidden="true">{speakKey(key)}</span>;
        })}
      </div>)}
    </div>
    <p className="heat-legend muted"><span>Light to dark</span> {metric === 'coverage' ? 'Fewer to more observations' : 'Lower to higher accuracy'} <span>–</span> No observations</p>
    <div className="visual-readout" aria-live="polite">
      {detail ? <>
        <strong>{speakKey(detail.key)}</strong>
        <p>{detail.opportunities ? `${detail.correct} of ${detail.opportunities} observed positions correct (${pct(detail.correct / detail.opportunities)}). Model estimate ${pct(detail.estimate)}.` : 'No practice observations yet.'}</p>
      </> : <p>Select a key to see its counts and estimate.</p>}
    </div>
  </section>;
}

export function TransferChart({ scores, total }: { scores: TransferScore[]; total: number }) {
  const [selected, setSelected] = useState<number>();
  const recent = scores.slice(-5);
  const offset = total - recent.length;
  const current = selected != null && selected < recent.length ? selected : recent.length - 1;
  const detail = recent[current];
  if (!detail) return <p>No completed checks for this key set.</p>;
  return <>
    <div className="transfer-bars" role="group" aria-label="Recent transfer checks. Bars show correct positions out of attempted positions.">
      {recent.map((score, index) => {
        const rate = score.attempted ? score.correct / score.attempted : 0;
        return <button type="button" key={offset + index} aria-pressed={current === index}
          aria-label={`Check ${offset + index + 1}, ${pct(rate)}, ${score.attempted} of ${score.target_characters} positions attempted`}
          onClick={() => setSelected(index)}>
          <strong>{pct(rate)}</strong>
          <span className="transfer-track" aria-hidden="true"><span style={{height: pct(rate)}} /></span>
          <span>#{offset + index + 1}</span>
        </button>;
      })}
    </div>
    <p className="visual-readout" aria-live="polite">
      Check {offset + current + 1}: {detail.correct} of {detail.attempted} attempted positions correct. {detail.target_characters} positions in the sequence.
    </p>
  </>;
}
