import { useEffect, useState } from 'react';
import { api } from './api';

type Timing = { median_ms: number | null; samples: number };
type LetterFeatures = {
  letter: string;
  attempted: number;
  errors: number;
  repeat_opportunities: number;
  repeats: number;
  hold: Timing;
};
type Features = {
  attempts: number;
  attempt_limit: number;
  keys: LetterFeatures[];
  transitions: { pair: string; gap: Timing }[];
  insertions: { pair: string; letter: string; count: number; opportunities: number }[];
};

const keyboard = ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'];
const percent = (count: number, total: number) =>
  new Intl.NumberFormat(undefined, { style: 'percent', maximumFractionDigits: 1 }).format(count / total);
const pairLabel = (pair: string) => `${pair[0].toUpperCase()} → ${pair[1].toUpperCase()}`;

function LetterHeatmap({ keys }: { keys: LetterFeatures[] }) {
  const [letter, setLetter] = useState<string>();
  const available = new Map(keys.map(key => [key.letter, key]));
  const mostErrors = [...keys].filter(key => key.attempted)
    .sort((a, b) => b.errors - a.errors || b.attempted - a.attempted)[0];
  const selected = (letter && available.get(letter)) || mostErrors;

  return <section className="feature-card" aria-labelledby="letter-errors">
    <h3 id="letter-errors">Letter errors</h3>
    <p>How often an expected letter was missed or mistyped, including errors you corrected. Select a key to see its count.</p>
    <div className="letter-heatmap" role="group" aria-label="Letter error rates">
      {keyboard.map(row => <div className="heatmap-row" key={row}>
        {[...row].map(letter => {
          const key = available.get(letter);
          const total = key?.attempted ?? 0;
          const errors = key?.errors ?? 0;
          const rate = total ? percent(errors, total) : '—';
          const depth = !total ? 'none' : !errors ? 'zero' : errors / total < .1 ? 'low' : errors / total < .25 ? 'mid' : 'high';
          return <button type="button" key={letter} data-depth={depth} aria-pressed={selected?.letter === letter}
            aria-label={`${letter.toUpperCase()}, ${total ? `${errors} errors in ${total} opportunities` : 'no observations'}`}
            onClick={() => setLetter(letter)}>
            <strong>{letter.toUpperCase()}</strong><span aria-hidden="true">{rate}</span>
          </button>;
        })}
      </div>)}
    </div>
    <p className="feature-note">Darker keys have higher error rates. A dash means the letter hasn’t been observed.</p>
    {selected && <p className="heatmap-detail" aria-live="polite"><strong>{selected.letter.toUpperCase()}</strong>{' '}
      {selected.attempted ? `${selected.errors} errors in ${selected.attempted} opportunities · ${percent(selected.errors, selected.attempted)}`
        : 'No observations for this letter yet.'}</p>}
  </section>;
}

function TimingChart({ id, title, description, rows }: {
  id: string;
  title: string;
  description: string;
  rows: { label: string; timing: Timing }[];
}) {
  const measured = rows.flatMap(({ label, timing }) => timing.median_ms === null ? [] :
    [{ label, ms: timing.median_ms, samples: timing.samples }]);
  const shown = measured.sort((a, b) => b.samples - a.samples || a.label.localeCompare(b.label)).slice(0, 8)
    .sort((a, b) => b.ms - a.ms);
  const max = Math.max(1, ...shown.map(row => row.ms));
  return <section className="feature-card" aria-labelledby={id}>
    <h3 id={id}>{title}</h3>
    <p>{description}</p>
    {shown.length ? <>
      <ul className="feature-bars">
        {shown.map(({ label, ms, samples }) => <li key={label}>
          <strong>{label}</strong>
          <span className="feature-bar" aria-hidden="true"><span style={{ width: `${100 * ms / max}%` }} /></span>
          <span>{Math.round(ms)} ms <small>· {samples} {samples === 1 ? 'sample' : 'samples'}</small></span>
        </li>)}
      </ul>
      <p className="feature-note">{measured.length > shown.length && 'Showing the 8 with the most samples. '}
        Longer bars mean more time. A median from a few samples can change quickly.</p>
    </> : <p className="feature-note">No timing samples yet.</p>}
  </section>;
}

