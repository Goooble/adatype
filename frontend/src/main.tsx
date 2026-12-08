import { StrictMode, useEffect, useRef, useState } from 'react';
import type { FormEvent, KeyboardEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { ApiError, api } from './api';
import type { Completion, Exercise, KeyEvent, Metrics, Progress, Proposal } from './api';
import { BounceMap } from './BounceMap';
import { BounceFilter, initialBounce, printableCode, resolveThreshold } from './bounce';
import type { BounceProfile, BounceTrace, PhysicalEvent } from './bounce';
import { clearScores, historyCsv, mergeHistory, readScores, rememberScore } from './history';
import type { HistoryEntry } from './history';
import { localMetrics } from './practice';
import { pilotCode, pilotCsv, pilotPlan } from './pilot';
import type { PilotOrder, PilotScore } from './pilot';
import { readTypingArea, selectTypingArea, TypingArea, writeTypingArea } from './TypingArea';
import { AidSwitch, Icon, LetterTokens } from './SettingsControls';
import { TypingFeatures } from './TypingFeatures';
import './styles.css';

type Mode = 'practice' | 'editor' | 'progress' | 'features';
type SettingsTab = 'general' | 'aids' | 'target';
type PhraseMode = 'adaptive' | 'general';
type Preset = 'default' | 'custom' | 'relaxed';
type Preferences = { autocorrect: boolean; suppress: boolean; bounce: boolean; avoid: string; phraseMode: PhraseMode };

const workspaces = [
  ['practice', 'Practice', 'practice', '1'],
  ['editor', 'Free Typing', 'keyboard', '2'],
  ['progress', 'Progress', 'progress', '3'],
  ['features', 'Features', 'features', '4'],
] as const;

const settingsTabs = [
  ['general', 'General', 'settings'],
  ['aids', 'Input Aids', 'keyboard'],
  ['target', 'Target', 'practice'],
] as const;

const presets = [['default', 'Default'], ['custom', 'Customized'], ['relaxed', 'Relaxed']] as const;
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
  bounce_trace: BounceTrace;
};
type WordSpan = { id: string; position: number; word: string };
type Edit = WordSpan & { replacement: string };
type CorrectionWord = Omit<WordSpan, 'id'> & { previous: string };
type Suggestion = CorrectionWord & { replacements: string[]; selected: number; id: string };

function wordBefore(value: string, end: number): CorrectionWord | undefined {
  if (/[A-Za-z]/.test(value.charAt(end))) return;
  const word = value.slice(0, end).match(/[A-Za-z]+$/)?.[0];
  if (!word || word.length < 2 || word.length > 24) return;
  const position = end - word.length;
  const previous = value.slice(0, position).trimEnd().match(/[A-Za-z]+$/)?.[0] ?? '';
  return { position, word, previous: previous.length <= 24 ? previous : '' };
}

function sameWord(first: CorrectionWord, second: CorrectionWord) {
  return first.word === second.word && first.position === second.position && first.previous === second.previous;
}

function shiftSpans<T extends WordSpan>(spans: T[], left: number, right: number, delta: number,
  width: (span: T) => number): T[] {
  return spans.flatMap(span => {
    if (span.position + width(span) <= left) return [span];
    if (span.position >= right) return [{ ...span, position: span.position + delta }];
    return [];
  });
}

