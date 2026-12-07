import type { CorrectionExplanation, Exercise, ExerciseExplanation } from './api';

const labels: Record<ExerciseExplanation['signals'][number]['kind'], string> = {
  letter: 'Letter',
  transition: 'Key transition',
  capital: 'Capitalization',
  repeat: 'Held repeat',
};

function count(value: number) {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 }).format(value);
}

export function ExerciseDetails({ exercise }: { exercise: Exercise }) {
  const info = exercise.explanation;
  if (!info) return <details>
    <summary>Why this phrase?</summary>
    <p>Sample phrases are available while practicing without a local profile or when profile recommendations are unavailable.</p>
  </details>;

  const calibrating = info.eligible_attempts < info.calibration_attempts;
  return <details>
    <summary>Why this phrase?</summary>
    {calibrating ? <p>
      Calibration follows the phrase order. {info.eligible_attempts} of {info.calibration_attempts} eligible attempts recorded.
    </p> : info.strategy === 'fixed' ? <p>Fixed practice follows the phrase order and avoids recently used phrases where possible.</p>
      : info.strategy === 'weak' ? <p>Practice difficult keys favors phrases containing letters with higher estimated error rates.</p>
        : <p>Adaptive practice balances observed letter and transition difficulty, capitalization, repeat signals, practice variety and pace.</p>}
    {!calibrating && <p>The selector used {info.eligible_attempts} eligible attempts. Recent attempts count more toward difficulty estimates.</p>}
    {!calibrating && info.strategy === 'adaptive' && info.capitalization_evidence_met === false &&
      <p>A capitalization miss can guide targeted practice after it is observed in two separate attempts.</p>}
    {info.observed_pace_ms != null && <p>
      Recent pace is roughly {count(info.observed_pace_ms)} ms per key gap. The exercise estimate multiplies it by the number of character gaps.
    </p>}
    {info.pace_budget_seconds != null && <p>
      The pacing guide for this selection was about {count(info.pace_budget_seconds)} seconds. You can finish in your own time.
    </p>}
    {info.signals.length > 0 && <>
      <p>Observed features in this phrase, counted across recent history. The selector also weights more recent attempts more heavily when ranking phrases.</p>
      <ul>{info.signals.map(signal => <li key={`${signal.kind}:${signal.label}`}>
        {labels[signal.kind]} <strong>{signal.label}</strong> had {count(signal.errors)} {signal.kind === 'repeat' ? 'holds that produced repeats' : 'errors'} across {count(signal.observations)} opportunities.
      </li>)}</ul>
    </>}
  </details>;
}

export function CorrectionDetails({ explanation }: { explanation?: CorrectionExplanation }) {
  if (!explanation) return null;
  const automatic = explanation.automatic_rule === 'common_transposition'
    ? 'This replacement matched a built-in common letter swap.'
    : explanation.automatic_rule === 'margin_and_uncommon_input'
      ? 'The entered word was uncommon and the replacement cleared the automatic-change margin.'
      : 'The replacement cleared the suggestion threshold and is available for review.';
  return <details>
    <summary>Why this correction?</summary>
    <p>{automatic} Word ranking considers edit distance, keyboard layout and word frequency.</p>
    <p>The leading word scored {count(explanation.margin)} points above the runner-up. The minimum suggestion margin was {count(explanation.minimum_margin)} points. These are ranking points.</p>
    {explanation.edit_kinds.length > 0 && <p>Edits in this replacement include {explanation.edit_kinds.map(kind => kind.replaceAll('_', ' ')).join(', ')}.</p>}
    {explanation.personal_edit_observations > 0 && <p>Matching personal edit observations in the correction history totaled {count(explanation.personal_edit_observations)}.</p>}
    {explanation.preceding_word_pair_count > 0 && <p>The preceding word and replacement appeared together {count(explanation.preceding_word_pair_count)} times in the active phrase counts.</p>}
    {explanation.uses_runtime_priors === false && <p>This installation used its built-in word and phrase settings.</p>}
  </details>;
}

export function ScoreDetails() {
  return <details>
    <summary>How your scores are calculated</summary>
    <ul>
      <li>Character error rate divides the edit distance between the submitted text and the full prompt by the number of characters in the prompt. A neighboring letter swap counts as one edit.</li>
      <li>Effective speed subtracts that edit distance from the prompt length, floors it at zero, then divides by five characters per word and by active minutes. Timing begins with the first input and excludes time spent paused.</li>
      <li>Manual corrections count deletion actions and undone app corrections.</li>
      <li>Scores reflect the text you submit, including any assistance you used. Separate history groups show whether an app correction or repeat filter was applied.</li>
    </ul>
  </details>;
}

export function Methodology() {
  return <details>
    <summary>How AdaType adapts</summary>
    <p>The live selector estimates difficulty from recorded practice and pooled starting values. It updates with saved attempts and uses recent key timing for duration guidance. The word ranker can use saved edit patterns and correction feedback.</p>
    <details>
      <summary>Technical methods and evidence</summary>
      <p>Letter, transition and modifier rates shrink toward personal averages with 12 prior observations per feature. Personal aggregate rates use 60 prior observations from pooled values. The latest eight eligible attempts have full weight, with older observations weighted at 0.35.</p>
      <p>Duration forecasts use recent median key gaps and can underestimate longer gaps and repairs. The word ranker scores replacements from frequency, weighted edit distance and previous-word counts. The automatic rule uses a margin of at least 1.1 points for uncommon input, or a built-in swap. A local research file can impose a higher minimum margin.</p>
      <p>Experimental regression models are evaluated offline. Recorded donor timing and simulated error probes support the research. In the final held-out synthetic benchmark, pooled correction and correction personalized after 16 attempts differed by about 0.004 percentage points of character error. The confidence interval included zero. Human learning and benefit for people with motor impairments remain untested.</p>
    </details>
  </details>;
}
