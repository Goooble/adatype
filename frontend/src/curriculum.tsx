import { useEffect, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { api } from './api';
import { keyboardRows, normalizeKeys, speakKey } from './curriculum_keys';
import { KeyHeatmap, KeyPicker, TransferChart } from './curriculum_visuals';
import type { KeyEvidence } from './curriculum_visuals';

type LessonMode = 'practice' | 'probe';
type Stage = 'locate' | 'combine' | 'transfer';
type Lesson = { id: string; text: string; mode: LessonMode; stage: Stage; focus: string; reason: string };
type Score = { attempted: number; correct: number; target_characters: number; skipped: boolean; mode: LessonMode };
type Model = {
  prior_successes: number;
  prior_failures: number;
  min_key_opportunities: number;
  readiness_estimate: number;
  evidence_window: number;
  evidence_window_unit?: 'scored_drills_per_key';
};
type State = {
  keys: string;
  attempts: number;
  probes: number;
  estimate: number | null;
  key_evidence: KeyEvidence[];
  lesson: Lesson | null;
  probe_history: Pick<Score, 'attempted' | 'correct' | 'target_characters'>[];
  model?: Model;
};
type AttemptResponse = { state: State; result: Score };
type Props = {
  profile: string;
  recording: boolean;
  enableProfile: () => Promise<string | undefined>;
  enableRecording: () => void;
  openPractice: () => void;
};

const stages: Record<Stage, { title: string; practice: string }> = {
  locate: {
    title: 'Find your keys',
    practice: 'Choose a comfortable reference key. Look whenever it helps and try returning to that key after each press.',
  },
  combine: {
    title: 'Combine your keys',
    practice: 'Move between your chosen keys and return to your reference point when useful. Try a short stretch without looking only if that feels comfortable.',
  },
  transfer: {
    title: 'Transfer check',
    practice: 'Use your usual technique on a fresh sequence. The check compares your results on the same key set without changing your practice model.',
  },
};

const percent = (value: number) => `${Math.round(value * 100)}%`;
const message = (error: unknown) => error instanceof Error ? error.message : 'This request did not complete. Try again.';

function KeyboardGuide({ keys, focus }: { keys: string; focus: string }) {
  return <details className="learn-guide">
    <summary>Show QWERTY key locations</summary>
    <p>Find a comfortable anchor you can return to. On many keyboards, F and J have raised marks. Another key or the keyboard edge can work. This guide shows a QWERTY layout. Use the markings on your own layout if it differs.</p>
    <p>Use the guide until the locations feel familiar. Try closing it for a few characters, then reopen it whenever useful.</p>
    <div role="group" aria-label="QWERTY letter key locations" className="learn-keyboard">
      {keyboardRows.map(row => <div className="learn-keyboard-row" key={row}>
        {[...row].map(key => <kbd key={key}
          aria-label={`${speakKey(key)}${focus.includes(key) ? ', focus' : keys.includes(key) ? ', in your key set' : ''}`}
          className={focus.includes(key) ? 'learn-key-focus' : keys.includes(key) ? 'learn-key-selected' : undefined}>
          {speakKey(key)}{focus.includes(key) && <span aria-hidden="true">•</span>}
        </kbd>)}
      </div>)}
    </div>
  </details>;
}

function Prediction({ lesson, state }: { lesson: Lesson; state: State }) {
  const focus = state.key_evidence.find(entry => entry.key === lesson.focus);
  return <section aria-labelledby="learn-prediction" className="learn-prediction">
    <h3 id="learn-prediction">{lesson.mode === 'probe' ? 'Why this check?' : 'Why this drill?'}</h3>
    <p>{lesson.reason}</p>
    {lesson.mode === 'practice' && focus && <p>
      <strong>Focus {speakKey(focus.key)}</strong>
      {' · '}{focus.opportunities
        ? `${focus.correct} correct of ${focus.opportunities} observed positions · ${percent(focus.estimate)} estimated accuracy`
        : 'No observations yet · using the starting estimate'}
    </p>}
    <details>
      <summary>How the model works</summary>
      <p>Each key has a separate estimate from scored practice. Correct attempts add positive evidence. Missed attempts add negative evidence. Scoring aligns the final text to the intended letters and ignores spaces and case. Full and partial results show how many letter positions were attempted.</p>
      {state.model && <p>For each key, the estimate is (correct + {state.model.prior_successes}) divided by (observed + {state.model.prior_successes + state.model.prior_failures}). For a given key it uses up to {state.model.evidence_window} recent scored drills that observed that key. Combination practice unlocks when at least two keys each have {state.model.min_key_opportunities} observations and an estimated accuracy of at least {percent(state.model.readiness_estimate)}.</p>}
      <p>The estimate describes intended-letter accuracy in the submitted text. AdaType does not see where you look or which hand or finger you use. Transfer checks stay out of the model.</p>
    </details>
  </section>;
}

export function Curriculum({ profile, recording, enableProfile, enableRecording, openPractice }: Props) {
  const [keys, setKeys] = useState('fj');
  const [state, setState] = useState<State>();
  const [typed, setTyped] = useState('');
  const [result, setResult] = useState<Score>();
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [blockedInput, setBlockedInput] = useState(false);
  const [profilePending, setProfilePending] = useState(false);
  const pendingStart = useRef<string | undefined>(undefined);
  const operation = useRef(0);
  const input = useRef<HTMLTextAreaElement>(null);
  const resultTitle = useRef<HTMLHeadingElement>(null);
  const composing = useRef(false);
  const endpoint = `/${profile}/curriculum`;
  const selected = normalizeKeys(keys);
  const lesson = state?.lesson;
  const savedKeys = state?.keys ?? '';
  const active = Boolean(profile && recording);
  const entered = Array.from(typed.replace(/\s/g, '')).length;
  const planned = lesson?.text.replace(/\s/g, '').length ?? 0;
  const model = state?.model;
  const combinationKeys = model && state
    ? state.key_evidence.filter(key => key.opportunities >= model.min_key_opportunities &&
      key.estimate >= model.readiness_estimate).length
    : null;

  useEffect(() => {
    const revision = ++operation.current;
    setState(undefined);
    setResult(undefined);
    setTyped('');
    setBlockedInput(false);
    setBusy(false);
    if (!profile || !recording) return;
    setBusy(true);
    setError('');
    const wanted = pendingStart.current;
    const read = wanted
      ? api<State>(`${endpoint}/lesson`, 'POST', { keys: wanted, mode: 'practice' })
      : api<State>(endpoint);
    void read.then(fresh => {
      if (operation.current !== revision) return;
      pendingStart.current = undefined;
      if (fresh.keys) setKeys(fresh.keys);
      setState(fresh);
      if (wanted) requestAnimationFrame(() => input.current?.focus());
    }).catch(failure => {
      if (operation.current !== revision) return;
      pendingStart.current = undefined;
      setError(message(failure));
    }).finally(() => {
      if (operation.current === revision) setBusy(false);
    });
    return () => { operation.current++; };
  }, [profile, recording, endpoint]);

  async function start(mode: LessonMode = 'practice') {
    if (!selected || busy || profilePending) return;
    if (!active) {
      pendingStart.current = selected;
      if (profile) {
        enableRecording();
        return;
      }
      setProfilePending(true);
      setError('');
      try {
        const identifier = await enableProfile();
        if (!identifier) {
          pendingStart.current = undefined;
          setError('The local profile could not be started. Try again or use Practice without a profile.');
        }
      } catch (failure) {
        pendingStart.current = undefined;
        setError(message(failure));
      } finally {
        setProfilePending(false);
      }
      return;
    }
    const revision = ++operation.current;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const fresh = await api<State>(`${endpoint}/lesson`, 'POST', { keys: selected, mode });
      if (operation.current !== revision) return;
      setState(fresh);
      setResult(undefined);
      setTyped('');
      setBlockedInput(false);
      requestAnimationFrame(() => input.current?.focus());
    } catch (failure) {
      if (operation.current === revision) setError(message(failure));
    } finally {
      if (operation.current === revision) setBusy(false);
    }
  }

  async function finish(skipped: boolean) {
    if (!lesson || busy || composing.current || (blockedInput && !skipped)) return;
    const revision = ++operation.current;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const response = await api<AttemptResponse>(`${endpoint}/attempt`, 'POST', {
        lesson_id: lesson.id,
        text: skipped ? '' : typed,
        skipped,
      });
      if (operation.current !== revision) return;
      setState(response.state);
      setResult(response.result);
      setTyped('');
      setBlockedInput(false);
      requestAnimationFrame(() => resultTitle.current?.focus());
    } catch (failure) {
      if (operation.current === revision) setError(message(failure));
    } finally {
      if (operation.current === revision) setBusy(false);
    }
  }

  function change(event: ChangeEvent<HTMLTextAreaElement>) {
    const kind = (event.nativeEvent as InputEvent).inputType;
    if (kind === 'insertFromPaste' || kind === 'insertFromDrop') {
      setBlockedInput(true);
      setNotice('Pasted or dropped text is excluded. Clear the field or skip this drill.');
    }
    setTyped(event.currentTarget.value);
    if (!event.currentTarget.value) {
      setBlockedInput(false);
      setNotice('');
    }
  }

  return <div className="learn-layout">
    <section className="panel learn-main" aria-labelledby="learn-title">
      <h2 id="learn-title" tabIndex={-1}>Learn touch typing</h2>
      <p>Practice the key locations you can comfortably reach using any hand or finger technique. Drills have no timer or speed target.</p>
      {lesson && state ? <>
        <div className="learn-drill">
          <h3>{stages[lesson.stage].title}</h3>
          <p>{stages[lesson.stage].practice}</p>
          <Prediction lesson={lesson} state={state} />
          <div className="prompt learn-target" id="learn-target" aria-label="Sequence to type">
            {lesson.text}
          </div>
          <KeyboardGuide keys={savedKeys} focus={lesson.focus} />
          <label htmlFor="learn-input">Type the sequence</label>
          <textarea id="learn-input" ref={input} value={typed} onChange={change}
            aria-describedby="learn-target learn-input-help"
            autoComplete="off" autoCorrect="off" autoCapitalize="none" spellCheck={false}
            maxLength={240} rows={2} readOnly={busy}
            onPaste={event => {
              event.preventDefault();
              setNotice('Paste is off for this drill. Type what you can or skip it.');
            }} onDrop={event => {
              event.preventDefault();
              setNotice('Type the sequence or skip the drill.');
            }}
            onCompositionStart={() => { composing.current = true; }}
            onCompositionEnd={() => {
              composing.current = false;
              setBlockedInput(true);
              setNotice('Composed text is excluded. Clear the field or skip this drill.');
            }} />
          <div className="drill-progress">
            <label htmlFor="drill-completion">{entered} of {planned} characters entered</label>
            <progress id="drill-completion" max={planned} value={Math.min(entered, planned)} />
          </div>
          <p id="learn-input-help" className="muted">Use your usual keyboard settings and look whenever you need to. AdaType leaves this input as you type it. Finish with the button below.</p>
          <div className="actions">
            <button className="primary" disabled={busy || !typed.trim() || blockedInput} onClick={() => void finish(false)}>
              Finish {lesson.mode === 'probe' ? 'check' : 'drill'}
            </button>
            <button disabled={busy} onClick={() => void finish(true)}>Skip {lesson.mode === 'probe' ? 'check' : 'drill'}</button>
          </div>
        </div>
      </> : <>
        {!result && <section className="learn-section" aria-labelledby="learn-keys-title">
          <h3 id="learn-keys-title">Choose reachable keys</h3>
          <p>Pick just the letters you can reach without straining. Start with one or a few and change the set whenever it helps.</p>
          <div className="actions learn-presets" aria-label="Key set examples">
            {['fj', 'asdf', 'jkl'].map(preset => <button key={preset} type="button" disabled={busy || profilePending}
              onClick={() => setKeys(preset)} aria-pressed={selected === normalizeKeys(preset)}>{[...preset.toUpperCase()].join(' ')}</button>)}
          </div>
          <KeyPicker keys={selected} onChange={setKeys} disabled={busy || profilePending} />
          <p id="learn-keys-help" className="muted" aria-live="polite">{selected ? `Selected: ${[...selected.toUpperCase()].join(' ')}` : 'Choose at least one key.'}</p>
          <details className="learn-guide">
            <summary>Enter letters instead</summary>
            <label htmlFor="learn-keys">Your letters</label>
            <input id="learn-keys" value={keys} disabled={busy || profilePending} onChange={event => setKeys(event.target.value)}
              maxLength={100} spellCheck={false} autoCapitalize="none" autoComplete="off" aria-describedby="learn-keys-help" />
          </details>
          {!active && <p>To adapt drills, AdaType saves your key set and scores in a local profile. It reads the typed text to score the drill. You can delete the profile in Practice settings.{profile && !recording && ' This also turns practice recording back on for your existing profile.'}</p>}
          <div className="actions">
            <button className="primary" disabled={busy || profilePending || !selected} onClick={() => void start()}>
              {active ? 'Start a drill' : 'Enable local learning and start'}
            </button>
            {!active && <button onClick={openPractice}>Practice without a profile</button>}
            {active && state && savedKeys === selected && savedKeys.length > 1 && (state.attempts > 0 || state.probes > 0) &&
              <button disabled={busy} onClick={() => void start('probe')}>Try a transfer check</button>}
          </div>
        </section>}
        {result && <section className="learn-section" aria-labelledby="learn-result-title">
          <h3 id="learn-result-title" ref={resultTitle} tabIndex={-1}>{result.skipped ? 'Skipped' : result.mode === 'probe' ? 'Transfer check result' : 'Drill result'}</h3>
          {!result.skipped && <p><strong>{result.correct} correct</strong> across {result.attempted} attempted letter positions of {result.target_characters}.</p>}
          <p>{result.skipped ? 'Skipping leaves your key estimates unchanged.' : result.mode === 'probe'
            ? 'This result stays separate from the evidence used to choose practice drills.'
            : 'This result updates the estimates for your current key set.'}</p>
          <div className="actions">
            <button className="primary" disabled={busy} onClick={() => void start()}>Next drill</button>
            {savedKeys.length > 1 && <button disabled={busy} onClick={() => void start('probe')}>Try a transfer check</button>}
            <button onClick={() => setResult(undefined)} disabled={busy}>Choose different keys</button>
          </div>
        </section>}
      </>}
      <p className="status" role="status">{busy || profilePending ? 'Working…' : notice}</p>
      {error && <p className="status" role="alert">{error}</p>}
    </section>
    <aside className="panel learn-progress" aria-labelledby="learn-progress-title">
      <h2 id="learn-progress-title">Your key evidence</h2>
      {state?.keys ? <>
        <p>{state.attempts} recorded {state.attempts === 1 ? 'drill' : 'drills'} on this key set.</p>
        {state.estimate !== null && <p>Model estimate across the selected set: <strong>{percent(state.estimate)}</strong>.</p>}
        {combinationKeys != null && savedKeys.length > 1 && <div className="drill-progress">
          <label htmlFor="combination-progress">{combinationKeys} of {savedKeys.length} keys meet the combination threshold</label>
          <progress id="combination-progress" max={savedKeys.length} value={combinationKeys} />
        </div>}
        <KeyHeatmap key={`heat-${savedKeys}`} evidence={state.key_evidence} />
        <h3>Transfer checks</h3>
        <TransferChart key={`transfer-${savedKeys}`} scores={state.probe_history} total={state.probes} />
        <p className="muted">{savedKeys.length === 1 ? 'Transfer checks require at least two letters so the sequence can change.' : 'Compare checks on the same key set alongside how the typing feels. Partial checks have less evidence.'}</p>
      </> : <p>Recorded drills show which key estimates have evidence. Unseen keys start with the same prior.</p>}
    </aside>
  </div>;
}
