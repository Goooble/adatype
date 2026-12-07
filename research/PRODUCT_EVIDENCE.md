# Product evidence audit

## Scope and confidence

AdaType is an accessibility-oriented typing practice prototype for people with motor impairments. Its strongest current evidence concerns the mechanics of the interface, next-exercise selection and immediate editing burden in controlled simulation. Human usability, sustained learning, and transfer to ordinary typing still require data from consented participants. The supervised pilot is runnable and underwent operator dry runs. The branch contains no human study results. [Pilot protocol](PILOT.md)

| Capability | What actually powers it | What the evidence supports |
|---|---|---|
| Exercise selection | The live API calls a statistical scoring rule using current practice summaries and checked-in pooled simulator priors. It re-estimates key, transition, repeat and capitalization signals as eligible summaries accumulate. Fixed and weak-key selection remain available. | The Week 7–8 simulation attributed the largest duration difference to pace control. On 70 synthetic profiles, observed mean duration was 10.29 seconds with full selection and 13.53 seconds when pace control was removed. Length-only selected still shorter prompts at 9.57 seconds. Those results concern immediate exercise fit. |
| Time estimates | The live app multiplies the median of recent qualifying inter-key gaps by the number of character transitions. The offline Ridge and boosted models are research artifacts. | In the prior matched-probe study, 102 of 332 predictions at or under 10 seconds still exceeded the budget after 16 attempts. Timing tails, repairs, and some held repeats contribute. Treat the value as a rough estimate. |
| Word suggestions | An English word-frequency and keyboard-aware edit-cost ranker scores a word and its left context. Optional local priors and saved personal edit evidence can adjust ranking. The returned margin is a score gap. | On 560 fixed Week 7–8 probes, the 16-attempt personal-minus-pooled CER difference was −0.004 percentage points, with a 95% paired interval of −0.017 to +0.008. Median personal exposure was 116 intended words, with any recorded alignment edit in 37 of 70 profiles. The result provides little evidence for a practical correction gain at that dose. |
| Held-repeat control | The browser can ignore repeat events on ASCII letters when the user enables the option. Separate key presses still go through. | Controlled keyboard events establish that the setting blocks repeat events. A deliberate hold and an accidental hold produce the same flag, and contact bounce that arrives as two fresh presses remains possible. Stress-scenario repeat gains do not estimate everyday benefit. |
| Motor-related error handling | Candidate ranking models some adjacent-key substitutions, omissions, repeats and transpositions. Capitalization is preserved by case heuristics, while practice can derive a separate capital-letter signal from intended text. | Error eligibility depends on the candidate set and observed context. Outcome data do not establish detection of user intent, names, deliberate repeats, or a profile’s physical condition. |