function FeatureCharts({ data }: { data: Features }) {
  const repeatKeys = data.keys.filter(key => key.repeats > 0)
    .sort((a, b) => b.repeats - a.repeats || a.letter.localeCompare(b.letter));
  return <>
    <p>Based on {data.attempts} recorded {data.attempts === 1 ? 'attempt' : 'attempts'}. AdaType uses up to {data.attempt_limit} recent attempts with usable typing data.</p>
    <LetterHeatmap keys={data.keys} />
    <TimingChart id="transition-timing" title="Time between letters"
      description="The typical time from pressing the first letter to pressing the next. Measured on correctly typed adjacent letters within a word."
      rows={data.transitions.map(({ pair, gap }) => ({ label: pairLabel(pair), timing: gap }))} />
    <TimingChart id="hold-timing" title="Key hold time"
      description="The typical time from pressing a letter key to releasing it."
      rows={data.keys.map(({ letter, hold }) => ({ label: letter.toUpperCase(), timing: hold }))} />
    <section className="feature-card" aria-labelledby="extra-presses">
      <h3 id="extra-presses">Extra keypresses</h3>
      <p>These are repeat presses on letters expected once, plus extra letters detected between a correctly typed pair.</p>
      <div className="feature-tables">
        <div className="history-table">
          <table>
            <caption>Unexpected repeats</caption>
            <thead><tr><th scope="col">Key</th><th scope="col">Repeats</th><th scope="col">Opportunities</th></tr></thead>
            <tbody>{repeatKeys.length ? repeatKeys.map(key => <tr key={key.letter}>
              <th scope="row">{key.letter.toUpperCase()}</th><td>{key.repeats}</td><td>{key.repeat_opportunities}</td>
            </tr>) : <tr><td colSpan={3}>No unexpected repeats detected.</td></tr>}</tbody>
          </table>
        </div>
        <div className="history-table">
          <table>
            <caption>Extra letters between a pair</caption>
            <thead><tr><th scope="col">Pair</th><th scope="col">Extra letter</th><th scope="col">Count / pairs seen</th></tr></thead>
            <tbody>{data.insertions.length ? data.insertions.slice(0, 10).map(item => <tr key={`${item.pair}:${item.letter}`}>
              <th scope="row">{pairLabel(item.pair)}</th><td>{item.letter.toUpperCase()}</td><td>{item.count} / {item.opportunities}</td>
            </tr>) : <tr><td colSpan={3}>No extra letters detected between pairs.</td></tr>}</tbody>
          </table>
          {data.insertions.length > 10 && <p className="feature-note">Showing the 10 most frequent patterns.</p>}
        </div>
      </div>
    </section>
  </>;
}

export function TypingFeatures({ profile, onProfile }: { profile: string; onProfile: () => void }) {
  const [data, setData] = useState<Features>();
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!profile) return;
    let current = true;
    void api<Features>(`/${profile}/typing-features`).then(value => {
      if (current) setData(value);
    }).catch(() => {
      if (current) setError(true);
    });
    return () => { current = false; };
  }, [profile, retry]);

  if (!profile) return <div className="features-content">
    <p>See which letters you mistype, which pairs take longer, and where extra keypresses occur.</p>
    <p>Use a local profile with practice recording enabled to see these charts. Guest scores contain only summary metrics.</p>
    <div><button type="button" onClick={onProfile}>Manage local profile</button></div>
  </div>;
  return <div className="features-content">
    {error ? <div><p role="status">Typing features could not be loaded. Check that the AdaType API is running.</p>
      <button type="button" onClick={() => { setError(false); setRetry(value => value + 1); }}>Retry</button></div>
      : !data ? <p role="status">Loading typing features…</p>
      : data.attempts ? <FeatureCharts data={data} />
      : <p>Finish a recorded practice phrase with your physical keyboard to see the charts here. Charts use your typed attempts and will fill in as you practice.</p>}
  </div>;
}
