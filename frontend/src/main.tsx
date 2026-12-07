import { StrictMode, useEffect, useRef, useState } from 'react';
import type { ChangeEvent, KeyboardEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { ApiError, api } from './api';
import type { Completion, Exercise, KeyEvent, Metrics, Progress, Proposal } from './api';
import { clearScores, historyCsv, mergeHistory, readScores, rememberScore } from './history';
import type { HistoryEntry } from './history';
import { localMetrics } from './practice';
import { Curriculum } from './curriculum';
import { CorrectionDetails, ExerciseDetails, Methodology, ScoreDetails } from './explainability';
import { pilotCode, pilotCsv, pilotPlan } from './pilot';
import type { PilotOrder, PilotScore } from './pilot';
import './styles.css';

type Mode = 'learn' | 'practice' | 'editor' | 'progress';
type Assistance = 'off' | 'suggest' | 'automatic';
type SavedAttempt = {
  id: string;
  phrase_id: number;
  raw: string;
  final: string;
  elapsed_ms: number;
  manual_corrections: number;
  assistance_actions: number;
  assisted: boolean;
  timing_method: 'first_input';
  completion: Completion;
  finished_at_ms: number;
  events: KeyEvent[];
};
type WordSpan = { id: string; position: number; word: string };
type Edit = WordSpan & { replacement: string; explanation?: Proposal['explanation'] };

function shiftSpans<T extends WordSpan>(spans: T[], left: number, right: number, delta: number,
  width: (span: T) => number): T[] {
  return spans.flatMap(span => {
    if (span.position + width(span) <= left) return [span];
    if (span.position >= right) return [{ ...span, position: span.position + delta }];
    return [];
  });
}

const profileKey = 'adatype-profile';
const recordingKey = 'adatype-recording';
const demoKey = 'adatype-demo';
const guestRecordingKey = 'adatype-guest-scores';
const practicePreference = (name: string) => `adatype-practice-${name}`;

function readPreference(name: string) {
  try {
    return localStorage.getItem(practicePreference(name));
  } catch {
    return null;
  }
}

function savePreference(name: string, value: string) {
  try {
    localStorage.setItem(practicePreference(name), value);
  } catch {
    // The selection still applies in the current tab.
  }
}
const starter: Exercise[] = [
  { id: 0, text: 'a robin landed near the garden gate', reason: 'Calibration' },
  { id: 1, text: 'two small boats drifted across the bay', reason: 'Calibration' },
  { id: 2, text: 'the quiet dog waited by the window', reason: 'Calibration' },
];

function configuredAssistance(hasProfile: boolean): Assistance {
  const preference = readPreference('assistance');
  if (preference === 'off' || preference === 'suggest' || preference === 'automatic') return preference;
  return hasProfile ? 'suggest' : 'off';
}

function normalizeAvoid(value: string) {
  return [...new Set(value.toLowerCase().replace(/[^a-z]/g, ''))].join('');
}

function Score({ metrics, timed = true }: { metrics: Metrics; timed?: boolean }) {
  return <dl className="score">
    <div><dt>Effective speed</dt><dd>{timed ? <>{metrics.effective_wpm.toFixed(1)} <small>WPM</small></> : '—'}</dd></div>
    <div><dt>Character error rate</dt><dd>{(metrics.cer * 100).toFixed(1)}<small>%</small></dd></div>
    <div><dt>Manual corrections</dt><dd>{metrics.manual_corrections}</dd></div>
  </dl>;
}

function App({ pilot }: { pilot?: { code: string; order: PilotOrder } }) {
  const [plan] = useState(() => pilot ? pilotPlan(pilot.order) : []);
  const [pilotIndex, setPilotIndex] = useState(0);
  const [pilotScores, setPilotScores] = useState<PilotScore[]>([]);
  const [pilotDone, setPilotDone] = useState(false);
  const correctionUnavailable = useRef(false);
  const [profile, setProfile] = useState(() => pilot ? '' : localStorage.getItem(profileKey) || '');
  const [demoProfile, setDemoProfile] = useState(() => !pilot && localStorage.getItem(demoKey) === 'on');
  const [recording, setRecording] = useState(() => !pilot && localStorage.getItem(recordingKey) !== 'off');
  const [guestRecording, setGuestRecording] = useState(() => !pilot && localStorage.getItem(guestRecordingKey) !== 'off');
  const [mode, setMode] = useState<Mode>(() => pilot || new URLSearchParams(window.location.search).get('view') === 'practice'
    ? 'practice' : 'learn');
  const [learnOpened, setLearnOpened] = useState(mode === 'learn');
  const [exercise, setExercise] = useState<Exercise>(plan[0] ?? starter[0]);
  const [text, setText] = useState('');
  const [liveElapsed, setLiveElapsed] = useState(0);
  const [started, setStarted] = useState(false);
  const [paused, setPaused] = useState(false);
  const [assistance, setAssistance] = useState<Assistance>(() => pilot ? 'off' : configuredAssistance(Boolean(profile)));
  const [suppress, setSuppress] = useState(() => !pilot && readPreference('repeat') === 'on');
  const [enterFinishes, setEnterFinishes] = useState(() => Boolean(pilot) || readPreference('enter') !== 'off');
  const [showSpeed, setShowSpeed] = useState(() => Boolean(pilot) || readPreference('live-speed') === 'on');
  const [strategy, setStrategy] = useState(() => {
    const value = pilot ? null : readPreference('strategy');
    return value === 'fixed' || value === 'weak' ? value : 'adaptive';
  });
  const [avoid, setAvoid] = useState(() => pilot ? '' : normalizeAvoid(readPreference('avoid') ?? ''));
  const [restartConfirm, setRestartConfirm] = useState(false);
  const [result, setResult] = useState<Metrics>();
  const [savedAttempt, setSavedAttempt] = useState<SavedAttempt>();
  const [pasted, setPasted] = useState(false);
  const [progress, setProgress] = useState<HistoryEntry[]>([]);
  const [candidate, setCandidate] = useState<Edit>();
  const [undo, setUndo] = useState<Edit>();
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const operation = useRef(0);
  const corrections = useRef(0);
  const assistanceActions = useRef(0);
  const events = useRef<KeyEvent[]>([]);
  const edits = useRef<Edit[]>([]);
  const pending = useRef<WordSpan[]>([]);
  const assisted = useRef(false);
  const timer = useRef({ start: 0, previous: 0 });
  const firstKey = useRef<KeyEvent | null>(null);
  const completed = useRef(false);
  const usedPaste = useRef(false);
  const nextButton = useRef<HTMLButtonElement>(null);
  const restartButton = useRef<HTMLButtonElement>(null);
  const restartCancel = useRef<HTMLButtonElement>(null);
  const workspaceTitle = useRef<HTMLHeadingElement>(null);
  const attempt = useRef(crypto.randomUUID());
  const field = useRef<HTMLTextAreaElement>(null);
  const current = useRef('');
  const inputEpoch = useRef(0);
  const composing = useRef(false);
  const consenting = Boolean(profile) && recording;

  useEffect(() => {
    if (!showSpeed || !started || paused || result || mode !== 'practice') return;
    const interval = window.setInterval(() => {
      const { start, previous } = timer.current;
      setLiveElapsed(previous + (start ? performance.now() - start : 0));
    }, 250);
    return () => window.clearInterval(interval);
  }, [showSpeed, started, paused, result, mode]);

  function focusTyping() {
    requestAnimationFrame(() => field.current?.focus());
  }

  function elapsed() {
    const clock = timer.current;
    return clock.previous + (clock.start ? performance.now() - clock.start : 0);
  }

  function record(kind: KeyEvent['kind'], key: string, repeat = false) {
    if (mode === 'practice' && consenting && timer.current.start && !completed.current
      && (!composing.current || kind === 'boundary') && events.current.length < 4000) {
      events.current.push({ kind, key: key.slice(0, 32), ms: elapsed(), repeat });
    }
  }

  function cancelCorrections() {
    inputEpoch.current++;
    pending.current = [];
  }

  function put(value: string) {
    current.current = value;
    setText(value);
  }

  function reset() {
    cancelCorrections();
    put('');
    timer.current = { start: 0, previous: 0 };
    firstKey.current = null;
    completed.current = false;
    usedPaste.current = false;
    composing.current = false;
    setPasted(false);
    setRestartConfirm(false);
    setSavedAttempt(undefined);
    setLiveElapsed(0);
    attempt.current = crypto.randomUUID();
    events.current = [];
    edits.current = [];
    assisted.current = false;
    corrections.current = 0;
    correctionUnavailable.current = false;
    assistanceActions.current = 0;
    setStarted(false);
    setPaused(false);
    setResult(undefined);
    setCandidate(undefined);
    setUndo(undefined);
  }

  async function next(id = profile, skip = exercise.id) {
    const request = ++operation.current;
    setBusy(true);
    setStatus('');
    try {
      const params = new URLSearchParams({ strategy, avoid, skip: String(skip) });
      const available = starter.filter(item => ![...avoid].some(key => item.text.includes(key)));
      const guestExercise = available.find(item => item.id > skip) ?? available[0];
      let chosen: Exercise | undefined = guestExercise;
      if (id) {
        try {
          chosen = await api<Exercise>(`/${id}/exercise?${params}`);
        } catch (error) {
          if (!guestExercise || (error instanceof ApiError && error.status === 422)) throw error;
          chosen = { ...guestExercise, reason: 'Offline practice' };
          setStatus('Profile exercises are unavailable. You can keep practicing with sample phrases.');
        }
      }
      if (!chosen) throw new Error('No sample phrase fits the selected letters.');
      if (operation.current !== request) return;
      reset();
      setExercise(chosen);
      requestAnimationFrame(() => field.current?.focus());
    } catch (error) {
      if (operation.current === request) setStatus(error instanceof Error ? error.message : 'Could not load a prompt.');
    } finally {
      if (operation.current === request) setBusy(false);
    }
  }

  async function enable(demo = false) {
    setBusy(true);
    try {
      const response = await api<{ id: string }>(demo ? '?demo=true' : '', 'POST');
      localStorage.setItem(profileKey, response.id);
      localStorage.setItem(demoKey, demo ? 'on' : 'off');
      setDemoProfile(demo);
      setProfile(response.id);
      setPracticeRecording(true);
      cancelCorrections();
      setAssistance(configuredAssistance(true));
      setStatus(demo ? 'Sample profile loaded with four simulated attempts.' : 'Local recording is enabled for practice.');
      if (mode === 'progress') await loadProgress(response.id);
      return response.id;
    } catch {
      setStatus('Could not create a profile. You can still practice without recording.');
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm('Delete this local profile and all saved practice history?')) return;
    setBusy(true);
    try {
      await api(`/${profile}`, 'DELETE');
      localStorage.removeItem(profileKey);
      localStorage.removeItem(recordingKey);
      localStorage.removeItem(demoKey);
      clearScores(profile);
      setDemoProfile(false);
      setProfile('');
      setProgress(mergeHistory([], readScores('')));
      cancelCorrections();
      setAssistance(configuredAssistance(false));
      setStatus('Local profile deleted.');
    } catch {
      setStatus('The profile could not be deleted. Try again when the API is available.');
    } finally {
      setBusy(false);
    }
  }

  function setPracticeRecording(value: boolean) {
    localStorage.setItem(recordingKey, value ? 'on' : 'off');
    setRecording(value);
  }

  function resume() {
    timer.current.start = performance.now();
    setPaused(false);
    requestAnimationFrame(() => field.current?.focus());
  }

  function recordTextEntry(value: string, inputType: string, composingText: boolean) {
    if (mode !== 'practice' || composingText || paused || completed.current) return;
    if (inputType === 'insertFromPaste' || inputType === 'insertFromDrop') {
      usedPaste.current = true;
      setPasted(true);
    }
    if (!started && !timer.current.start && value.length && !inputType.startsWith('delete')) {
      timer.current.start = performance.now();
      setStarted(true);
      if (consenting && firstKey.current && inputType === 'insertText') events.current.push(firstKey.current);
    }
    firstKey.current = null;
    record('edit', inputType);
    if (inputType === 'insertFromPaste' || inputType === 'insertFromDrop') record('boundary', 'paste');
    if (inputType === 'insertCompositionText') record('boundary', 'composition');
  }

  function pause() {
    cancelCorrections();
    record('boundary', 'pause');
    const activeMs = elapsed();
    timer.current = { start: 0, previous: activeMs };
    setLiveElapsed(activeMs);
    setCandidate(undefined);
    setPaused(true);
  }

  function reportFeedback(edit: Edit, accepted: boolean) {
    if (mode !== 'practice' || !consenting || usedPaste.current) return;
    void api(`/${profile}/feedback`, 'PUT', {
      id: edit.id, original: edit.word, replacement: edit.replacement, accepted,
    }).catch(() => setStatus('The correction preference could not be saved.'));
  }

  function updateSpans(left: number, right: number, delta: number) {
    edits.current = shiftSpans(edits.current, left, right, delta, edit => edit.replacement.length);
    pending.current = shiftSpans(pending.current, left, right, delta, edit => edit.word.length);
  }

  function replaceWord(position: number, original: string, replacement: string) {
    const value = current.current;
    const end = position + original.length;
    if (value.slice(position, end) !== original) return false;
    const delta = replacement.length - original.length;
    const updated = value.slice(0, position) + replacement + value.slice(end);
    const input = field.current;
    if (input && document.activeElement === input) {
      const adjust = (index: number) => index >= end ? index + delta : Math.min(index, position + replacement.length);
      const selection = [adjust(input.selectionStart), adjust(input.selectionEnd)] as const;
      requestAnimationFrame(() => {
        if (document.activeElement === input && current.current === updated) input.setSelectionRange(...selection);
      });
    }
    updateSpans(position, end, delta);
    put(updated);
    return true;
  }

  function apply(edit: Edit, confirmed: boolean) {
    if (!replaceWord(edit.position, edit.word, edit.replacement)) return;
    edits.current.push(edit);
    assistanceActions.current++;
    assisted.current = true;
    setCandidate(undefined);
    setUndo(edit);
    if (confirmed) reportFeedback(edit, true);
  }

  function undoCorrection(edit: Edit) {
    if (!replaceWord(edit.position, edit.replacement, edit.word)) return;
    corrections.current++;
    setUndo(edits.current.at(-1));
    reportFeedback(edit, false);
  }

  function change(event: ChangeEvent<HTMLTextAreaElement>) {
    const native = event.nativeEvent as InputEvent;
    const before = current.current;
    const value = event.target.value;
    let left = 0;
    while (left < Math.min(before.length, value.length) && before[left] === value[left]) left++;
    let trailing = 0;
    while (trailing < Math.min(before.length, value.length) - left
      && before[before.length - trailing - 1] === value[value.length - trailing - 1]) trailing++;
    const right = before.length - trailing;
    const delta = value.length - before.length;
    updateSpans(left, right, delta);
    setUndo(edits.current.at(-1));
    setCandidate(undefined);
    put(value);
    if (restartConfirm) setRestartConfirm(false);
    if (native.inputType?.startsWith('delete')) corrections.current++;
    recordTextEntry(value, native.inputType || 'input', native.isComposing || composing.current);
    if (native.inputType !== 'insertText' || native.isComposing || composing.current
      || assistance === 'off' || event.target.selectionEnd !== value.length || !/\s$/.test(value)) return;
    const end = value.trimEnd();
    const match = end.match(/(?:^|[^A-Za-z])([A-Za-z]{2,24})$/);
    if (!match) return;
    const word = match[1];
    const position = end.length - word.length;
    const previous = end.slice(0, position).trimEnd().match(/[A-Za-z]{1,24}$/)?.[0] ?? '';
    if ((/\s$/.test(before) && before.trimEnd() === end)
      || pending.current.some(span => span.position === position && span.word === word)) return;
    const epoch = inputEpoch.current;
    const id = crypto.randomUUID();
    pending.current.push({ id, position, word });
    void api<Proposal | null>(profile ? `/${profile}/correction` : '/correction', 'POST', { word, previous }).then(proposal => {
      const span = pending.current.find(item => item.id === id);
      if (!span || !proposal || epoch !== inputEpoch.current) return;
      const end = span.position + word.length;
      if (!/\s/.test(current.current.charAt(end))) return;
      const edit = { ...span, replacement: proposal.replacement, explanation: proposal.explanation };
      if (assistance === 'automatic' && proposal.automatic) apply(edit, false);
      else if (!current.current.slice(end).trim()) setCandidate(edit);
    }).catch(() => {
      if (epoch === inputEpoch.current) {
        correctionUnavailable.current = true;
        setStatus('Suggestions are unavailable. Your text is still here.');
      }
    }).finally(() => {
      pending.current = pending.current.filter(item => item.id !== id);
    });
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (mode === 'practice' && event.key === 'Enter' && !event.nativeEvent.isComposing && !composing.current) {
      event.preventDefault();
      if (enterFinishes && !event.repeat && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
        finish();
      }
      return;
    }
    if (!started && event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey
      && !event.repeat && !event.nativeEvent.isComposing) {
      firstKey.current = { kind: 'down', key: event.key, ms: 0 };
    }
    if (!event.nativeEvent.isComposing) record('down', event.key, event.repeat);
    if (suppress && event.repeat && !event.nativeEvent.isComposing && !composing.current
      && /^[a-z]$/i.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      assisted.current = true;
    }
  }

  async function saveAttempt(payload: SavedAttempt) {
    setBusy(true);
    setStatus('Saving attempt…');
    try {
      const metrics = await api<Metrics>(`/${profile}/attempts`, 'POST', payload);
      setSavedAttempt(undefined);
      setResult(metrics);
      setStatus('Attempt saved.');
    } catch {
      const inBrowser = readScores(profile).some(score => score.attempt_id === payload.id);
      setStatus(inBrowser
        ? 'Score saved in this browser. Select Retry save to update your profile.'
        : 'Could not save the attempt. Select Retry save to try again.');
    } finally {
      setBusy(false);
    }
  }

  function finish() {
    const value = current.current;
    const completion: Completion = 'manual';
    const output = value.trim();
    if (!output || completed.current || busy || composing.current) return;
    const activeElement = document.activeElement;
    const restoreFocus = activeElement === field.current || activeElement?.id === 'finish-attempt';
    completed.current = true;
    cancelCorrections();
    const duration = Math.max(1, Math.round(elapsed()));
    timer.current = { start: 0, previous: duration };
    setCandidate(undefined);
    const metrics = localMetrics(exercise.text, output, duration, corrections.current);
    setResult(metrics);
    if (restoreFocus) requestAnimationFrame(() => nextButton.current?.focus());
    if (pilot) {
      const score: PilotScore = usedPaste.current
        ? { exercise: plan[pilotIndex], outcome: 'pasted', correctionUnavailable: correctionUnavailable.current }
        : { exercise: plan[pilotIndex], outcome: 'scored', elapsed: duration, metrics,
            correctionUnavailable: correctionUnavailable.current };
      setPilotScores(previous => [...previous, score]);
      setStatus(usedPaste.current ? 'Pasted text is excluded from pilot scoring.' : '');
      return;
    }
    if (usedPaste.current) {
      setStatus('Pasted text is excluded from speed scoring and practice history.');
      return;
    }
    const finishedAt = Date.now();
    const keepScore = profile ? consenting : guestRecording;
    const stored = keepScore && rememberScore(profile, {
      ...metrics,
      attempt_id: attempt.current,
      finished_at_ms: finishedAt,
      assisted: assisted.current,
      timing_method: 'first_input',
      completion,
    });
    if (!consenting) {
      setStatus(stored ? 'Score saved in this browser.'
        : keepScore ? 'This browser could not save your score.' : 'Score saving is off for this attempt.');
      return;
    }
    const raw = [...edits.current].sort((a, b) => b.position - a.position).reduce((input, edit) =>
      input.slice(0, edit.position) + edit.word + input.slice(edit.position + edit.replacement.length), value).trim();
    const payload: SavedAttempt = {
      id: attempt.current, phrase_id: exercise.id, raw, final: output, elapsed_ms: duration,
      manual_corrections: corrections.current, assisted: assisted.current,
      assistance_actions: assistanceActions.current,
      timing_method: 'first_input', completion, finished_at_ms: finishedAt, events: [...events.current],
    };
    setSavedAttempt(payload);
    void saveAttempt(payload);
  }

  async function switchMode(nextMode: Mode) {
    if (mode === nextMode) return;
    if (current.current && !result && !window.confirm('Leave this screen and discard the current text?')) return;
    setStatus('');
    reset();
    if (nextMode === 'learn') setLearnOpened(true);
    setMode(nextMode);
    requestAnimationFrame(() => {
      if (nextMode === 'learn') document.getElementById('learn-title')?.focus();
      else workspaceTitle.current?.focus();
    });
    if (nextMode === 'progress') await loadProgress();
  }

  async function loadProgress(id = profile) {
    const browserHistory = [...readScores(''), ...(id ? readScores(id) : [])];
    setProgress(mergeHistory([], browserHistory));
    if (!id) return;
    const request = ++operation.current;
    setBusy(true);
    try {
      const response = await api<Progress[]>(`/${id}/progress`);
      if (operation.current === request) setProgress(mergeHistory(response, browserHistory));
    } catch {
      setStatus('Profile history could not be loaded. Scores saved in this browser are still available.');
    } finally {
      if (operation.current === request) setBusy(false);
    }
  }

  function nextPilot(skip: boolean) {
    if (skip) {
      cancelCorrections();
      const score: PilotScore = { exercise: plan[pilotIndex], outcome: 'skipped',
        correctionUnavailable: correctionUnavailable.current };
      setPilotScores(previous => [...previous, score]);
    }
    const nextExercise = plan[pilotIndex + 1];
    reset();
    setStatus('');
    if (!nextExercise) {
      setPilotDone(true);
      requestAnimationFrame(() => nextButton.current?.focus());
      return;
    }
    setPilotIndex(pilotIndex + 1);
    setExercise(nextExercise);
    setAssistance(nextExercise.condition);
    requestAnimationFrame(() => field.current?.focus());
  }

  function exportScores() {
    const csv = pilot ? pilotCsv(pilot.code, pilot.order, pilotScores) : historyCsv(progress);
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = pilot ? `adatype-pilot-${pilot.code}.csv` : 'adatype-scores.csv';
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const isPractice = mode === 'practice';
  const liveWpm = !pasted && liveElapsed >= 1000 ? Math.round(text.trim().length * 12000 / liveElapsed) : null;
  return (
    <main onKeyDownCapture={event => {
      if (event.repeat && (event.key === 'Enter' || event.key === ' ') && event.target instanceof HTMLButtonElement) {
        event.preventDefault();
      }
    }}>
      <header>
        <div className="brand"><span className="mark" aria-hidden="true">Aa</span><h1>AdaType</h1></div>
        {!pilot && <nav aria-label="Workspace">
          {([['learn', 'Learn'], ['practice', 'Practice'], ['editor', 'Free typing'], ['progress', 'Progress']] as const).map(([id, name]) =>
            <button key={id} aria-current={mode === id ? 'page' : undefined} disabled={busy} onClick={() => void switchMode(id)}>
              {name}
            </button>
          )}
        </nav>}
      </header>
      {learnOpened && !pilot && <div hidden={mode !== 'learn'}>
        <Curriculum profile={profile} recording={recording} enableProfile={() => enable()}
          enableRecording={() => setPracticeRecording(true)} openPractice={() => void switchMode('practice')} />
      </div>}
      {mode !== 'learn' && <div className="workspace">
        <section className="panel" aria-labelledby="workspace-title">
          <h2 id="workspace-title" ref={workspaceTitle} tabIndex={-1}>{pilot ? 'Supervised usability pilot' : isPractice ? 'Typing practice' :
            mode === 'editor' ? 'Free typing' : 'Your progress'}</h2>
          {mode === 'progress' && demoProfile && <p className="muted">This profile includes simulated practice history.</p>}
          {pilotDone ? <>
            <p>Session complete. Download the scores to share with the facilitator.</p>
            <button ref={nextButton} className="primary" onClick={exportScores}>Download pilot scores</button>
          </> : mode === 'progress' ? (
            progress.length ? <>
              <button disabled={busy} onClick={exportScores}>Export scores (CSV)</button>
              <p className="muted">Scores are grouped by whether a correction or repeat filter actually changed the input.</p>
              {([false, true] as const).map(applied => {
              const label = applied ? 'Assistance applied' : 'No assistance applied';
              const group = progress.filter(attempt => attempt.assisted === applied);
              const latest = group.at(-1);
              const prior = group.slice(0, -1);
              const baseline = prior.find(attempt => (attempt.timing_method ?? null) === (latest?.timing_method ?? null));
              const mixedTiming = prior.some(attempt => (attempt.timing_method ?? null) !== (latest?.timing_method ?? null));
              return <section className="history" key={label}><h3>{label}</h3>
                {latest ? <><p>{group.length} saved {group.length === 1 ? 'attempt' : 'attempts'} · latest result</p>
                  <Score metrics={latest} />
                  {baseline && <p>Your first comparable attempt was {baseline.effective_wpm.toFixed(1)} WPM
                    {' '}with {(baseline.cer * 100).toFixed(1)}% character error rate.</p>}
                  {mixedTiming && <p className="muted">Speed comparisons use attempts measured the same way.</p>}
                  <div className="history-table">
                    <table>
                      <caption>Recent {label.toLowerCase()} attempts</caption>
                      <thead><tr><th scope="col">Finished</th><th scope="col">WPM</th><th scope="col">Error rate</th>
                        <th scope="col">Saved in</th></tr></thead>
                      <tbody>{group.slice(-10).reverse().map((entry, index) =>
                        <tr key={entry.attempt_id ?? index}>
                          <td>{entry.finished_at_ms ? new Date(entry.finished_at_ms).toLocaleString() : entry.timing_method === 'simulated' ? 'Sample' : 'Earlier'}</td>
                          <td>{entry.effective_wpm.toFixed(1)}</td><td>{(entry.cer * 100).toFixed(1)}%</td>
                          <td>{entry.source === 'profile' ? 'Profile' : 'This browser'}</td>
                        </tr>
                      )}</tbody>
                    </table>
                  </div></> :
                  <p>No attempts in this mode yet.</p>}
              </section>;
              })}
            </> : <p>{busy ? 'Loading practice history…' : 'Complete a scored practice attempt to see your results here.'}</p>
          ) : <>
            {isPractice && <div className="prompt">
              <p className="muted">{exercise.reason}</p>
              {exercise.estimated_seconds != null && <p className="muted">About {Math.max(1, Math.round(exercise.estimated_seconds))} seconds at your recent pace</p>}
              <p id="prompt-text">{exercise.text}</p>
              {exercise.reason === 'Calibration' && <p className="muted">Type at your usual pace. Calibration gives you a baseline for speed and accuracy.</p>}
              {!pilot && <ExerciseDetails exercise={exercise} />}
            </div>}
            {isPractice && showSpeed && started && !result && <p className="live-speed">
              <strong>{liveWpm === null ? '—' : liveWpm} WPM</strong>{' '}
              <span className="muted">{pasted ? 'Pasted attempt is unscored for speed' : 'Live speed before accuracy adjustment'}{paused ? ' · paused' : ''}</span>
            </p>}
            {mode === 'editor' && <p>Try the same word correction on your own writing, without a practice prompt or score.</p>}
            <label htmlFor="typing">{isPractice ? 'Type the phrase above' : 'Your text'}</label>
            {isPractice && <p id="timing-help" className="muted setting-help">
              Timing starts when you type. {pilot ? 'Press Enter when you’re ready to finish.' :
                enterFinishes ? 'Press Enter or choose Finish attempt when you’re ready.' : 'Choose Finish attempt when you’re ready.'}
              {paused && ' Practice paused.'}
            </p>}
            <textarea id="typing" ref={field} value={text} onChange={change} onKeyDown={keyDown}
              onKeyUp={event => {
                firstKey.current = null;
                if (!event.nativeEvent.isComposing) record('up', event.key);
              }}
              onBlur={() => { firstKey.current = null; record('boundary', 'blur'); }}
              onCompositionStart={() => { composing.current = true; record('boundary', 'composition'); }}
              onCompositionEnd={event => {
                composing.current = false;
                recordTextEntry(event.currentTarget.value, 'insertCompositionText', false);
              }}
              aria-describedby={isPractice ? 'prompt-text timing-help' : 'editor-note'}
              placeholder="Start typing here"
              maxLength={isPractice ? 240 : undefined} spellCheck={false} autoComplete="off" autoCorrect="off"
              readOnly={isPractice && (paused || Boolean(result) || busy)} />
            {!isPractice && <p id="editor-note" className="muted">This text stays in this tab. With suggestions enabled, the current and preceding words are processed by the local API.</p>}
            <p className="sr-only" role="status">{candidate ? `Suggestion available for ${candidate.word}.` : ''}</p>
            {candidate && <div className="correction">
              <div className="actions">
                <button onClick={() => { apply(candidate, true); focusTyping(); }}>Use “{candidate.replacement}”</button>
                <button onClick={() => { reportFeedback(candidate, false); setCandidate(undefined); focusTyping(); }}>Keep “{candidate.word}”</button>
              </div>
              {!pilot && <CorrectionDetails explanation={candidate.explanation} />}
            </div>}
            {undo && !result && <div className="correction">
              <button onClick={() => { undoCorrection(undo); focusTyping(); }}>Undo correction to “{undo.replacement}”</button>
              {!pilot && !candidate && <CorrectionDetails explanation={undo.explanation} />}
            </div>}
            {isPractice && <div className="actions">
              {result ? <>
                <button ref={nextButton} className="primary" aria-disabled={busy} onClick={() => {
                  if (!busy) pilot ? nextPilot(false) : void next();
                }}>{pilot && pilotIndex + 1 === plan.length ? 'Finish session' : 'Next phrase'}</button>
                {savedAttempt && !busy && <button onClick={() => void saveAttempt(savedAttempt)}>Retry save</button>}
              </> : <>
                {!pilot && <button id="finish-attempt" className="primary" disabled={busy || !text.trim()}
                  onClick={finish}>Finish attempt</button>}
                {started && <button disabled={busy} onClick={paused ? resume : pause}>{paused ? 'Resume' : 'Pause'}</button>}
                {pilot ? <button disabled={busy} onClick={() => nextPilot(true)}>Skip phrase</button> :
                  <button ref={restartButton} disabled={busy} aria-expanded={started ? restartConfirm : undefined}
                    aria-controls={started ? 'restart-confirmation' : undefined} onClick={() => {
                      if (!started) {
                        void next();
                        return;
                      }
                      setRestartConfirm(true);
                      requestAnimationFrame(() => restartCancel.current?.focus());
                    }}>{started ? 'Restart' : 'Skip phrase'}</button>}
              </>}
            </div>}
            {isPractice && !pilot && started && !result && <div id="restart-confirmation" className="restart-confirmation"
              hidden={!restartConfirm} aria-labelledby="restart-question" role="group">
              <p id="restart-question">Restart this attempt and clear what you typed?</p>
              <div className="actions">
                <button ref={restartCancel} onClick={() => {
                  setRestartConfirm(false);
                  restartButton.current?.focus();
                }}>Keep typing</button>
                <button onClick={() => { reset(); setStatus('Attempt restarted.'); focusTyping(); }}>Clear and restart</button>
              </div>
            </div>}
            {result && <section className="attempt-result" aria-label="Attempt results"><h3>Attempt complete</h3>
              <Score metrics={result} timed={!pasted} />{!pilot && <ScoreDetails />}
            </section>}
          </>}
          <p role="status" className="status">{status}</p>
        </section>
        {pilot ? <aside className="panel settings" aria-labelledby="pilot-title">
          <h2 id="pilot-title">Pilot session</h2>
          <p>{pilotDone ? 'Completed session' : `Phrase ${pilotIndex + 1} of ${plan.length}`}</p>
          <p>Word suggestions are {assistance === 'suggest' ? 'on' : 'off'} for this phrase.</p>
          <p>You can pause, skip a phrase, or stop at any point. Scores stay in this tab until you download them.</p>
          {!pilotDone && <button disabled={!pilotScores.length} onClick={exportScores}>Download partial scores</button>}
          <p><a href={window.location.pathname + '?view=practice'}>Exit to ordinary practice</a></p>
        </aside> : <aside className="panel settings" aria-labelledby="settings-title">
          <h2 id="settings-title">Practice settings</h2>
          <label htmlFor="assistance">Word correction</label>
          <select id="assistance" aria-describedby="assistance-help" value={assistance} disabled={busy}
            onChange={event => {
              const value = event.target.value as Assistance;
              cancelCorrections();
              setCandidate(undefined);
              setAssistance(value);
              savePreference('assistance', value);
            }}>
            <option value="off">Off</option><option value="suggest">Suggest changes</option>
            <option value="automatic">Apply high-confidence changes</option>
          </select>
          <p id="assistance-help" className="muted setting-help">Choose whether AdaType leaves words alone, offers suggestions, or applies high-confidence changes after a space. You can undo an applied change. Guest correction uses a general model. A profile can personalize it from your practice.</p>
          <label className="checkbox"><input type="checkbox" checked={suppress} aria-describedby="repeat-help"
            onChange={event => {
              setSuppress(event.target.checked);
              savePreference('repeat', event.target.checked ? 'on' : 'off');
            }} /> Ignore held-key repeats</label>
          <p id="repeat-help" className="muted setting-help">Filters repeated letters from an extended key hold. Two separate presses still work.</p>
          <label className="checkbox"><input type="checkbox" checked={enterFinishes} aria-describedby="enter-help"
            onChange={event => {
              setEnterFinishes(event.target.checked);
              savePreference('enter', event.target.checked ? 'on' : 'off');
            }} /> Enter finishes the attempt</label>
          <p id="enter-help" className="muted setting-help">Turn this off if Enter is easy to press by accident. The Finish attempt button stays available.</p>
          <label className="checkbox"><input type="checkbox" checked={showSpeed} aria-describedby="speed-help"
            onChange={event => {
              setShowSpeed(event.target.checked);
              savePreference('live-speed', event.target.checked ? 'on' : 'off');
            }} /> Show speed while typing</label>
          <p id="speed-help" className="muted setting-help">Your speed is still shown after each scored attempt.</p>
          <label htmlFor="strategy">Next practice phrase</label>
          <select id="strategy" aria-describedby="strategy-help" value={strategy} onChange={event => {
            const value = event.target.value;
            setStrategy(value === 'fixed' || value === 'weak' ? value : 'adaptive');
            savePreference('strategy', value);
          }}>
            <option value="adaptive">Adaptive practice</option><option value="fixed">Fixed practice</option>
            <option value="weak">Practice difficult keys</option>
          </select>
          <p id="strategy-help" className="muted setting-help">Adaptive balances difficult letters and transitions with your recent pace. Fixed follows the prompt order. Difficult keys focuses on letter errors.</p>
          <label htmlFor="avoid">Letters to avoid</label>
          <input id="avoid" aria-describedby="avoid-help" value={avoid} onChange={event => {
            const value = normalizeAvoid(event.target.value);
            setAvoid(value);
            savePreference('avoid', value);
          }} />
          <p id="avoid-help" className="muted setting-help">Exclude these letters from future prompts.</p>
          <Methodology />
          <div className="profile">
            <h3>{demoProfile ? 'Sample profile' : 'Local profile'}</h3>
            <p className="muted">{profile ? 'Saved practice summaries personalize your sessions. A copy of each new score also stays in this browser.' :
              'Guest practice can save scores in this browser. Enable a local profile for adaptive practice and personalized correction.'}</p>
            {profile ? <>
              <label className="checkbox"><input type="checkbox" checked={recording}
                disabled={busy || (isPractice && started && !result)}
                onChange={event => setPracticeRecording(event.target.checked)} /> Record practice and save results</label>
              <button disabled={busy || (isPractice && started && !result)} onClick={() => void remove()}>Delete profile</button>
            </> :
              <>
                <label className="checkbox"><input type="checkbox" checked={guestRecording}
                  disabled={busy || (isPractice && started && !result)}
                  onChange={event => {
                    const enabled = event.target.checked;
                    localStorage.setItem(guestRecordingKey, enabled ? 'on' : 'off');
                    setGuestRecording(enabled);
                  }} /> Save guest scores in this browser</label>
                <div className="actions">
                  <button disabled={busy || (isPractice && started && !result)} onClick={() => void enable()}>Enable local profile</button>
                  <button disabled={busy || (isPractice && started && !result)} onClick={() => void enable(true)}>Load sample profile</button>
                </div>
              </>}
            {mode === 'progress' && readScores('').length > 0 && <button className="clear-scores" disabled={busy} onClick={() => {
              if (!window.confirm('Clear all guest scores saved in this browser?')) return;
              clearScores('');
              void loadProgress();
            }}>Clear guest scores</button>}
          </div>
        </aside>}
      </div>}
    </main>
  );
}

function PilotEntry({ order }: { order: PilotOrder }) {
  const [code, setCode] = useState('');
  const [approved, setApproved] = useState(false);
  const [start, setStart] = useState(false);
  if (start) return <App pilot={{ code, order }} />;
  return <main><section className="panel" aria-labelledby="pilot-start">
    <h1 id="pilot-start">AdaType usability pilot</h1>
    <p>This session uses a facilitator-assigned code and keeps scores in this tab. When word suggestions are
      enabled, the local API processes the current word and its preceding word. A download contains only
      scores and trial labels.</p>
    <form onSubmit={event => { event.preventDefault(); if (approved && pilotCode.test(code)) setStart(true); }}>
      <label htmlFor="pilot-code">Assigned participant code</label>
      <input id="pilot-code" value={code} maxLength={24} autoComplete="off"
        onChange={event => setCode(event.target.value.trim())} required />
      <p className="muted">Enter the study code given by the facilitator.</p>
      <label className="checkbox"><input type="checkbox" checked={approved}
        onChange={event => setApproved(event.target.checked)} /> The facilitator has confirmed my consent.</label>
      <button className="primary" disabled={!approved || !pilotCode.test(code)}>Start session</button>
    </form>
    <p><a href={window.location.pathname + '?view=practice'}>Return to ordinary practice</a></p>
  </section></main>;
}

const root = document.getElementById('root');
const pilotOrder = new URLSearchParams(window.location.search).get('pilot');
if (root) createRoot(root).render(<StrictMode>
  {pilotOrder === 'ab' || pilotOrder === 'ba' ? <PilotEntry order={pilotOrder} /> : <App />}
</StrictMode>);