[Week 6 matched probes and limitations](REPORT.md#week-6-follow-up) · [Week 7–8 results and ablation](REPORT.md#week-7-experimental-evaluation-and-week-8-ablation)

## Verified partitions and coverage

The frozen files were checked against the checksum manifests. The row-level audit checks profile IDs, donor assignments, prompt disjointness and chronological calibration indices in each synthetic split. Calculations below use wrong initial words after excluding that profile's first four calibration trials. These counts describe selected simulator settings and are not estimated error prevalences.

| Frozen synthetic split | Profiles | Timing donors | Prompts | Wrong analysis words / words | Profiles with any wrong calibration word |
|---|---:|---:|---:|---:|---:|
| Training | 700 | 175 | 16 | 1,922 / 54,594 (3.52%) | 201 |
| Validation | 150 | 52 | 16 | 404 / 11,808 (3.42%) | 40 |
| Test | 150 | 38 | 16 | 798 / 11,680 (6.83%) | 57 |

Every frozen synthetic donor belongs to the Mendeley timing-training partition. Development and evaluation Week 7–8 scenarios use the separate Mendeley validation and test partitions of 62 and 70 people respectively, with disjoint prompt vocabularies and seeds. Those same timing donor partitions also supported the Week 6 follow-up. Different prompts and seeds provide a scenario sensitivity check, while the underlying people remain the same. Comparisons within each evaluation can resample the donor clusters. Across evaluations, treat the results as correlated. Frozen test prevalence is higher because the synthetic split deliberately includes a stress setting absent in the frozen training split.

The Mendeley data support key-held and inter-key timing. They do not pair intended and typed text, so simulator error labels, rates, repair behavior and repeat conditions come from defined assumptions. Tappy overlaps Mendeley. NeuroQWERTY provides an external laboratory timing check with its own task and protocol. Aalto gives a general-population comparison with replay and selection filters. Its keyboard-population results cannot be carried over to people with motor impairments. [Dataset definitions and limitations](STUDY_DESIGN.md#contributions-and-coverage-of-the-four-datasets) · [Simulator assumptions](SIMULATOR_ASSUMPTIONS.md)

## Methodological gaps that affect product decisions

- **Live environment and evaluation must match.** A clean checkout uses bundled language counts and keyboard costs for correction. The richer historical edit and language prior is an optional ignored file. A prior-assisted offline result cannot stand in for the clean install. A matched check on 560 frozen probes compared the two paths without threshold changes. Both still omit the asynchronous suggestion-and-edit interaction.
- **Timing must use information available at prediction time.** The archived Ridge benchmark uses a completed hold that can extend into or beyond the next press, so its displayed retrospective advantage does not support online prediction. Active-time filtering also excludes long gaps by design. A person taking a break can exceed the time estimate without a change in typing ability. [Independent timing audit](REPORT.md#timing-model-and-an-exercise-duration-feature)
- **A score and a learnable observation have different meanings.** Full-prompt edit scoring treats untyped terminal characters as omissions and can exceed 100% when inserted characters outnumber the target length. Effective WPM credits at most the intended character count minus edits, floored at zero, with five characters defined as one word. An early end can reflect a user's choice rather than difficulty on each untyped key. The attempt path must avoid teaching unseen suffixes as personal errors, while explanations should disclose the target denominator and early-finish behavior.
- **Pacing and learning are different questions.** An app can select easier or shorter prompts and better estimate stationary behavior. Those effects do not demonstrate that a user types better later. Compare retained unassisted typing on comparable, fresh prompts in a real study. Match exposure time, counterbalance assistance, and report mixed results for speed, mistakes and burden.
- **Assistance labels require context.** Offline corrections act on eligible completed words and simulate planned repairs without UI reaction time. The browser can accept or undo only suggestions that arrive in context. Final CER can drop while precision, interruptions or perceived effort worsen. Show separate assisted and unassisted observations rather than use a blended skill score.
- **The intervention target is access and transfer.** Keep adjustable aids and clear explanations. Use representative tasks and the user's usual hardware and settings in the pilot. Collect opt-in usability feedback on skipped phrases, unwanted edits, sensitivity to held keys, and the value of pacing. Define retention and transfer outcomes separately.

## Clean-install sensitivity

The repeat-off installation comparison reproduced the frozen pooled and correction-off values. Bundled defaults had 1.739% final CER compared with 1.693% using optional priors. The paired difference was +0.046 percentage points (95% donor bootstrap interval +0.017 to +0.084). Recall was 21.00% with bundled defaults and 24.03% with optional priors. Correction off had 1.958% CER. This is a measurable environment difference under the synthetic probe protocol. Its practical size is small, and it does not establish that installing optional priors improves the human typing experience.

## Reproduction

From this checkout, use a Python environment with the repository's research dependencies and point to frozen local inputs. The audit reads the data and prints aggregate JSON to standard output.

```sh
PYTHONPATH=backend:research OPENBLAS_NUM_THREADS=2 python research/audit_product_evidence.py \
  --processed-dir /absolute/path/to/data/processed
```

The split audit independently reads each frozen JSONL file and checks its hash from the manifest. The installation comparison reuses the frozen Week 7–8 generator, score and correction functions to isolate the bundled versus optional runtime-prior setting. It makes no adjustment to the model, thresholds, or held-out outcomes.
