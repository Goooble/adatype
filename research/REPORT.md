# AdaType offline evaluation

## What was evaluated

AdaType offers personal calibration, word-boundary correction, held-key filtering, and adaptive practice. This evaluation uses historical typing data and seeded simulation. It measures offline correction and the difficulty of prompts selected by each practice strategy. A volunteer pilot would be needed to measure sustained learning and real changes in typing effort.

## Data and splits

- **Aalto:** The complete archive passed its ZIP integrity check. The fixed seed sampled 1,600 participant files, yielding 24,000 trials and 1,169,933 keystroke rows. 7,865 trials passed both partition rules and text replay verification. Counts by split were 7,226 training, 367 validation, and 272 test. Replay supports printable keys, spaces, and recorded backspaces. Excluded and unsupported records are counted in the audit. [Aalto dataset](https://userinterfaces.aalto.fi/136Mkeystrokes/)
- **Tappy, neuroQWERTY, Mendeley:** Publisher checksums were verified. These datasets characterize timing. Tappy supplied the simulator’s pooled hold and latency medians. The parser observed roughly 9.32 million rows in Tappy, 177,513 in neuroQWERTY, and 40.52 million in Mendeley. Mendeley and Tappy used the same logging software, and cohort overlap remains unresolved. [Tappy](https://physionet.org/content/tappy/1.0.0/) · [neuroQWERTY](https://physionet.org/content/nqmitcsxpd/1.0.0/) · [Mendeley Data](https://data.mendeley.com/datasets/z39mhdsynx/3)
- **York:** All 500 phrases were verified. The first 30 of the held-out set supplied the synthetic test prompt bank. Normalized York phrases were excluded from Aalto model and language training. [York University phrase set](https://www.yorku.ca/mack/RN-PhraseSet.html)
- **CHI 2026:** The published study informed design context. A public dataset release remains unverified. [Author-hosted paper](https://www.mingmingfan.com/papers/CHI26-CerebralPalsyTyping.pdf)

Aalto splits require both the participant and normalized prompt to fall in the same partition. The first two eligible trials of each correction-evaluation participant or profile serve as calibration. Later trials are scored before updating the personal edit model. All trials use only past observations for per-user difficulty features. Synthetic test profiles have separate IDs, greater simulated severity, and a clustered error mechanism.

## Correction results

| Condition | Synthetic character error rate | Aalto character error rate |
|---|---:|---:|
| Off | 13.49% | 1.06% |
| Generic | 9.78% | 1.00% |
| Personalized | 9.60% | 1.00% |
| Personalized with context disabled | 9.60% | 1.00% |
| Personalized with repeat filter | 7.94% | See note below |

Synthetic results cover 144 trials after calibration from 24 profiles. Aalto correction results cover 44 replay trials with enough preceding observations for calibration. The Aalto replay compares final historical text with a hypothetical corrected result. Browser-held repeat flags are available in simulation, so the repeat-filter comparison uses synthetic results. No false changes were detected among the already-correct words that could be aligned to the target, covering 410 synthetic words and 345 Aalto words. Ambiguous and unmatched tokens are outside this denominator.

Personalized correction reduced synthetic error by 0.18 percentage points relative to generic correction. The paired profile-level 95% bootstrap interval was −0.38 to −0.02 percentage points. The Aalto results showed no advantage from personalization over the generic result in this sample. The generated benchmark JSON includes grouped bootstrap intervals against the unassisted baseline, calibration-exposure results, and effective WPM estimates. Effective WPM uses the original attempt duration for every replay condition and therefore does not measure interaction time saved. Manual correction counts are observed backspaces where available and are held constant across replay conditions.

## Difficulty and practice results

| Data | Error model selected on validation | Held-out average precision | Latency model selected on validation | Held-out median absolute error |
|---|---|---:|---|---:|
| Synthetic | Logistic regression | 0.315 | Boosted trees | 39 ms |
| Aalto | Logistic regression | 0.007 | Pooled timing baseline | 73 ms |

On the 24 held-out synthetic profiles, the selected prompts had a mean error rate of 12.53% with fixed sequencing, 13.29% with weak-key practice, and 11.87% with adaptive ranking. Adaptive ranking averaged 0.65 percentage points lower than fixed sequencing, with a paired profile-level 95% bootstrap interval of −1.54 to +0.29 percentage points. This comparison measures which prompts the strategy selected. Participants do not learn in this replay.

## Week 3–4 frozen-calibration evaluation

The standalone simulator generated 832 trials from 104 profiles. Training, validation, and test have disjoint profile IDs and prompts. The test generator uses greater severity and clustered errors. Split files contain the intended text, actual text, timestamped press and release events, injected edits, and alignment. Each file is pinned by its SHA-256 in the generated manifest.

The standalone difficulty trainer adds recent key-hold medians and inter-key variability. It selects models on validation data and freezes each validation and test profile after its first two eligible trials. These results use a different evaluation protocol from the exploratory online-history benchmark above.

| Held-out source | Scored profiles and trials | Selected error model | Average precision | Brier score | Selected latency model | Median absolute error |
|---|---:|---|---:|---:|---|---:|
| Synthetic | 24 / 144 | Logistic regression | 0.291 | 0.134 | Boosted trees | 43.8 ms |
| Aalto | 36 / 44 | Logistic regression | 0.013 | 0.006 | Pooled baseline | 70.0 ms |

Only 36 of 149 held-out Aalto participants had visible trials beyond the calibration prefix after applying the replay and split rules. The low Aalto average precision limits the use of the error model. Brier score alone can look favorable when errors are rare.

## Timing sensitivity

The same 192 synthetic trials were replayed with each source’s pooled hold and inter-key latency medians. The phrase, profile, and simulated error seed were held fixed. The effective WPM column reports simulated typing speed under each timing assumption.

| Timing source | Hold median | Inter-key latency median | Simulated effective WPM |
|---|---:|---:|---:|
| Tappy | 102 ms | 230 ms | 40.86 |
| neuroQWERTY | 104 ms | 288 ms | 32.71 |
| Mendeley | 104 ms | 236 ms | 39.82 |

## Reproduction and interpretation

Follow the [repository commands](../README.md#research-workflow). The input lock lists the pinned publisher files and their SHA-256 hashes. The benchmark emits the full validation and test tables, runtime priors, and a chart in the local processed-data directory.

The strong simulated repeat-filter result is evidence about the simulator’s injected repeats. The small Aalto replay effect, low predictive precision, and lack of a volunteer pilot limit claims about everyday typing outcomes. The [pilot protocol](PILOT.md) defines the future volunteer study, which requires institutional approval and informed consent.

## Weeks 3–4 verification and Aalto diagnosis

The original Aalto logistic regression AP of **0.01294** reproduces from exported predictions. There are **9 positive labels in 1,493 positions**. The constant-score baseline is 0.00603, and the median AP from 5,000 random rankings is 0.00770. The random 95th percentile is 0.02424, and 16.2% of random rankings matched or exceeded the fitted logistic regression. This is a descriptive reference that ignores within-participant dependence. The original transition-rate, population per-key, and personalized per-key baselines scored 0.00676, 0.00915, and 0.00778 AP, respectively. Synthetic test prevalence was 16.16% (533/3,299), roughly 27 times that of Aalto. Its error patterns are explicitly generated from key difficulty and profile severity.

### Verified problems and fixes

| Finding | Evidence and change |
|---|---|
| Final-text labels undercounted some error types | The original letter-position extractor dropped insertions and emitted one record for a two-position swap. The new extractor attributes each alphabetic insertion to the following adjacent letter, or the preceding adjacent letter when needed, and emits both swap positions. Omission labels remain attached to the intended letter. Intent within runs of identical letters can be ambiguous, so this is a deterministic scoring convention. |
| The replay filter discarded usable final text | All 12,734 imported participant–trial pairs matched the raw prompt and submitted-text fields. The training filter excluded 4,475 trials, with 890 positive labels even under the old rules. The expanded classifier trains on submitted text from all 11,701 training trials. Training examples rise from 234,924 to 390,099 and corrected positives from 1,269 to 2,502. Validation and test membership and their two-trial calibration prefixes stay fixed. |
| Backspaces disrupted timing recovery | Among 8,761 verified replays, 5,091 include a backspace that removed a printable event, and 4,042 of those still ended with an exact transcript. The audit reconstructs the surviving buffer and recognizes the publisher's Caps Lock token. It recovered 896 replayable trials outside the original gate. The timing extractor keeps verified surviving presses and adjacent matched letters, and excludes intervals spanning a backspace. On the fixed validation cohort, timed positions increased from 932 to 1,793. |
| Calibration and evaluation are sparse | Only 54 validation and 36 test participants have any verified trials after two-trial calibration. Three validation participants and one test participant have enough verified trials for a four-trial prefix plus a scored trial. Using the same validation examples, simple key personalization gives AP 0.01059, 0.01078, and 0.00986 after zero, one, and two calibration trials. That is insufficient evidence for a robust personalization gain or for judging longer calibration. |

There are 63,400 records with a blank key token in the audited raw subset, plus cursor and navigation controls. Timing stays unavailable when surviving presses cannot be verified against the final text. Backspace records document 18,559 deleted printable events in verified trials, including deletion of some correct text. Those events are useful for studying editing effort under a separate target. They cannot reliably define the intended first-attempt key.

### Matched results and adaptive-practice decision

All comparisons below use the corrected final-text target and the same 1,493 test positions, now with **10 positives**. The analysis refits the original feature and model configurations on corrected labels. Training alternatives and the ranking model are chosen using validation only. The rule maximizes AP among candidates whose Brier loss is within 5% of the constant baseline, with lower Brier as tie-breaker. Boosted trees with the original timing features were selected (validation AP 0.01675). Boosted validation AP was 0.00966 with replayed timing and 0.01093 after expanding final-text training. Class weighting did not improve logistic validation AP and increased Brier from about 0.0065 to 0.25. These runs support the data fixes and retaining simple baselines for interpretation. They do not support promoting a more complex classifier.

| Model or reference | Corrected-target test AP | Test Brier |
|---|---:|---:|
| Constant prevalence, expanded training | 0.00670 | 0.00665 |
| Original transition-rate baseline, corrected labels | 0.00775 | 0.01390 |
| Original logistic regression, corrected labels | 0.00963 | 0.00665 |
| Original boosted, corrected labels, selected on validation | 0.00920 | 0.00674 |
| Replayed timing, logistic regression | 0.00959 | 0.00665 |
| Replayed timing, boosted | 0.00970 | 0.00666 |
| Expanded training, logistic regression | 0.01039 | 0.00665 |
| Expanded training, boosted | 0.02913 | 0.00663 |
| Population per-key rate, expanded training | 0.00891 | 0.00665 |
| Personalized per-key rate, expanded training | 0.00839 | 0.00668 |

Expanded-training boosting ranked two positive examples in its first 25 test predictions. Its 0.02913 test AP is a promising observation, but its validation AP was lower than the selected model's and the test has only ten positives. Model selection stays with the validation decision and this result warrants independent replication before use.

The earlier claim about the pooled baseline applies to **latency**. On the original labels it scored 70.00 ms median absolute error, compared with 70.09 ms for boosted trees and 82.85 ms for Ridge. Of 626 predictions, 478 pooled predictions were exactly 180 ms, its fallback. A central timing estimate is competitive under absolute error and sparse histories. The 0.09 ms difference offers little evidence that it is generally superior.

When letter risks are averaged per exercise, the personalized statistical model had a test rank correlation of 0.31 and a mean absolute error of 1.16 percentage points, compared with 0.21 and 1.22 points for the population key model. Only seven of 44 exercises had a positive final error. Per-key aggregates with at least three opportunities covered 228 participant–key pairs and only six had a positive; rank correlations were 0.07 personalized and 0.11 population. These results do not establish a reliable improvement from personalization. For adaptive practice, use a simple exposure-aware rule with pooled rates for sparse history and revisit the estimate after more repeated observations. Treat per-letter predicted errors as an experimental signal. Exercise-level targets such as measured completion time or manual correction burden are clearer candidates for future validation.

The evidence points first to rare, partially observed final-text errors and the small fixed evaluation cohort. Label and timing problems were verified and corrected. On the original test, 904 of 1,493 positions had zero earlier exposures for their transition, while 95 had zero earlier exposures for the target key. Key-level estimates have more support, but the available observations cannot isolate weak features from unmeasured context or inherent unpredictability. These diagnostics support leaving the live model selection alone.

Run the commands under [Weeks 3–4 diagnostic audit](../README.md#weeks-34-diagnostic-audit). The [Jupyter notebook](WEEKS_3_4_AUDIT.ipynb) checks simulator probabilities, raw and derived features, split boundaries, and independently computes AP, Brier, and median absolute error from the exported predictions. The original implementation, experimental configurations, and outputs remain available for comparison.

## Motor-first simulator and models

The motor-first pipeline uses Mendeley v3 as its canonical naturalistic timing source and neuroQWERTY as an independent timing comparison. It retains the earlier Tappy-anchored simulator, Aalto analysis and correction artifacts. The new artifacts are local, CPU-only, and stored under `data/processed/motor_first/`. Reproduce the run with the [motor-first commands](../README.md#motor-first-simulator-and-models).

### What changed and what supports it

| Empirical inputs | Scenario assumptions |
|---|---|
| Contiguous paired hold and inter-key observations from Mendeley participants with a positive Parkinson flag, using a two-second gap cutoff and one- and five-second sensitivity runs. Equal participant weighting for the timing fit and bounded block reservoirs for repeated observations. | Active-window cutoffs, minimum and maximum block sizes of 8 and 32, a reservoir cap of 32 blocks per participant, and selecting the upper half by median gap or spread for slow and inconsistent scenarios. |
| Timing variability preserves the order and dependence within observed blocks. Place all records from a given person in one split. Tappy stays a historical reference because of release overlap. | Injection probabilities are 0%, 0.5%, 2%, and 5% per eligible action, with 10% single-mechanism stress scenarios in test. Geometry, mechanism choice, and timing of perturbations are engineering assumptions. They are not estimated clinical rates. |
| The literature supports separating long-held repeats, bounce, reach errors, and modifier difficulty. The raw archives support measured timing, including within-person variability. [Motor-first review](STUDY_DESIGN.md#proposed-motor-first-data-strategy) | Repeat delay and period are 350 and 65 ms. On an injected repeat, the hold completes before the next deliberate action. Bounce is represented as two physical presses. Repair is scripted at a word boundary with assumed probabilities of 0%, 50%, or 90%. |

There are 16,000 trials from 1,000 profiles, with 700 training, 150 validation, and 150 test profiles. Each has 16 different prompts, and correction uses the first four for calibration and scores the following 12. Prompt and timing-donor sets are disjoint across synthetic splits. Simulator donors come only from the Mendeley training partition. The six scenario families are slow, inconsistent, repeat-prone, reach-limited, modifier difficulty, and mixed. The realized event rates were about 0%, 0.5%, 2%, 5%, and 10% on the respective eligible opportunities. Every trial passed timestamp, key-state, and final-text replay checks.

### Timing fidelity and prediction

The distance below is the one-dimensional Wasserstein distance in milliseconds, with equal samples per participant or synthetic profile. Smaller values mean closer distributions. Legacy and motor-first comparisons use the same prompts and zero-injection test profiles so that timing fidelity can be assessed independently of assumed errors.

| Real reference | Quantity | Legacy simulator | Motor-first simulator |
|---|---|---:|---:|
| Held-out Mendeley | Hold | 23.1 ms | 9.8 ms |
| Held-out Mendeley | Inter-key interval | 72.1 ms | 10.1 ms |
| Independent neuroQWERTY | Hold | 28.0 ms | 22.2 ms |
| Independent neuroQWERTY | Inter-key interval | 202.7 ms | 169.6 ms |

The simulator matches its naturalistic source family substantially better. Transfer to the laboratory source remains limited. Its median inter-key interval was about 266 ms versus 347 ms externally, and its 90th percentile was about 527 ms versus 943 ms. These comparisons concern timing under the chosen filters, and the observed differences can include task, cohort, and logger effects.

A small Ridge model trained on compatible Mendeley timing uses only the preceding four observed keystrokes' holds and intervals. It was selected on Mendeley validation. NeuroQWERTY was reserved for independent testing. Its named controls and mouse events break eligible sequences, and its gaps are derived from press timestamps.

| Active cutoff | Mendeley pooled median MAE | Mendeley Ridge MAE | neuroQWERTY recent-history MAE | neuroQWERTY Ridge MAE |
|---|---:|---:|---:|---:|
| 1 second | 126.6 ms | 100.1 ms | 135.4 ms | 137.7 ms |
| 2 seconds | 129.8 ms | 101.7 ms | 203.0 ms | 199.8 ms |
| 5 seconds | 136.8 ms | 107.4 ms | 289.3 ms | 276.3 ms |

MAE is averaged per participant before averaging across participants. At two seconds, the independent test contains 42 people and the Mendeley test contains 70. Recent history already explains much of the useful timing signal. The modest additional Ridge benefit varies with the active-gap definition. Prediction of next-keystroke timing is an offline result. It does not establish improved exercise selection or typing performance.

### Correction and estimated typing effort

The new lexical model learns smoothed edit probabilities from synthetic training words and uses a small keyboard-geometry prior. The personalized variant adds four past trials per profile with shrinkage toward the trained population model. Both thresholds were selected on validation to minimize pre-repair error subject to a proposed cap of 0.2 false changes per 100 words. Both selected a score margin of 0.4. The legacy automatic comparator uses the existing pooled correction logic and historical runtime priors. Only 57 of 150 test profiles had a word error during their calibration trials.

| Method | Final CER | Correction precision | Correction recall | False changes / 100 words | Manual actions / trial | Simulated effective WPM |
|---|---:|---:|---:|---:|---:|---:|
| Correction off | 1.48% | — | 0% | 0.000 | 1.13 | 38.92 |
| Legacy automatic correction | 1.26% | 91.4% | 26.7% | 0.000 | 0.87 | 39.24 |
| Retrained pooled correction | 1.36% | 91.1% | 15.4% | 0.000 | 1.00 | 39.09 |
| Retrained personalized correction | 1.37% | 80.5% | 15.0% | 0.034 | 0.99 | 39.06 |
| Held-key repeat filter alone | 0.49% | 98.1% | 44.6% | 0.000 | 0.54 | 39.64 |

This comparison covers 1,800 test trials. Precision is the share of changes that produce the intended word. Recall is the share of initially wrong words restored by the method. False changes are edits to originally correct words. Wrong replacements of initially incorrect words also count against precision. Manual actions count planned simulated Backspace and retyping presses. Effective WPM uses modeled time after replaying any remaining planned repairs, with zero assistance delay or cognitive cost. These are synthetic counterfactuals.

The retrained lexical models offered no clear advantage over the legacy comparator. Personalization made four false changes and reduced precision on this trial set. Its case-insensitive edit channel cannot learn case-only modifier errors. The reach scenario uses omissions and keyboard-adjacent errors across eligible letters, with no measured personal reach map.

The repeat filter performed best in these scenarios because it received an explicit repeat flag from the simulator and the test deliberately included repeat-heavy stress cases. It preserved separate physical presses and cannot remove a bounce using that flag alone. The result supports testing this narrowly defined feature with real users. It does not estimate everyday benefit or justify automatically suppressing repeats in all contexts.

On the secondary Aalto benchmark of 44 replay-verified trials, final-text CER was 0.86% with correction off, 0.80% for legacy automatic correction, and 0.86% for the retrained pooled model. The threshold was frozen before this check. Aalto played no role in optimizing the new correction model.

Keep the artifact-backed timing model as a research candidate and retain the existing lexical behavior. A target-user study with intentional repeats, correction accuracy, false changes, active typing speed, and manual edit burden is needed to establish practical benefit.
