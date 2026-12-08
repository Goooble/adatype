import { Fragment, useId, useState } from 'react';
import type { AdaptivePromptExplanation, Exercise } from './api';

function FocusEvidence({ explanation }: { explanation: AdaptivePromptExplanation }) {
  const { feature, focus, extra_letter, observation, matching_words, practice_words } = explanation;
  const target = [...focus.toUpperCase()].join(' → ');
  const messages = {
    error: `You’ve mistyped or missed ${target} in recent practice.`,
    gap: `This letter pair took longer than your typical transition.`,
    hold: `You’ve held ${target} longer than your typical keypress.`,
    repeat: `You’ve repeated ${target} where the prompt called for it once.`,
    insert: `You’ve inserted ${extra_letter?.toUpperCase()} between these letters.`,
  };
  const counts = {
    error: 'letter errors',
    repeat: 'unexpected repeats',
    insert: 'extra letters',
  };
  const timing = 'median_ms' in observation;
  const demo = explanation.source === 'demo';
  return <div className="prompt-explanation">
    <div className="prompt-focus">
      <span className="prompt-focus-key">{target}</span>
      <p>{demo ? 'Selected from simulated typing in the demo profile.' : messages[feature]}</p>
    </div>
    <div className="prompt-evidence">
      {timing ? <>
        <div><strong>{Math.round(observation.median_ms)} ms</strong>
          <span>Median for {target} · {observation.count} samples</span></div>
        <div><strong>{Math.round(observation.typical_ms)} ms</strong>
          <span>{demo ? 'Demo median' : 'Your typical'} {feature === 'gap' ? 'transition' : 'key hold'}</span></div>
      </> : <div>
        <strong>{observation.errors} / {observation.count}</strong>
        <span>{feature === 'gap' || feature === 'hold' ? 'observations' : counts[feature]} / opportunities</span>
      </div>}
      <div>
        <strong>{matching_words} of {practice_words} words</strong>
        <span>Include the target in the middle practice block</span>
        <span className="prompt-dose" aria-hidden="true">
          {Array.from({ length: practice_words }, (_, index) =>
            <i key={index} data-targeted={index < matching_words} />)}
        </span>
      </div>
    </div>
    <p className="prompt-legend"><span><mark>Highlight</mark> Practice target</span>
      <span>The opening words repeat at the end so AdaType can measure the same pattern twice.</span></p>
  </div>;
}

export function PracticePrompt({ exercise, pilot }: { exercise: Exercise; pilot: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const explanationId = useId();
  const explanation = pilot ? undefined : exercise.explanation;
  const adaptive = explanation?.kind === 'adaptive' ? explanation : undefined;
  const ranges = expanded ? adaptive?.highlights ?? [] : [];
  const note = explanation?.kind === 'calibration' || exercise.reason === 'Calibration'
    ? 'AdaType uses this prompt to collect enough typing data to personalize practice.'
    : explanation?.kind === 'constraints'
      ? 'AdaType found a practice target but could not build a targeted prompt with the available words and your letter exclusions.'
      : explanation?.kind === 'general'
        ? 'Your recent typing has yet to show a consistent target. This prompt covers a range of common letters.'
        : exercise.reason === 'Offline practice'
          ? 'Your profile prompt was unavailable, so AdaType picked a built-in phrase.'
          : exercise.reason === 'General practice' && !pilot
            ? 'General practice rotates through built-in phrases that fit your letter preferences.'
            : undefined;
  return <div className="prompt">
    <div className="prompt-meta">
      <p className="prompt-reason">{exercise.reason}{adaptive?.source === 'demo' && ' · Demo sample'}</p>
      {exercise.estimated_seconds != null && <p className="muted">About {Math.max(1, Math.round(exercise.estimated_seconds))} seconds at {adaptive?.source === 'demo' ? 'the demo pace' : 'your recent pace'}</p>}
      {(adaptive || note) && <button type="button" className="prompt-explanation-toggle"
        aria-expanded={expanded} aria-controls={explanationId} onClick={() => setExpanded(open => !open)}>
        Why this prompt? <span aria-hidden="true">{expanded ? '−' : '+'}</span>
      </button>}
    </div>
    <p id="prompt-text">{ranges.map(([start, end], index) => <Fragment key={start}>
      {exercise.text.slice(index ? ranges[index - 1][1] : 0, start)}<mark>{exercise.text.slice(start, end)}</mark>
    </Fragment>)}{exercise.text.slice(ranges.at(-1)?.[1] ?? 0)}</p>
    {(adaptive || note) && <div id={explanationId} hidden={!expanded}>
      {adaptive && <FocusEvidence explanation={adaptive} />}
      {note && <p className="muted prompt-explanation-note">{note}</p>}
    </div>}
  </div>;
}
