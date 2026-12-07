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
| The literature supports separating long-held repeats, bounce, reach errors, and modifier difficulty. The raw archives support measured timing, including within-person variability. [Motor-first review](STUDY_DESIGN.md#approved-motor-first-data-strategy) | Repeat delay and period are 350 and 65 ms. On an injected repeat, the hold completes before the next deliberate action. Bounce is represented as two physical presses. Repair is scripted at a word boundary with assumed probabilities of 0%, 50%, or 90%. |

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

A small Ridge model trained on Mendeley uses the four preceding gaps and completed holds. The table preserves the retrospective benchmark. The latest hold leaks future information at keydown, so the Ridge values do not measure prospective prediction. The gap-only diagnostic below uses features known at keydown. Mendeley supplied validation, and neuroQWERTY supplied the external comparison. Named controls and mouse events break eligible neuroQWERTY sequences, and its gaps come from press timestamps. [Timing audit](#timing-model-and-an-exercise-duration-feature)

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

## Independent motor-first verification

### Dataset separation and metrics

- The downloaded source files matched the locked checksums. The assembled Mendeley archive matched the concatenated source parts. All 266 Tappy participant codes and 622 timing filenames also occur in Mendeley, with 539 byte-identical files. Motor-first timing and donor selection use Mendeley. Tappy is a historical comparator.
- Mendeley timing partitions separate participants. The neuroQWERTY external benchmark keeps all visits for each of its 42 eligible people under one source identifier, including 18 people with multiple visits. Neither archive provides a cross-study identity key, so separation is verified within each release and by source.
- Checksums and event replay passed for all 16,000 synthetic trials. The 700/150/150 profile, 16/16/16 prompt and 175/52/38 donor splits have zero overlap within each category. All synthetic donors come from the Mendeley timing-training partition. Each profile has 16 different prompts, and the first four are the only personal calibration inputs. Aalto participants and prompts are disjoint across its own splits. The retrained correction model's saved edit counts match the synthetic training trials.
- A separate scorer reproduced participant-balanced timing MAE at all three cutoffs, timing-fidelity distances, injection rates, and synthetic and Aalto correction metrics. Both retrained correction thresholds reproduce as 0.4 from validation. Aalto reproduces as 16, 15, and 16 final edits over 1,871 intended characters for correction off, legacy automatic, and retrained pooled correction, respectively. The scripts read the frozen artifacts and reuse correction inference while scoring independently. [Reproduction commands](../README.md#verify-the-frozen-motor-first-run)
- One motor-first test prompt appeared in the legacy threshold-selection set. It was held out from motor-first fitting. Removing it in a sensitivity check leaves 1,686 trials, and legacy automatic correction still has lower final CER than retrained pooled and personalized correction (1.229%, 1.320%, and 1.331%, respectively).

### Repeat suppression

| Chromium input | Filter off | Filter on |
|---|---|---|
| One `t` press and two browser repeat events | `ttt` | `t` |
| Separate physical-style presses in `letter` | — | `letter` |
| Two separate `t` presses, also representative of contact bounce | — | `tt` |
| Intentionally held uppercase `T` | — | `T` |
| Held Space and Backspace | — | Both continue to repeat |

The optional setting filters repeat-flagged ASCII letters. Deliberately holding a letter and accidentally holding it produce the same signal, so both lose the repeated characters. It preserves intentional double letters entered as separate presses and also preserves bounce that arrives as separate presses. The browser checks exercised actual text insertion and deletion with supplied repeat flags. Hardware and operating-system repeat generation remain untested. The synthetic error grid supplies accidental held repeats and separate bounce, so its low false-change count says little about the cost to people who deliberately use held repeats.

### Timing model and an exercise-duration feature

The published Ridge metrics reproduce, but the feature vector uses the completed hold of the most recent key. That hold is unknown at its keydown and, for overlapping presses, sometimes stays unknown until after the target keydown. At the two-second cutoff, the last hold overlaps the target press in 8.51% of Mendeley test rows and 6.59% of neuroQWERTY rows. The published result is a retrospective benchmark. A diagnostic Ridge fit used only the three gap features already available at decision time and the original Mendeley training participants. It ran in memory without changing the frozen model.

| Two-second partition | Four-gap geometric mean MAE | Published Ridge MAE | Gap-only Ridge MAE |
|---|---:|---:|---:|
| Mendeley validation, 62 people | 107.17 ms | 105.82 ms | 106.17 ms |
| Mendeley test, 70 people | 105.53 ms | 101.71 ms | 102.05 ms |
| neuroQWERTY external, 42 people | 202.99 ms | 199.84 ms | 200.75 ms |

At two seconds, the published Ridge advantage over recent history is 3.82 ms on Mendeley (paired participant bootstrap 95% interval 2.16 to 5.57 ms) and 3.15 ms externally (−2.64 to 7.33 ms). The external advantage reverses at the one-second cutoff. The gap-only model retains most of the improvement at two seconds, and no result here establishes better exercise-duration estimates.

An optional short-practice setting could select a prompt to fit a user's chosen active-time budget. Capture recent, compatible press-to-press gaps during practice. At a prompt boundary, estimate pace with the recent geometric mean and multiply it by the candidate prompt's number of key transitions for a rough active-time estimate. Select a length that fits the budget while retaining the existing key targets. The estimate would guide prompt choice and leave completion to the user. The model estimates general pace, so phrases of the same length receive the same timing estimate. Its training target excludes idle gaps and cannot account for breaks, planning, or repair effort.

Use recent history for the first pacing comparison. Keep Ridge offline until a consented in-app evaluation shows that it improves active-duration estimates or the share of exercises that fit the user's budget. The live app continues to use the legacy correction logic and optional runtime priors. Phrase ranking uses practice history with existing defaults and priors. The motor-first timing and correction artifacts stay offline, and the motor-first pipeline is the primary research foundation for subsequent work.

## Week 5 personalized autocorrection

Week 5 locked the existing simulator, datasets, and evaluation artifacts by SHA-256 and kept a Git-ignored copy. It used the frozen motor-first training edit counts and prompt language as the primary labelled evidence. Timing remains offline, with the retrospective leakage and gap-only results documented above. Optional held-key filtering still treats intentional and accidental held letters alike. [Frozen manifest](motor-first-frozen.sha256)

**Why the original model underperformed.** On the 1,800 validation trials, the original all-word scoring found 404 wrong words. The pooled ranker corrected 97. For 88, the intended word was missing from the candidate set. Another 193 reached ranking but failed to produce the intended change because of ranking, confidence, or case. The remaining 26 hit the known-word gate, were case-only errors, or were ineligible. The original personalized model lost 39 pooled fixes and recovered 11 additional words, and made 11 wrong replacements versus five for pooled. Only 40 of 150 profiles had any pre-repair calibration error, and 31 had an error in what they actually submitted. For 28 of 404 wrong words, the validation error shared an edit with the person's submitted calibration. Only 12 shared an edit seen at least twice. The submitted-history numbers are closer to the evidence available to the app.

**What changed.** The offline candidate reuses the legacy geometry and common-word protection. The validation comparison varied the source of edit counts and allowed a narrow fallback for unfamiliar words with a run of at least three identical letters. The fallback can shorten one run to one or two letters. It preserves existing double letters. The personalization layer only adds a proposal when pooled correction abstains and the proposal uses an edit supported by both the user's submitted calibration and motor-first training. Validation selected the repeat-run fallback and a two-observation minimum. The personalized variant tied the pooled variant on validation. Motor-first geometry alone had 0.42% final CER on validation, and adding run candidates lowered it to 0.30%. Live-style legacy had 0.41% CER.

**How the comparison replayed the app.** Only nonfinal observed words ended by a space can be corrected. The trials finish after the final word. All methods use the same observed prior word as context and replay the same planned repairs. The live-style legacy variant approximates stored profile edits by aligning the first four submitted, unassisted calibration trials. The frozen Week 4 personal baseline retains its richer pre-repair calibration. No arm has interactive feedback or reproduces asynchronous editing. Validation selected the configuration before the test replay. The original profile, prompt and donor partitions were preserved.

### Held-out correction results

These results cover 1,800 trials from 150 profiles with repeat filtering off. Precision counts all applied changes, including incorrect replacements of already-wrong words. Recall uses the 645 wrong completed words as its denominator. False changes count edits to initially correct completed words. Manual actions are simulated Backspace and retyping presses.

| Method | Precision | Recall | False changes per 100 correct words | Final CER | Manual actions per trial |
|---|---:|---:|---:|---:|---:|
| Correction off | — | 0.0% | 0.000 | 1.480% | 1.129 |
| Legacy pooled | 91.4% | 26.5% | 0.000 | 1.297% | 0.953 |
| Legacy with profile history | 91.6% | 27.0% | 0.000 | 1.292% | 0.951 |
| Week 4 motor-first pooled | 90.7% | 16.6% | 0.000 | 1.372% | 1.021 |
| Week 4 motor-first personalized | 79.1% | 15.8% | 0.043 (4) | 1.387% | 1.022 |
| Week 5 pooled | 93.8% | 51.2% | 0.000 | 0.877% | 0.692 |
| Week 5 personalized | 93.8% | 51.3% | 0.000 | 0.876% | 0.692 |

Compared with legacy profile correction, Week 5 lowered CER by 0.416 percentage points (95% paired profile-bootstrap interval 0.200 to 0.694) and saved 0.259 manual actions per trial (95% interval 0.105 to 0.445). The 10% stress tier accounted for 191 of the 250 fewer final edits. On the remaining 1,440 trials, CER went from 0.430% to 0.306%, and actions fell from 0.419 to 0.325 per trial. Personal calibration contributed one extra correct change and saved zero additional manual actions compared with the new pooled rule.

With held-key filtering enabled, filter alone yielded 0.493% CER. Legacy profile correction yielded 0.371% CER and 0.400 actions per trial. Week 5 yielded 0.375% CER and 0.394 actions, with 94.0% precision, 35.8% recall and zero false changes. Both paired intervals included zero. The filter and the new pooled rule address many of the same errors. The simulator supplies known repeat flags and has limited coverage of deliberate letter stretching, names, and valid-word substitutions.

**Deployment decision.** Keep the live correction model. The candidate met the predeclared minimum gains with repeat filtering off (0.10 percentage points of CER and 10% fewer manual actions), the paired-interval check, and the precision and false-change limits. It missed the requirement to match legacy CER with filtering on. The single new personal fix offers little practical evidence for personalization. These results support a narrow repeat-recovery hypothesis for future testing with actual keyboard users. [Independent reproduction commands](../README.md#week-5-correction-experiment)

## Week 6 adaptive practice

**Audit and implementation.** The previous selector used letter error counts and a fixed 14% challenge target. It averaged per-attempt transition medians without their exposure counts and charged untyped suffixes as errors when an attempt ended early. The app now separates letters, adjacent-letter transitions, capitalization misses and held-repeat observations. The live prompt bank adds three short lowercase prompts and three short prompts with a capital letter. Existing prompt IDs and historical research banks are preserved.

**AIML component.** This is an interpretable statistical learner. Its inputs are intended letter and transition opportunities in the attempted prefix, errors in the reconstructed pre-assistance text, valid press-to-press timing, undo and other manual edits, applied word corrections, held repeats, and recent exercise history. Rates borrow 12 pseudo-observations from the person's pooled rate for each feature type. Those pooled rates in turn borrow 60 pseudo-observations from the motor-first training aggregate. Unseen features use pooled estimates and repeated observations gradually take over. Transition delays use exposure counts and shrink toward the person's pace. The latest eight eligible attempts have full weight, with older attempts in the 60-attempt window weighted at 0.35. Older saved records retain scores and prompt rotation. The trainer calibrates on new summaries because older records lack the necessary exposure information.

**Decision and output.** Fixed cycles through prompt order. Weak-key ranks by average estimated letter error. Adaptive ranks candidates by relative letter and transition difficulty, capital-letter misses, and coverage of underpracticed letters. It favors less-recent prompts and reduces the nominal ten-second budget when rhythm is variable or correction burden is high. With observed pace, it considers prompts within 20% of the budget or of the shortest available estimate, whichever is larger. The duration estimate is the median of recent per-attempt median key gaps multiplied by the number of character transitions. The gap calculation excludes gaps over two seconds and breaks the sequence at recording boundaries and controls such as Backspace. The selector returns the next prompt, a short reason, and estimated seconds when timing is available. Timing models remain offline.

**Assisted attempts.** Final text supplies the score. The trainer aligns pre-assistance text over the portion it can associate with attempted input, and counts editing and word-correction actions separately. Held-repeat evidence comes from browser key events even when filtering blocks the characters. The signal records that a key repeated during a hold. It cannot distinguish deliberate holds from accidental ones. Paste and composition are excluded from the practice estimates.

**Evaluation.** The Week 6 runner uses the same selector as the live app. It fits pooled aggregates on the 700 training profiles. Each policy starts from the same first three trials for each validation or test profile and makes eight selections from that profile's remaining prompts. Only the chosen outcomes enter its history. The frozen simulator provides one observation per prompt so replay uses each prompt at most once per profile. Scores summarize immediate selection and effort in a stationary simulator. The simulator's reach-limited scenarios lack a persistent personal reach map, and the capitalization mechanism has few opportunities in the frozen prompt bank.

### Held-out selection results

Each strategy made 1,200 selections from 150 synthetic profiles. The averages weight profiles equally. Duration is from first physical press to last release and includes simulated repairs. The pace estimate excludes idle gaps and does not explicitly model repair time.

| Strategy | Characters per prompt | Duration | Over 10 s | Initial CER | Backspaces per trial | Letters with a calibration miss |
|---|---:|---:|---:|---:|---:|---:|
| Fixed | 33.23 | 10.55 s | 48.5% | 2.51% | 0.60 | 5.35% |
| Weak-key | 34.79 | 11.18 s | 55.1% | 2.44% | 0.66 | 5.99% |
| Adaptive | 29.26 | 9.23 s | 32.2% | 2.54% | 0.54 | 5.51% |

- For **slow** and **inconsistent** profiles, adaptive selected shorter exercises and reduced mean duration from 11.02 to 9.10 seconds and from 11.67 to 9.94 seconds, respectively, compared with fixed. Adaptive duration estimates averaged 1.59 seconds of absolute error overall.
- For **repeat-prone** profiles, exercise duration fell from 10.98 to 9.84 seconds versus fixed, while initial CER rose from 5.90% to 6.31%. Across the test split, held-repeat evidence survived filtering in all 106 affected trials without scripted repairs. In 90, the filtered text left no letter error for alignment to show.
- For **reach-limited** and **mixed** profiles, weak-key selection concentrated more on letters with calibration errors than adaptive. For reach-limited profiles, the corresponding shares were 12.73% for weak-key, 11.75% for adaptive, and 11.45% for fixed. These shares measure revisiting observed errors and do not establish a stable personal reach pattern.
- Only **three** test profiles had a capitalization miss in calibration. A controlled equal-length test verifies that the policy can target a capital after repeated observed misses. Prompt length and capitalization vary together in the frozen bank, which limits what aggregate capitalization counts show.

The supported result is improved pacing in replay, with a trade-off against concentrating on weak letters. Selected-prompt accuracy was similar overall. A stationary simulator cannot measure learning, retention, or transfer to unassisted typing. [Independent reproduction commands](../README.md#week-6-adaptive-practice)

## Week 6 follow-up

**Design.** The live policy, original test results, simulator, and learned artifacts were frozen before comparison. A research-only length baseline shares adaptive's pace estimate, burden-adjusted cap, and prompt availability. It then picks the shortest estimated duration and breaks ties by prompt order. It ignores weak-feature scores. The follow-up uses one new synthetic profile per Mendeley validation or test donor, separate prompt banks and seeds for development and evaluation, and the unchanged motor-first generator. These donors did not supply timing blocks to the frozen synthetic profiles. The new evaluation is a separate simulation using an existing archive.

All four policies saw the same three calibration trials, then each made 13 selections from a 24-prompt menu. Each profile had one independently seeded outcome per prompt shared across policy arms. The report uses equal profile weighting and 95% paired bootstrap intervals from 5,000 resamples of whole synthetic profiles. Time and manual actions are normalized by **intended** characters, including spaces. A manual action here is a scripted Backspace or retyping press. Weak-feature coverage is the share of letter, transition, capital and intended repeat-key opportunities that match a feature with at least four exposures, two observed errors and a 3% error rate on that profile's held-out probes. These finite panels provide a reference for observed recurring errors. They cannot establish stable personal weaknesses.

For practical interpretation, differences of 25 ms per intended character, 0.5 manual actions per 100 characters, and two points of weak-feature coverage are provisional review scales. At 30 characters, 25 ms per character is about three quarters of a second. These are engineering comparison scales and have no established clinical meaning. An interval excluding zero addresses statistical evidence under this simulation. It says nothing on its own about whether the difference matters to users.

**Matched checkpoint probes.** At 0, 3, 8 and 16 accumulated adaptive-history attempts, score the same eight disjoint probes for each profile. All probe outcomes are held fixed for exact matching and never enter the policy or correction history. The zero-history duration uses pooled pace for research. The app normally omits this estimate when there is no personal timing. The two duration targets are the common 10-second budget and the selector's burden-adjusted budget. For unconditional overruns the denominator is every probe. A missed-fit rate uses only probes predicted to fit. Signed error is predicted minus observed. Duration is first non-repair physical press through last release and includes repairs.

The correction comparison applies legacy automatic correction only to eligible words followed by a space, with repeat filtering off. It uses the same original preceding word and scripted repairs across arms. The pooled arm has no personal edits. The personal arm uses only previous submitted unassisted practice, with no feedback or probe updates. Precision and recall use word changes, false changes exclude wrong-to-wrong replacements, and both pre- and post-repair CER and normalized manual actions are retained. Difficulty prediction is assessed with per-opportunity Brier loss on the probe's pre-repair letter, transition and modifier errors and observed held-repeat episodes. Lower is better. For each feature, the report scores the shrunk probability against the observed number of events and opportunities.

**Controlled capitalization benchmark.** The paired choices have identical spelling and length and differ only in case. Each historical trial offers six capitals. We compare zero errors, one isolated missed Shift, and recurring errors generated at a 25% stress rate. The choices are evaluated in both menu orders. A capital preference counts only if the capitalized option wins in both orders, which excludes tie-breaking. The benchmark also checks whether the selector explicitly explains the choice as capital practice.

### Evaluation results

**Does full adaptive beat length alone?** The 70 held-out scenarios produced 910 selections per policy after calibration. Thirty-four profiles had at least one probe-defined weak feature.

| Policy | Mean seconds | Over 10 s | Milliseconds per character | Manual actions per 100 characters | Weak-feature coverage |
|---|---:|---:|---:|---:|---:|
| Fixed | 11.69 | 55.82% | 315.32 | 6.03 | 8.66% |
| Weak-key | 11.51 | 54.73% | 314.07 | 5.77 | 8.67% |
| Length-only | 10.16 | 44.95% | 314.51 | 6.25 | 8.58% |
| Full adaptive | 10.38 | 47.47% | 314.08 | 6.29 | 8.59% |

| Full adaptive minus comparator | Milliseconds per character, 95% CI | Manual actions per 100 characters, 95% CI | Weak-feature coverage, percentage points, 95% CI |
|---|---:|---:|---:|
| Fixed | −1.24 [−3.94, 1.41] | +0.26 [−0.22, 0.79] | −0.07 [−0.21, 0.07] |
| Weak-key | +0.02 [−2.58, 2.74] | +0.52 [0.01, 1.06] | −0.08 [−0.24, 0.08] |
| Length-only | −0.42 [−1.64, 0.71] | +0.04 [−0.17, 0.28] | +0.012 [−0.066, 0.093] |

Full adaptive saved 1.31 seconds versus fixed [95% CI 1.09 to 1.53 seconds] by selecting shorter prompts. Length-only was another 0.22 seconds faster than full adaptive [0.13 to 0.32 seconds], with 2.53 percentage points fewer overruns [1.21 to 3.96 points]. All three normalized intervals against length-only fall inside the provisional practical review scales. The manual-action comparison with weak-key narrowly excludes zero and spans from negligible to meaningful on the review scale. These are descriptive intervals for several outcomes, with no multiple-comparison adjustment. The comparison gives little evidence that the full feature ranking adds value beyond length on these scenarios.

**Duration at matched checkpoints.** Exactly 321 of the same 560 probes took longer than 10 seconds at every checkpoint (57.3%). As the app's predicted fit set changes, the conditional miss rate can move independently of MAE.

| Prior attempts | Duration MAE | Mean signed error | Over 10 s when predicted to fit | Over burden-adjusted budget, all probes | Over burden-adjusted budget when predicted to fit |
|---|---:|---:|---:|---:|---:|
| 0 | 3.16 s | −0.36 s | 31/140 (22.1%) | 58.9% | 32/140 (22.9%) |
| 3 | 2.23 s | −1.55 s | 100/327 (30.6%) | 64.8% | 87/273 (31.9%) |
| 8 | 2.16 s | −1.70 s | 101/333 (30.3%) | 65.4% | 79/265 (29.8%) |
| 16 | 2.12 s | −1.73 s | 102/332 (30.7%) | 65.2% | 83/268 (31.0%) |

At 16 attempts, paired MAE improved by 1.03 seconds [95% CI 0.52 to 1.56], while typical predictions became more optimistic and classified more probes as fits. Of 102 nominal-budget misses at that checkpoint, 28 came under 10 seconds after subtracting scripted repair time and 74 still exceeded it. Thirty-seven included held repeats, which can overlap the repair category. In all 46 misses with neither repair nor held repeats, the within-probe mean physical gap exceeded the estimated pace. These observations identify accumulated timing tails and repair time as key blind spots of the median-gap estimate. They do not isolate causal effects of individual held repeats.

**Correction and system knowledge.** The probe panel had 343 eligible wrong words. Correction off had 4.261% pre-repair CER, 2.079% final CER, and 6.473 manual actions per 100 characters at every checkpoint. Pooled legacy achieved 69.1% precision, 11.1% recall, 4.031% pre-repair CER, 1.981% final CER, and 6.179 manual actions per 100 characters. Its results were identical across checkpoints. No arm changed an initially correct eligible word. Incorrect replacements still count against precision.

| Prior attempts | Personal precision | Personal recall | Personal pre-repair CER | Personal final CER | Personal actions per 100 characters | Letter Brier loss |
|---|---:|---:|---:|---:|---:|---:|
| 0 | 69.1% | 11.1% | 4.031% | 1.981% | 6.179 | 0.03106 |
| 3 | 67.3% | 10.8% | 4.031% | 1.981% | 6.179 | 0.03021 |
| 8 | 68.4% | 11.4% | 4.022% | 1.972% | 6.179 | 0.03004 |
| 16 | 66.1% | 12.0% | 3.987% | 1.957% | 6.159 | 0.03000 |

At 16 attempts, letter Brier loss was down 0.00106 [95% CI 0.00044 to 0.00181]. Transition loss moved from 0.02313 to 0.02235, capital loss from 0.00801 to 0.00757, and repeat loss from 0.01335 to 0.01253. This shows a small gain in estimating the simulated user's behavior. Personal correction gained recall at a cost in precision. Its final CER reduction versus zero history was 0.024 percentage points [0.000 to 0.054], with little change in repair burden. The stationary probes directly distinguish system knowledge from typing improvement because the unassisted observations are identical throughout.

**Capitalization finding.** At 16 attempts, the recurring condition had 1,703 missed capitals in 6,720 opportunities. All 70 profiles preferred the capitalized prompt in both orders and received an explicit capital-practice explanation. Clean histories had no order-independent preference. A single isolated miss still produced an order-independent capital preference in all 70 profiles, even after 16 attempts, and never produced an explicit capital-practice reason. The current score lacks a minimum evidence requirement for targeting, although its explanation has a threshold. The controlled result verifies response to recurring difficulty and exposes unnecessary targeting after isolated errors. A future change could require recurrence across attempts and use the same evidence for score and explanation. It would need a new evaluation split.

**Proposed duration policy.** Keep the recent-history estimate and add a one-sided prediction bound based on held-out duration residuals, including manual repair time and the mismatch between median gaps and mean elapsed time. Use pooled residual quantiles until an individual's residual history is large enough to support a stable personal estimate. Validate probability of fit by history size, duration, and burden on independent matched probes. Compare overrun, best-fit and abstention rates at equal coverage so that indiscriminately recommending the shortest prompt cannot win. Let users choose a budget, such as 5, 10 or 20 seconds, and allow them to choose a longer prompt if desired. If no option plausibly fits, explain the mismatch and offer the shortest available choice. The budget would guide selection while users retain control over completion. This proposal awaits review.

The proposed experimental learning simulator remains separate from this stationary replay. It includes negative controls and alternative learning, fatigue and forgetting mechanisms to expose circular comparisons. [Simulator assumptions and learning proposal](SIMULATOR_ASSUMPTIONS.md) · [Reproduction commands](../README.md#week-6-follow-up)

## Week 7 experimental evaluation and Week 8 ablation

The frozen motor-first policies and priors were carried into a new evaluation. Development and evaluation used separate scenario seeds, donor partitions and vocabulary. The held-out run used 70 Mendeley donors, 560 fixed probes and 700 post-calibration selections per practice policy. The eight probes for each donor never entered history. The offline correction timeline used a predetermined sequence independent of the adaptive selector. The stationary simulator models task behavior while keeping user ability fixed.

### Correction baselines and calibration efficiency

All arms processed the same eligible nonfinal words. The dictionary baseline used ordinary one-edit candidates ranked by frequency. The geometry-only arm used the live scoring rule with pooled edit counts removed. Pooled and personalized arms shared the live geometry, frequency, language context and confidence rules. CER and WER measure post-repair character and word edit distance. Precision and recall refer to automatic changes. False changes are per 100 eligible correct words. Manual burden includes simulated Backspace and retyping actions.

| Repeat filtering off | Final CER | Final WER | Precision | Recall | False changes / 100 | Manual actions / 100 chars | Physical keystrokes / produced char |
|---|---:|---:|---:|---:|---:|---:|---:|
| Correction off | 1.958% | 5.783% | — | 0.00% | 0.000 | 8.09 | 1.129 |
| Dictionary | 2.244% | 7.304% | 40.28% | 18.83% | 3.288 | 7.17 | 1.116 |
| Geometry only | 1.735% | 4.631% | 87.39% | 21.00% | 0.000 | 7.16 | 1.122 |
| Pooled legacy | 1.693% | 4.424% | 88.10% | 24.03% | 0.000 | 7.01 | 1.121 |
| Personalized, 16 attempts | 1.689% | 4.401% | 88.98% | 24.46% | 0.000 | 6.98 | 1.120 |

| Prior attempts | Median intended words | Profiles with observed edits, filtering off | Profiles with observed edits, filtering on | Personalized CER, filtering off | Personalized CER, filtering on |
|---|---:|---:|---:|---:|---:|
| 0 | 0 | 0/70 | 0/70 | 1.693% | 0.500% |
| 3 | 19 | 26/70 | 18/70 | 1.693% | 0.500% |
| 8 | 53 | 34/70 | 25/70 | 1.689% | 0.500% |
| 16 | 116 | 37/70 | 29/70 | 1.689% | 0.496% |

At 16 attempts, personal minus pooled final CER was −0.004 percentage points (paired 95% bootstrap interval −0.017 to +0.008) in both filtering conditions. The intervals resample donors, with all eight probes kept together. The data provide no meaningful personalization gain at these exposure levels. The dictionary arm illustrates why increased intervention coverage can coexist with worse accuracy. Its replacement coverage was 5.72%, compared with 3.34% for pooled legacy. No-correction CER was 0.664% with repeat filtering on. The repeat effect reflects explicitly injected held repeats and cannot establish the benefit or cost of filtering in everyday typing.

### What drives the exercise ranking

All policies start from three common calibration prompts. Removing pace disables the cap and over-budget penalty. Removing transitions suppresses their error and gap terms. Removing the repeat signal suppresses its key and burden terms. The full ranker and all historical artifacts stay frozen.

| Practice policy | Seconds / prompt | Prompts over 10 s | ms / intended char | Manual actions / 100 intended chars | Weak-feature coverage |
|---|---:|---:|---:|---:|---:|
| Fixed | 12.82 | 60.57% | 320.36 | 6.65 | 7.93% |
| Weak-key | 13.23 | 67.43% | 317.93 | 5.94 | 7.24% |
| Length-only | 9.57 | 40.57% | 319.37 | 6.21 | 8.09% |
| Full adaptive | 10.29 | 49.57% | 306.24 | 5.50 | 7.50% |
| Without pace | 13.53 | 69.43% | 319.87 | 6.00 | 7.39% |
| Without transitions | 10.33 | 49.71% | 305.88 | 5.55 | 7.35% |
| Without repeat signal | 10.29 | 49.29% | 306.24 | 5.51 | 7.51% |

Full adaptive was 3.24 seconds faster than without pace (95% interval 2.57 to 3.94 seconds). Against length-only, it added 0.72 seconds per prompt (0.48 to 0.97) and nine percentage points of overruns. It also used 13.13 ms less per character (8.16 to 18.34 less) and 0.71 fewer manual actions per 100 characters (0.18 to 1.30 fewer). It exposed fewer probe-defined weak features by 0.59 percentage points. These immediate trade-offs differ from the earlier follow-up, which detected no clear normalized advantage. In this run, pace had the clearest effect. Transition and repeat-signal ablations changed little in aggregate. This evidence concerns selection and immediate effort. It cannot answer whether people acquire or retain typing skill.

### Application and pilot status

The demo shows ordinary guest practice, optional word suggestions and held-key filtering, and adaptive recommendations from an explicitly simulated sample profile. The supervised pilot adds counterbalanced off and suggestion blocks, fresh unassisted probes, pause and skip controls, and an on-demand scores-only export. Pilot sessions stay out of practice history. Operator dry runs completed both orders in Chromium, exercised suggestion acceptance and undo, checked a skipped prompt, and passed both exports through the paired analyzer. Actual volunteer sessions remain pending approval, enrollment and consent. Synthetic replay and operator dry runs supply no human usability evidence. [Pilot protocol](PILOT.md) · [Presentation](presentation.html)