const practiceTextLimit = 240;
const profileKey = 'adatype-profile';
const recordingKey = 'adatype-recording';
const demoKey = 'adatype-demo';
const demoProfileKey = 'adatype-demo-profile';
const demoRecordingKey = 'adatype-demo-recording';
const savedLocalProfileKey = 'adatype-before-demo-profile';
const savedLocalRecordingKey = 'adatype-before-demo-recording';
const autocorrectKey = 'adatype-autocorrect';
const guestRecordingKey = 'adatype-guest-scores';
const guestBounceKey = 'adatype-guest-bounce';
const phraseModeKey = 'adatype-phrase-mode';
const starter: Exercise[] = [
  // Frozen Wordfreq prompts also recognized by the server for offline saves.
  { id: 100, text: 'because think from would very just up get the to', reason: 'General practice' },
  { id: 101, text: 'should after being my which have like people and of', reason: 'General practice' },
  { id: 102, text: 'through something back world for you over in is part', reason: 'General practice' },
];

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
  const [mode, setMode] = useState<Mode>('practice');
  const [exercise, setExercise] = useState<Exercise>(plan[0] ?? starter[0]);
  const [text, setText] = useState('');
  const [liveElapsed, setLiveElapsed] = useState(0);
  const [started, setStarted] = useState(false);
  const [paused, setPaused] = useState(false);
  const [autocorrect, setAutocorrect] = useState(() =>
    (localStorage.getItem(autocorrectKey) ?? (profile ? 'on' : 'off')) === 'on');
  const correctionEnabled = pilot ? plan[pilotIndex]?.condition === 'suggest' : autocorrect;
  const [suppress, setSuppress] = useState(false);
  const [guestBounceEnabled, setGuestBounceEnabled] = useState(() => localStorage.getItem(guestBounceKey) === 'on');
  const [bounceSettings, setBounceSettings] = useState({ owner: '', data: initialBounce });
  const [filtered, setFiltered] = useState(0);
  const [avoid, setAvoid] = useState('');
  const [phraseMode, setPhraseMode] = useState<PhraseMode>(() =>
    !pilot && localStorage.getItem(phraseModeKey) === 'general' ? 'general' : 'adaptive');
  const [phraseNumber, setPhraseNumber] = useState(1);
  const [settingsTab, setSettingsTab] = useState<SettingsTab>('general');
  const [profileOpen, setProfileOpen] = useState(false);
  const [preferencesPreset, setPreferencesPreset] = useState<{ owner: string; name: Preset }>();
  const customPreferences = useRef<{ owner: string; settings: Preferences } | undefined>(undefined);
  const sidebar = useRef<HTMLElement>(null);
  const profileEdit = useRef<HTMLButtonElement>(null);
  const help = useRef<HTMLDialogElement>(null);
  const [result, setResult] = useState<Metrics>();
  const [savedAttempt, setSavedAttempt] = useState<SavedAttempt>();
  const [pasted, setPasted] = useState(false);
  const [progress, setProgress] = useState<HistoryEntry[]>([]);
  const [candidate, setCandidate] = useState<Suggestion>();
  const [undo, setUndo] = useState<Edit>();
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const operation = useRef(0);
  const corrections = useRef(0);
  const assistanceActions = useRef(0);
  const events = useRef<KeyEvent[]>([]);
  const edits = useRef<Edit[]>([]);
  const pending = useRef<WordSpan[]>([]);
  const completingWords = useRef(new Set<Promise<void>>());
  const assisted = useRef(false);
  const timer = useRef({ start: 0, previous: 0 });
  const firstKey = useRef<KeyEvent | null>(null);
  const completed = useRef(false);
  const finishing = useRef(false);
  const usedPaste = useRef(false);
  const nextButton = useRef<HTMLButtonElement>(null);
  const attempt = useRef(crypto.randomUUID());
  const field = useRef<HTMLDivElement>(null);
  const previewTimer = useRef<number | undefined>(undefined);
  const previewRevision = useRef(0);
  const activePreview = useRef<{ word: CorrectionWord; result: Promise<Proposal | null> } | undefined>(undefined);
  const current = useRef('');
  const inputEpoch = useRef(0);
  const composing = useRef(false);
  const consenting = Boolean(profile) && recording;
  const bounceFilter = useRef(new BounceFilter());
  const bounceStrikes = useRef(new Set<string>());
  const bounceSession = useRef(crypto.randomUUID());
  const bounceRevision = useRef(0);
  const physical = useRef<PhysicalEvent[]>([]);
  const physicalStart = useRef(performance.now());
  const traceTruncated = useRef(false);
  const practiceBounce = useRef<BounceProfile | undefined>(undefined);
  const loadedBounce = bounceSettings.owner === profile ? bounceSettings.data : initialBounce;
  const configuredBounce = profile ? loadedBounce : { ...loadedBounce, enabled: guestBounceEnabled };
  const activeBounce = mode === 'practice' ? practiceBounce.current ?? configuredBounce : configuredBounce;
  const settingsLocked = busy || (mode === 'practice' && started && !result);
  const effectivePhraseMode = profile ? phraseMode : 'general';
  const preset = preferencesPreset?.owner === profile ? preferencesPreset.name :
    autocorrect === Boolean(profile) && !suppress && !configuredBounce.enabled && !avoid && phraseMode === 'adaptive'
      ? 'default' : 'custom';

  useEffect(() => {
    if (!pilot) localStorage.setItem(autocorrectKey, autocorrect ? 'on' : 'off');
  }, [autocorrect, pilot]);

  useEffect(() => {
    if (!pilot) localStorage.setItem(phraseModeKey, phraseMode);
  }, [phraseMode, pilot]);

  useEffect(() => {
    if (!candidate) return;
    const selectionChanged = () => {
      if (!suggestionIsCurrent(candidate)) closeSuggestions();
    };
    document.addEventListener('selectionchange', selectionChanged);
    return () => document.removeEventListener('selectionchange', selectionChanged);
  }, [candidate]);

  useEffect(() => {
    if (pilot) return;
    let currentOwner = true;
    const revision = ++bounceRevision.current;
    void api<BounceProfile>(profile ? `/${profile}/bounce-keys` : '/bounce-keys/defaults').then(data => {
      if (currentOwner && bounceRevision.current === revision) setBounceSettings({ owner: profile, data });
    }).catch(() => {
      // Use the built-in settings if the profile or API is unavailable.
    });
    return () => { currentOwner = false; };
  }, [pilot, profile]);

  useEffect(() => {
    if (pilot) return;
    const onWindowBlur = () => boundary('blur');
    const onVisibility = () => { if (document.hidden) boundary('hidden'); };
    window.addEventListener('blur', onWindowBlur);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.removeEventListener('blur', onWindowBlur);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [pilot, mode, consenting]);

  useEffect(() => {
    if (!started || paused || result || mode !== 'practice') return;
    const interval = window.setInterval(() => {
      const { start, previous } = timer.current;
      setLiveElapsed(previous + (start ? performance.now() - start : 0));
    }, 250);
    return () => window.clearInterval(interval);
  }, [started, paused, result, mode]);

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

  function recordPhysical(event: Omit<PhysicalEvent, 'ms'>, stamp = performance.now()) {
    if (pilot || mode !== 'practice' || !consenting || completed.current) return;
    if (physical.current.length >= 4000) {
      traceTruncated.current = true;
      return;
    }
    physical.current.push({ ...event, ms: stamp - physicalStart.current });
  }

  function clearBounceTiming() {
    bounceFilter.current.clear();
    bounceStrikes.current.clear();
  }

  function boundary(key: string, stamp?: number) {
    clearBounceTiming();
    recordPhysical({ kind: 'boundary', key }, stamp);
  }

  function recordPhysicalEdit(key: string, start: number, removed: string, inserted: string, after: string) {
    recordPhysical({ kind: 'edit', key, edit: { start, removed, inserted, after } });
  }

  async function changeBounce(action: 'enable' | 'disable' | 'reset' | 'recalibrate') {
    clearBounceTiming();
    if (!profile) {
      const enabled = action === 'enable';
      localStorage.setItem(guestBounceKey, enabled ? 'on' : 'off');
      setGuestBounceEnabled(enabled);
      return true;
    }
    setBusy(true);
    try {
      const data = await api<BounceProfile>(`/${profile}/bounce-keys`, 'PUT', { action });
      bounceRevision.current++;
      setBounceSettings({ owner: profile, data });
      setStatus(action === 'reset' ? 'Bounce Keys personalization reset.'
        : action === 'recalibrate' ? data.recent === 'updated' ? 'Bounce Keys thresholds updated.'
          : data.recent === 'kept' ? 'Calibration kept your Bounce Keys thresholds.' : 'Waiting for fresh practice evidence.'
          : action === 'enable' ? 'Bounce Keys enabled.' : 'Bounce Keys disabled.');
      return true;
    } catch {
      setStatus('Bounce Keys settings could not be saved.');
      return false;
    } finally {
      setBusy(false);
    }
  }

  function markCustomized() {
    setPreferencesPreset({ owner: profile, name: 'custom' });
  }

  async function applyPreset(name: Preset) {
    if (settingsLocked) return;
    const currentSettings = { autocorrect, suppress, bounce: configuredBounce.enabled, avoid, phraseMode };
    const saved = customPreferences.current;
    const customized = preset !== 'custom' && saved?.owner === profile ? saved.settings : currentSettings;
    customPreferences.current = { owner: profile, settings: customized };
    const settings: Preferences = name === 'custom' ? customized : {
      autocorrect: name === 'relaxed' || Boolean(profile),
      suppress: name === 'relaxed',
      bounce: name === 'relaxed',
      avoid: name === 'default' ? '' : avoid,
      phraseMode: name === 'default' ? 'adaptive' : phraseMode,
    };
    if ((settings.bounce !== configuredBounce.enabled || bounceSettings.owner !== profile) &&
      !await changeBounce(settings.bounce ? 'enable' : 'disable')) return;
    cancelCorrections();
    boundary('assistance-settings');
    setAutocorrect(settings.autocorrect);
    setSuppress(settings.suppress);
    setAvoid(settings.avoid);
    updatePhraseMode(settings.phraseMode, settings.avoid);
    setPreferencesPreset({ owner: profile, name });
  }

  function openSettings(showProfile = false) {
    if (showProfile) {
      setSettingsTab('general');
      setProfileOpen(true);
    }
    requestAnimationFrame(() => (showProfile ? profileEdit.current : sidebar.current)?.focus());
  }

  function cancelCorrections() {
    inputEpoch.current++;
    pending.current = [];
    completingWords.current.clear();
    activePreview.current = undefined;
    closeSuggestions();
  }

  function closeSuggestions() {
    window.clearTimeout(previewTimer.current);
    previewRevision.current++;
    setCandidate(undefined);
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
    setSavedAttempt(undefined);
    setLiveElapsed(0);
    attempt.current = crypto.randomUUID();
    events.current = [];
    physical.current = [];
    physicalStart.current = performance.now();
    traceTruncated.current = false;
    practiceBounce.current = undefined;
    clearBounceTiming();
    setFiltered(0);
    edits.current = [];
    assisted.current = false;
    corrections.current = 0;
    correctionUnavailable.current = false;
    assistanceActions.current = 0;
    setStarted(false);
    setPaused(false);
    setResult(undefined);
    setUndo(undefined);
  }

  useEffect(() => {
    if (pilot || mode !== 'practice' || !profile) return;
    // Let an abandoned mount cancel before issuing a prompt.
    let cancelled = false;
    queueMicrotask(() => {
      if (!cancelled) void next({ advance: false });
    });
    return () => { cancelled = true; };
  }, [pilot, mode, profile]);

  function updatePhraseMode(selection: PhraseMode, exclusions = avoid) {
    setPhraseMode(selection);
    if (profile && selection !== phraseMode && mode === 'practice' && !started && !result && !current.current) {
      void next({ selection, exclusions, advance: false });
    }
  }

  async function next({ selection = phraseMode, exclusions = avoid, advance = true } = {}) {
    const skip = exercise.id;
    const request = ++operation.current;
    setBusy(true);
    setStatus('');
    try {
      const params = new URLSearchParams({ avoid: exclusions, skip: String(skip) });
      const available = starter.filter(item => ![...exclusions].some(key => item.text.includes(key)));
      const guestExercise = available.find(item => item.id > skip) ?? available[0];
      let chosen: Exercise | undefined = guestExercise;
      if (profile && selection === 'adaptive') {
        try {
          chosen = await api<Exercise>(`/${profile}/exercise?${params}`, 'POST');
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
      if (advance) {
        setPhraseNumber(number => number + 1);
        requestAnimationFrame(() => field.current?.focus());
      }
    } catch (error) {
      if (operation.current === request) setStatus(error instanceof Error ? error.message : 'Could not load a prompt.');
    } finally {
      if (operation.current === request) setBusy(false);
    }
  }

  async function enable(demo = false) {
    setBusy(true);
    try {
      let id = demo ? localStorage.getItem(demoProfileKey) : null;
      if (id) {
        try {
          await api<BounceProfile>(`/${id}/bounce-keys`);
        } catch (error) {
          if (!(error instanceof ApiError) || error.status !== 404) throw error;
          id = null;
        }
      }
      id ??= (await api<{ id: string }>(demo ? '?demo=true' : '', 'POST')).id;
      if (demo) localStorage.setItem(demoProfileKey, id);
      if (demo && profile && !demoProfile) {
        localStorage.setItem(savedLocalProfileKey, profile);
        localStorage.setItem(savedLocalRecordingKey, recording ? 'on' : 'off');
      }
      localStorage.setItem(profileKey, id);
      localStorage.setItem(demoKey, demo ? 'on' : 'off');
      setDemoProfile(demo);
      setProfile(id);
      setPracticeRecording(!demo || localStorage.getItem(demoRecordingKey) !== 'off', demo);
      if (demo) {
        reset();
        setExercise(starter[0]);
      } else {
        cancelCorrections();
      }
      setStatus(demo ? 'Demo profile loaded with simulated practice and Bounce Keys calibration.' : 'Local recording is enabled for practice.');
      if (mode === 'progress') await loadProgress(id);
    } catch {
      setStatus('Could not create a profile. You can still practice without recording.');
    } finally {
      setBusy(false);
    }
  }

  async function returnToLocalProfile() {
    const previous = localStorage.getItem(savedLocalProfileKey);
    if (!previous) return;
    setPracticeRecording(localStorage.getItem(savedLocalRecordingKey) !== 'off', false);
    localStorage.removeItem(savedLocalProfileKey);
    localStorage.removeItem(savedLocalRecordingKey);
    localStorage.setItem(profileKey, previous);
    localStorage.removeItem(demoKey);
    reset();
    setExercise(starter[0]);
    setDemoProfile(false);
    setProfile(previous);
    setStatus('Local profile restored.');
    if (mode === 'progress') await loadProgress(previous);
  }

  async function remove() {
    if (!window.confirm('Delete this local profile and all saved practice history?')) return;
    setBusy(true);
    try {
      await api(`/${profile}`, 'DELETE');
      clearScores(profile);
      if (demoProfile) {
        localStorage.removeItem(demoProfileKey);
        localStorage.removeItem(demoRecordingKey);
      }
      if (demoProfile && localStorage.getItem(savedLocalProfileKey)) {
        await returnToLocalProfile();
        return;
      }
      localStorage.removeItem(profileKey);
      localStorage.removeItem(recordingKey);
      localStorage.removeItem(demoKey);
      setDemoProfile(false);
      setProfile('');
      reset();
      setExercise(starter[0]);
      setProgress(mergeHistory([], readScores('')));
      cancelCorrections();
      setStatus('Local profile deleted.');
    } catch {
      setStatus('The profile could not be deleted. Try again when the API is available.');
    } finally {
      setBusy(false);
    }
  }

  function setPracticeRecording(value: boolean, forDemo = demoProfile) {
    const preference = value ? 'on' : 'off';
    localStorage.setItem(recordingKey, preference);
    if (forDemo) localStorage.setItem(demoRecordingKey, preference);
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
    boundary('pause');
    const activeMs = elapsed();
    timer.current = { start: 0, previous: activeMs };
    setLiveElapsed(activeMs);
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

  function replaceWord(position: number, original: string, replacement: string, space = '') {
    const value = current.current;
    const end = position + original.length;
    if (value.slice(position, end) !== original) return false;
    const inserted = replacement + space;
    const delta = inserted.length - original.length;
    const updated = value.slice(0, position) + inserted + value.slice(end);
    if (mode === 'practice' && updated.length > practiceTextLimit) return false;
    const input = field.current;
    const selection = input && document.activeElement === input ? readTypingArea(input) : undefined;
    if (input) {
      writeTypingArea(input, updated);
      if (selection) {
        const adjust = (index: number) => index >= end ? index + delta : Math.min(index, position + replacement.length);
        selectTypingArea(input, adjust(selection.start), adjust(selection.end));
      }
    }
    updateSpans(position, end, delta);
    recordPhysicalEdit('correction', position, original, inserted, updated);
    put(updated);
    return true;
  }

  function apply(edit: Edit, appendSpace = false) {
    if (!replaceWord(edit.position, edit.word, edit.replacement, appendSpace ? ' ' : '')) return;
    edits.current.push(edit);
    assistanceActions.current++;
    assisted.current = true;
    closeSuggestions();
    setUndo(edit);
    reportFeedback(edit, true);
  }

  function chooseSuggestion(index: number) {
    if (!candidate || !suggestionIsCurrent(candidate)) return;
    const { id, position, word, replacements } = candidate;
    const replacement = replacements[index];
    const atEnd = position + word.length === current.current.length;
    const appendSpace = atEnd && (mode !== 'practice' || position + replacement.length < practiceTextLimit);
    apply({ id, position, word, replacement }, appendSpace);
  }

  function undoCorrection(edit: Edit) {
    if (!replaceWord(edit.position, edit.replacement, edit.word)) return;
    corrections.current++;
    closeSuggestions();
    setUndo(edits.current.at(-1));
    reportFeedback(edit, false);
  }

  function suggestionIsCurrent(word: CorrectionWord) {
    const editor = field.current;
    if (!editor || document.activeElement !== editor || composing.current) return false;
    const { start, end } = readTypingArea(editor);
    const active = start === end && wordBefore(current.current, end);
    return Boolean(active && sameWord(word, active));
  }

  function requestCorrection(word: CorrectionWord) {
    if (activePreview.current && sameWord(activePreview.current.word, word)) return activePreview.current.result;
    const epoch = inputEpoch.current;
    const result = api<Proposal | null>(profile ? `/${profile}/correction` : '/correction', 'POST', {
      word: word.word, previous: word.previous,
    }).catch(() => {
      if (epoch === inputEpoch.current) {
        correctionUnavailable.current = true;
        setStatus('Suggestions are unavailable. Your text is still here.');
      }
      return null;
    });
    activePreview.current = { word, result };
    return result;
  }

  function previewCurrentWord() {
    const editor = field.current;
    if (!correctionEnabled || !editor || composing.current || document.activeElement !== editor) return;
    const { start, end } = readTypingArea(editor);
    const word = start === end && wordBefore(current.current, end);
    if (!word) return;
    const revision = previewRevision.current;
    previewTimer.current = window.setTimeout(async () => {
      if (revision !== previewRevision.current || !suggestionIsCurrent(word)) return;
      const proposal = await requestCorrection(word);
      if (!proposal || (proposal.automatic && !pilot)
        || revision !== previewRevision.current || !suggestionIsCurrent(word)) return;
      const replacements = [proposal.replacement, ...(proposal.alternatives ?? [])].filter(replacement =>
        mode !== 'practice' || current.current.length - word.word.length + replacement.length <= practiceTextLimit);
      if (replacements.length) setCandidate({ ...word, id: crypto.randomUUID(), selected: 0, replacements });
    }, 140);
  }

  function correctCompletedWord(word: CorrectionWord, finalWord = false) {
    const id = crypto.randomUUID();
    pending.current.push({ ...word, id });
    const task = requestCorrection(word).then(proposal => {
      const span = pending.current.find(item => item.id === id);
      if (!span || !proposal?.automatic) return;
      const end = span.position + span.word.length;
      const observed = wordBefore(current.current, end);
      if ((!finalWord && !current.current.charAt(end)) || observed?.position !== span.position
        || observed.word !== span.word) return;
      if (composing.current) return;
      apply({ ...span, replacement: proposal.replacement });
      if (!finalWord && !finishing.current) previewCurrentWord();
    }).finally(() => {
      pending.current = pending.current.filter(item => item.id !== id);
      completingWords.current.delete(task);
    });
    completingWords.current.add(task);
  }

  function change(event: FormEvent<HTMLDivElement>, compositionEnded = false) {
    const native = event.nativeEvent as InputEvent;
    const editor = event.currentTarget;
    const before = current.current;
    let { value, end } = readTypingArea(editor);
    const composingText = !compositionEnded && (native.isComposing || composing.current);
    const inputType = compositionEnded ? 'insertCompositionText' : native.inputType || 'input';
    let left = 0;
    while (left < Math.min(before.length, value.length) && before[left] === value[left]) left++;
    let trailing = 0;
    while (trailing < Math.min(before.length, value.length) - left
      && before[before.length - trailing - 1] === value[value.length - trailing - 1]) trailing++;
    const right = before.length - trailing;
    if (mode === 'practice' && !composingText && value.length > practiceTextLimit) {
      const remaining = Math.max(0, practiceTextLimit - left - trailing);
      value = value.slice(0, left + remaining) + value.slice(value.length - trailing);
      end = Math.min(end, left + remaining);
      writeTypingArea(editor, value);
      selectTypingArea(editor, end);
    }
    if (value === before) {
      if (compositionEnded) {
        recordTextEntry(value, inputType, false);
        previewCurrentWord();
      }
      return;
    }
    const delta = value.length - before.length;
    const inserted = value.slice(left, value.length - trailing);
    // The caret disambiguates deleting/inserting a character in a run of equal glyphs.
    const atTail = end === value.length;
    if (atTail && inputType === 'deleteContentBackward' && delta === -1 && value === before.slice(0, -1)) {
      recordPhysicalEdit(inputType, value.length, before.slice(-1), '', value);
    } else if (atTail && inputType === 'insertText' && delta > 0 && value.startsWith(before)) {
      recordPhysicalEdit(inputType, before.length, '', value.slice(before.length), value);
    } else {
      recordPhysicalEdit(inputType, left, before.slice(left, right), inserted, value);
    }
    if (inputType === 'insertFromPaste' || inputType === 'insertFromDrop') boundary('paste');
    if (inputType === 'insertCompositionText') boundary('composition');
    updateSpans(left, right, delta);
    setUndo(edits.current.at(-1));
    closeSuggestions();
    put(value);
    if (inputType.startsWith('delete')) corrections.current++;
    recordTextEntry(value, inputType, composingText);
    if (!correctionEnabled || composingText) return;
    const finishedWord = (inputType === 'insertText' || inputType === 'insertParagraph' || inputType === 'insertLineBreak')
      && /^[\s.,!?;:]$/.test(inserted) && value.charAt(end - 1) === inserted;
    if (finishedWord) {
      if (!pilot) {
        const word = wordBefore(value, end - 1);
        if (word) correctCompletedWord(word);
      }
    } else if (inputType === 'insertText' || inputType === 'insertCompositionText' || inputType.startsWith('delete')) {
      previewCurrentWord();
    }
  }

  function keyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (finishing.current) {
      if (event.key !== 'Tab') event.preventDefault();
      return;
    }
    if (mode === 'practice' && event.key === 'Enter' && !event.nativeEvent.isComposing && !composing.current) {
      if (event.currentTarget.isContentEditable) {
        event.preventDefault();
        if (!completed.current && !busy && !event.repeat &&
          !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
          if (current.current.trim()) void finishPractice();
          else if (!pilot && !started) void next();
        }
      }
      return;
    }
    if (completed.current || !event.currentTarget.isContentEditable) return;
    const { code, key, repeat } = event;
    const stamp = performance.now();
    const composingInput = event.nativeEvent.isComposing || composing.current;
    const shortcut = event.ctrlKey || event.metaKey || event.altKey;
    const eligible = !composingInput && !shortcut && key.length === 1 && printableCode.test(code);
    const held = suppress && repeat && !composingInput && /^[a-z]$/i.test(key) && !shortcut;
    if (!composingInput && !shortcut && key === 'Escape') {
      if (candidate) event.preventDefault();
      closeSuggestions();
      return;
    }
    if (!composingInput && !shortcut && candidate && suggestionIsCurrent(candidate)) {
      if (key === 'ArrowDown' || key === 'ArrowUp') {
        event.preventDefault();
        const count = candidate.replacements.length;
        setCandidate({ ...candidate, selected: (candidate.selected + (key === 'ArrowDown' ? 1 : count - 1)) % count });
        return;
      }
      if (key === 'Tab' && !event.shiftKey && !repeat) {
        event.preventDefault();
        chooseSuggestion(candidate.selected);
        return;
      }
    }
    if (!pilot && !repeat && (shortcut || composingInput || key === 'Dead' ||
      (!eligible && key !== 'Shift'))) boundary('key-context', stamp);
    if (!pilot && eligible && !repeat && mode === 'practice') practiceBounce.current ??= configuredBounce;
    const settings = practiceBounce.current ?? configuredBounce;
    const threshold = !pilot && eligible && !repeat && settings.enabled ? resolveThreshold(settings, code).ms : 0;
    const bounced = !pilot && eligible && !repeat && bounceFilter.current.press(code, stamp, threshold);
    // Record the down even when preventDefault means no input event follows.
    if (!composingInput) {
      const { start, end, value } = readTypingArea(event.currentTarget);
      recordPhysical({ kind: 'down', code: code || undefined, key: key.slice(0, 32), repeat, eligible,
        decision: bounced ? 'bounce' : held ? 'held' : 'accepted',
        threshold_ms: eligible && !repeat ? threshold : undefined,
        at_end: start === value.length && end === value.length,
      }, stamp);
    }
    if (bounced) {
      bounceStrikes.current.add(code);
      if (mode === 'practice') setFiltered(count => count + 1);
      event.preventDefault();
      assisted.current = true;
      return;
    }
    if (!composingInput && !shortcut && key === ' ' && candidate && suggestionIsCurrent(candidate)) {
      const { id, position, word, replacements } = candidate;
      reportFeedback({ id, position, word, replacement: replacements[0] }, false);
      closeSuggestions();
    }
    if (!started && event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey
      && !event.repeat && !event.nativeEvent.isComposing) {
      firstKey.current = { kind: 'down', key: event.key, ms: 0 };
    }
    if (!composingInput && !bounceStrikes.current.has(code)) record('down', key, repeat);
    if (held) {
      event.preventDefault();
      assisted.current = true;
    }
  }

  function keyUp(event: KeyboardEvent<HTMLDivElement>) {
    firstKey.current = null;
    if (event.nativeEvent.isComposing || composing.current) return;
    const { code, key } = event;
    const stamp = performance.now();
    bounceFilter.current.release(code, stamp);
    recordPhysical({ kind: 'up', key: key.slice(0, 32), code: code || undefined }, stamp);
    if (!bounceStrikes.current.delete(code)) record('up', key);
  }

  async function saveAttempt(payload: SavedAttempt) {
    setBusy(true);
    setStatus('Saving attempt…');
    try {
      const { bounce, ...metrics } = await api<Metrics & { bounce?: BounceProfile }>(
        `/${profile}/attempts`, 'POST', payload,
      );
      if (bounce) {
        bounceRevision.current++;
        setBounceSettings({ owner: profile, data: bounce });
      }
      setSavedAttempt(undefined);
      setResult(metrics);
      setStatus(bounce?.recent === 'updated' ? 'Attempt saved. Bounce Keys thresholds updated for the next phrase.' : 'Attempt saved.');
    } catch {
      const inBrowser = readScores(profile).some(score => score.attempt_id === payload.id);
      setStatus(inBrowser
        ? 'Score saved in this browser. Select Retry save to update your profile.'
        : 'Could not save the attempt. Select Retry save to try again.');
    } finally {
      setBusy(false);
    }
  }

  async function finishPractice() {
    const duration = Math.max(1, Math.round(elapsed()));
    if (correctionEnabled && !pilot && !usedPaste.current) {
      closeSuggestions();
      const word = wordBefore(current.current, current.current.length);
      if (word) correctCompletedWord(word, true);
      if (completingWords.current.size) {
        finishing.current = true;
        timer.current = { start: 0, previous: duration };
        setBusy(true);
        setStatus('Checking word corrections…');
        await Promise.allSettled(completingWords.current);
        finishing.current = false;
        setBusy(false);
        setStatus('');
      }
    }
    finish(duration);
  }

  function finish(duration: number) {
    const value = current.current;
    const completion: Completion = 'manual';
    const output = value.trim();
    if (!output || completed.current) return;
    const restoreFocus = document.activeElement === field.current;
    completed.current = true;
    cancelCorrections();
    timer.current = { start: 0, previous: duration };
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
      bounce_trace: { version: 1, session_id: bounceSession.current, events: [...physical.current],
        truncated: traceTruncated.current, generation: activeBounce.generation },
    };
    setSavedAttempt(payload);
    void saveAttempt(payload);
  }

  async function switchMode(nextMode: Mode) {
    if (mode === nextMode) return;
    if (current.current && !result && !window.confirm('Leave this screen and discard the current text?')) return;
    setStatus('');
    reset();
    if (nextMode === 'practice') setPhraseNumber(1);
    setMode(nextMode);
    if (nextMode === 'progress') await loadProgress();
  }

  useEffect(() => {
    if (pilot || busy) return;
    function workspaceShortcut(event: globalThis.KeyboardEvent) {
      if (event.defaultPrevented || event.repeat || event.isComposing ||
        event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
        help.current?.open || event.target instanceof Element &&
          event.target.closest('input, textarea, select, [contenteditable], dialog')) return;
      const destination = workspaces.find(([, , , shortcut]) => shortcut === event.key);
      if (destination) {
        event.preventDefault();
        void switchMode(destination[0]);
      }
    }
    window.addEventListener('keydown', workspaceShortcut);
    return () => window.removeEventListener('keydown', workspaceShortcut);
  });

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
    <main>
      <header className="masthead">
        <div className="brand"><span className="mark" aria-hidden="true">Aa</span><h1>AdaType</h1></div>
        {!pilot && <>
          <nav className="workspace-nav" aria-label="Workspace">
            {workspaces.map(([id, name, icon, shortcut]) =>
              <button key={id} aria-current={mode === id ? 'page' : undefined} aria-keyshortcuts={shortcut}
                disabled={busy} onClick={() => void switchMode(id)}>
                <Icon name={icon} /><span>{name}</span><kbd aria-hidden="true">{shortcut}</kbd>
              </button>
            )}
          </nav>
          <div className="utility-actions" role="group" aria-label="Workspace controls">
            <button className="icon-button" aria-label="Local profile" title="Local profile"
              onClick={() => openSettings(true)}><Icon name="profile" /></button>
            <button className="icon-button" aria-label="Quick settings" title="Quick settings"
              onClick={() => openSettings()}><Icon name="settings" /></button>
          </div>
        </>}
      </header>
      <div className="workspace">
        <div className="practice-column">
          <section className="panel workbench" aria-labelledby="workspace-title">
          <h2 id="workspace-title">{pilot ? 'Supervised usability pilot' : isPractice ? 'Typing practice' :
            mode === 'editor' ? 'Free typing' : mode === 'features' ? 'Typing features' : 'Your progress'}</h2>
          {mode === 'progress' && demoProfile && <p className="muted">This profile includes simulated practice history.</p>}
          {pilotDone ? <>
            <p>Session complete. Download the scores to share with the facilitator.</p>
            <div className="actions"><button ref={nextButton} className="primary" onClick={exportScores}>Download pilot scores</button></div>
          </> : mode === 'features' ? <TypingFeatures key={profile} profile={profile} onProfile={() => openSettings(true)} />
          : mode === 'progress' ? (
            <>
              <p className="muted">An attempt is assisted when AdaType applies a word correction or filters a keypress.</p>
              {progress.length > 0 && <button className="export-scores" disabled={busy} onClick={exportScores}>Export scores (CSV)</button>}
              {(['Unassisted', 'Assisted'] as const).map(label => {
              const group = progress.filter(attempt => attempt.assisted === (label === 'Assisted'));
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
                  <p>{busy ? 'Loading practice history…' : `No saved ${label.toLowerCase()} attempts yet.`}</p>}
              </section>;
              })}
            </>
          ) : <>
            {isPractice && <div className="prompt">
              <div className="prompt-meta">
                <p className="prompt-reason">{exercise.reason}</p>
                {exercise.estimated_seconds != null && <p className="muted">About {Math.max(1, Math.round(exercise.estimated_seconds))} seconds at your recent pace</p>}
              </div>
              <p id="prompt-text">{exercise.text}</p>
              {exercise.reason === 'Calibration' && <p className="muted">Type at your usual pace. Calibration gives you a baseline for speed and accuracy.</p>}
            </div>}
            {isPractice && started && !result && <p className="live-speed">
              <strong>{liveWpm === null ? '—' : liveWpm} WPM</strong>{' '}
              <span className="muted">{pasted ? 'Pasted attempt is unscored for speed' : 'Live speed before accuracy adjustment'}{paused ? ' · paused' : ''}</span>
            </p>}
            {mode === 'editor' && <p className="editor-intro">Try the same word correction on your own writing, without a practice prompt or score.</p>}
            <label id="typing-label" onClick={() => field.current?.focus()}>{isPractice ? 'Type the phrase above' : 'Your text'}</label>
            {isPractice && <p id="timing-help" className="muted setting-help">Timing starts when you type. Press Enter to finish{!pilot && ' or skip before you start'}.</p>}
            <TypingArea field={field} value={text} suggestions={candidate} onChoose={chooseSuggestion}
              onInput={change} onKeyDown={keyDown} onKeyUp={keyUp}
              onBlur={() => { closeSuggestions(); firstKey.current = null; record('boundary', 'blur'); boundary('blur'); }}
              onCompositionStart={() => {
                closeSuggestions();
                composing.current = true;
                record('boundary', 'composition');
                boundary('composition');
              }}
              onCompositionEnd={event => {
                composing.current = false;
                change(event, true);
              }}
              aria-labelledby="typing-label"
              aria-describedby={`${isPractice ? 'prompt-text timing-help' : 'editor-note'}${candidate ? ' suggestion-help' : ''}`}
              readOnly={isPractice && (paused || Boolean(result) || busy)} />
            {candidate && <span id="suggestion-help" className="sr-only">Use the Up and Down arrow keys to move through suggestions, Tab to apply, or Space to keep your word.</span>}
            {!isPractice && <p id="editor-note" className="muted">This text stays in this tab. With autocorrect enabled, the current and preceding words are processed by the local API.</p>}
            {undo && !result && <button onClick={() => undoCorrection(undo)}>Undo correction to “{undo.replacement}”</button>}
            {isPractice && <div className="actions">
              {result ? <>
                <button ref={nextButton} className="primary" aria-disabled={busy} onClick={() => {
                  if (!busy) pilot ? nextPilot(false) : void next();
                }}>{pilot && pilotIndex + 1 === plan.length ? 'Finish session' : 'Next phrase'}</button>
                {savedAttempt && !busy && <button onClick={() => void saveAttempt(savedAttempt)}>Retry save</button>}
              </> : <>
                {started && (paused ? <button className="primary" disabled={busy} onClick={resume}>Resume</button> :
                  <button disabled={busy} onClick={pause}>Pause</button>)}
                {pilot ? <button disabled={busy} onClick={() => nextPilot(true)}>Skip phrase</button> :
                <button disabled={busy} onClick={() => {
                  if (started) {
                    reset();
                    setStatus('');
                    requestAnimationFrame(() => field.current?.focus());
                  } else {
                    void next();
                  }
                }}>{started ? 'Restart' : <>Skip phrase <kbd aria-hidden="true">Enter ↵</kbd></>}</button>}
              </>}
              <span className="phrase-count">{pilot ? `Phrase ${pilotIndex + 1} of ${plan.length}` : `Phrase ${phraseNumber}`}</span>
            </div>}
            {result && <section className="attempt-result" aria-label="Attempt results"><h3>Attempt complete</h3>
              {!pilot && !pasted && <p className="muted">{assisted.current ? 'Assisted attempt' : 'Unassisted attempt'}</p>}
              <Score metrics={result} timed={!pasted} />
              {filtered > 0 && <p>{filtered} {filtered === 1 ? 'press' : 'presses'} filtered by Bounce Keys.</p>}
            </section>}
          </>}
          <p role="status" className="status">{status}</p>
          </section>
          {isPractice && !pilot && <BounceMap profile={result ? configuredBounce : activeBounce}
            hasProfile={Boolean(profile)} recording={recording} />}
        </div>
        {pilot ? <aside className="panel settings" aria-labelledby="pilot-title">
          <h2 id="pilot-title">Pilot session</h2>
          <p>{pilotDone ? 'Completed session' : `Phrase ${pilotIndex + 1} of ${plan.length}`}</p>
          <p>Word suggestions are {correctionEnabled ? 'on' : 'off'} for this phrase.</p>
          <p>You can pause, skip a phrase, or stop at any point. Scores stay in this tab until you download them.</p>
          {!pilotDone && <button disabled={!pilotScores.length} onClick={exportScores}>Download partial scores</button>}
          <p><a href={window.location.pathname}>Exit to ordinary practice</a></p>
        </aside> : <aside ref={sidebar} tabIndex={-1} className="panel settings settings-workspace" aria-labelledby="settings-title">
          <div className="settings-heading">
            <h2 id="settings-title">{mode === 'editor' ? 'Typing Settings' : 'Practice Settings'}</h2>
            <div className="preset-options" role="group" aria-label="Practice preset">
              {presets.map(([id, label]) => <button type="button" key={id} aria-pressed={preset === id}
                disabled={settingsLocked} onClick={() => void applyPreset(id)}>{label}</button>)}
            </div>
          </div>
          <div className="settings-tabs" role="tablist" aria-label="Settings sections"
            onKeyDown={event => {
              const index = settingsTabs.findIndex(([id]) => id === settingsTab);
              const last = settingsTabs.length - 1;
              const target = { ArrowLeft: (index + last) % settingsTabs.length,
                ArrowRight: (index + 1) % settingsTabs.length, Home: 0, End: last }[event.key];
              if (target === undefined) return;
              event.preventDefault();
              const id = settingsTabs[target][0];
              setSettingsTab(id);
              document.getElementById(`settings-tab-${id}`)?.focus();
            }}>
            {settingsTabs.map(([id, name, icon]) => <button key={id} type="button" role="tab" id={`settings-tab-${id}`}
              aria-selected={settingsTab === id} tabIndex={settingsTab === id ? 0 : -1} aria-controls="settings-panel"
              onClick={() => setSettingsTab(id)}><Icon name={icon} />{name}</button>)}
          </div>
          <div id="settings-panel" className="settings-body" role="tabpanel" tabIndex={0}
            aria-labelledby={`settings-tab-${settingsTab}`}>
            {settingsTab !== 'target' && <section className="settings-card">
              <h3>Assistance &amp; aids</h3>
              <AidSwitch label="Autocorrect" checked={autocorrect} disabled={busy}
                description="Applies high-confidence fixes at the end of a word. Use ↑ or ↓ and Tab to apply a suggestion, or Space to keep typing."
                onChange={enabled => {
                  cancelCorrections();
                  boundary('assistance-settings');
                  setAutocorrect(enabled);
                  markCustomized();
                }} />
              <AidSwitch label="Ignore held-key repeats" checked={suppress} disabled={busy}
                description="Filters extra letters generated by holding down a key."
                onChange={enabled => {
                  boundary('assistance-settings');
                  setSuppress(enabled);
                  markCustomized();
                }} />
              <AidSwitch label="Bounce Keys" checked={configuredBounce.enabled} disabled={settingsLocked}
                description="Filters quick, separate presses of the same key. A local profile can learn thresholds from recorded practice."
                onChange={async enabled => {
                  if (await changeBounce(enabled ? 'enable' : 'disable')) markCustomized();
                }} />
              {settingsTab === 'aids' && (profile ? <details className="bounce-details">
                <summary>Calibration details</summary>
                <p>{configuredBounce.intentional} likely intentional and {configuredBounce.accidental} likely accidental repeat observations.
                  {' '}{Object.keys(configuredBounce.keys).length} keys have their own threshold.</p>
                <p>{configuredBounce.likely_accidental_filtered} likely accidental repeats filtered in recorded practice.</p>
                <p>{configuredBounce.personal_ms === null ? 'Keys without a personal threshold use the global default.'
                  : 'Personal thresholds are recalculated after each recorded phrase with new repeat observations.'}</p>
                <div className="actions">
                  <button disabled={settingsLocked} onClick={() => void changeBounce('recalibrate')}>Recalibrate</button>
                  <button disabled={settingsLocked} onClick={() => {
                    if (window.confirm('Reset Bounce Keys thresholds and recorded calibration evidence?')) void changeBounce('reset');
                  }}>Reset personalization</button>
                </div>
              </details> : <p className="settings-note">Guest practice uses the global Bounce Keys threshold.</p>)}
            </section>}
            {settingsTab !== 'aids' && <section className="settings-card target-card">
              <h3>Phrase selection</h3>
              {profile ? <>
                <label htmlFor="phrase-mode">Next phrase mode</label>
                <div className="phrase-select">
                  <Icon name="settings" />
                  <select id="phrase-mode" value={effectivePhraseMode} aria-describedby="phrase-mode-help"
                    aria-disabled={busy}
                    onChange={event => {
                      if (busy) return;
                      updatePhraseMode(event.target.value === 'general' ? 'general' : 'adaptive');
                      markCustomized();
                    }}>
                    <option value="adaptive">Adaptive practice</option>
                    <option value="general">General practice</option>
                  </select>
                  <Icon name="chevron" />
                </div>
                <p className="settings-note" id="phrase-mode-help">{effectivePhraseMode === 'adaptive'
                  ? 'Uses recorded typing patterns to choose what to practice.'
                  : 'Rotates through standard prompts.'}</p>
              </> : <>
                <p className="current-phrase-mode"><Icon name="settings" /> General practice</p>
                <p className="settings-note">
                  Adaptive practice needs a{' '}
                  <button className="settings-link" type="button" onClick={() => openSettings(true)}>local profile</button>.
                </p>
              </>}
              <LetterTokens value={avoid} onChange={letters => { setAvoid(letters); markCustomized(); }} />
            </section>}
            {settingsTab === 'general' && <section className="settings-card">
              <h3>Preferences &amp; profile</h3>
              <div className="profile-summary">
                <span className="profile-avatar"><Icon name="profile" /></span>
                <div><strong>Local profile</strong><span>{demoProfile ? 'Demo profile' : profile ? 'Local practice profile' : 'Default Guest Profile'}</span></div>
                <button ref={profileEdit} className="icon-button" type="button" aria-label="Manage local profile"
                  aria-expanded={profileOpen} aria-controls="profile-preferences"
                  onClick={() => setProfileOpen(open => !open)}><Icon name="edit" /></button>
              </div>
              <div className="profile" id="profile-preferences" hidden={!profileOpen}>
                {demoProfile && <p className="muted">Includes simulated practice attempts for Bounce Keys calibration.</p>}
                <p className="muted">{profile ? 'Recording saves practice summaries and physical key timing to your local profile. A copy of each new score also stays in this browser.' :
                  'Guest practice can save scores in this browser. Enable a local profile for adaptive practice and personalized correction.'}</p>
                {profile ? <>
                  <label className="checkbox"><input type="checkbox" checked={recording}
                    disabled={busy || (isPractice && started && !result)}
                    onChange={event => setPracticeRecording(event.target.checked)} /> Record practice and save results</label>
                  <button disabled={busy || (isPractice && started && !result)} onClick={() => void remove()}>Delete profile</button>
                  <div className="actions">
                    {!demoProfile && <button disabled={busy || (isPractice && started && !result) || (mode === 'editor' && Boolean(text))}
                      onClick={() => void enable(true)}>Load demo profile</button>}
                    {demoProfile && localStorage.getItem(savedLocalProfileKey) &&
                      <button disabled={busy || (isPractice && started && !result) || (mode === 'editor' && Boolean(text))}
                        onClick={() => void returnToLocalProfile()}>Return to local profile</button>}
                  </div>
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
                      <button disabled={busy || (isPractice && started && !result) || (mode === 'editor' && Boolean(text))}
                        onClick={() => void enable(true)}>Load demo profile</button>
                    </div>
                  </>}
                {mode === 'progress' && readScores('').length > 0 && <button className="clear-scores" disabled={busy} onClick={() => {
                  if (!window.confirm('Clear all guest scores saved in this browser?')) return;
                  clearScores('');
                  void loadProgress();
                }}>Clear guest scores</button>}
              </div>
            </section>}
          </div>
          <footer className="settings-footer">
            <button type="button" disabled={settingsLocked} onClick={() => void applyPreset('default')}>
              <Icon name="reset" />Reset to default
            </button>
            <button type="button" className="help-button" aria-label="Help and shortcuts"
              onClick={() => help.current?.showModal()}>?</button>
          </footer>
          <dialog ref={help} className="settings-help" aria-labelledby="settings-help-title">
            <h2 id="settings-help-title">Help &amp; shortcuts</h2>
            <dl>
              <div><dt><kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> <kbd>4</kbd></dt><dd>Open Practice, Free Typing, Progress, or Features when outside a text field.</dd></div>
              <div><dt><kbd>Enter</kbd></dt><dd>Finish the current phrase, or skip before you start typing.</dd></div>
              <div><dt><kbd>↑</kbd> <kbd>↓</kbd> <kbd>Tab</kbd></dt><dd>Move through word suggestions and apply the selected word.</dd></div>
            </dl>
            <p>Relaxed turns on all three input aids. Customized restores your settings from before switching presets. Reset to default resets practice preferences and keeps your scores and calibration.</p>
            <form method="dialog"><button>Close</button></form>
          </dialog>
        </aside>}
      </div>
    </main>
  );
}

function PilotEntry({ order }: { order: PilotOrder }) {
  const [code, setCode] = useState('');
  const [approved, setApproved] = useState(false);
  const [start, setStart] = useState(false);
  if (start) return <App pilot={{ code, order }} />;
  return <main className="pilot-entry"><section className="panel workbench" aria-labelledby="pilot-start">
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
    <p><a href={window.location.pathname}>Return to ordinary practice</a></p>
  </section></main>;
}

const root = document.getElementById('root');
const pilotOrder = new URLSearchParams(window.location.search).get('pilot');
if (root) createRoot(root).render(<StrictMode>
  {pilotOrder === 'ab' || pilotOrder === 'ba' ? <PilotEntry order={pilotOrder} /> : <App />}
</StrictMode>);
