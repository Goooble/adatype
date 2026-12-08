# AdaType motor-first v2

## Audit of the original simulator

| Component | Existing behavior | Provenance and limitation |
|---|---|---|
| Donor and profiles | One Mendeley donor per profile, with 8–32 consecutive rows per block and a maximum of 32 sampled blocks per donor. Slow and variable profiles use the upper half of donor medians or gap spreads. | Hold and down-to-down pairs come from Parkinson-flagged archive participants. Donor sampling, profile categories, and percentile cutoffs are modeling choices. Speed emerges from the intervals. |
| Clock and layout | Donated hold and down-to-down gap; different keys may overlap. Same-key down is deferred to prior release plus 1 ms. Shift is pressed 1 ms before its letter and released 0.05 ms after down. Whitespace is split into words and reconstructed as single spaces. | Paired timing is measured. Minimum same-key gap, Shift chords, whitespace handling and 0.01 ms rounding are implementation choices. |
| Errors | Independent per eligible opportunity. The 0%, 0.5%, 2%, 5% grid, plus 10% test stress, drives uniform eligible mechanism selection. Neighbor replacements and extra insertions use QWERTY geometry. Omissions advance the clock, swaps reverse a pair, and modifier errors emit lowercase. | Motor families, rates, distances, and conditional rules are assumptions. No empirical burst process in motor-first v1. The separate legacy backend simulator uses an assumed consecutive-error multiplier in its alternate mode. |
| Held repeat and extra strike | Held repeat forces a longer hold using a 350 ms delay and 65 ms period. Bounce caps the original hold at 45 ms and fixes the second down-to-down gap and hold to 50 ms. | Device timings are scenario constants. The 1 ms intentional and 5 ms bounce spikes are consequences of scheduling. The 33 ms production cutoff is a policy setting. |
| Repairs and learning | At word end, repair probability is 0%, 50%, or 90% depending on profile. Repair deletes and perfectly retypes a suffix. Profiles stay stationary. The live demo constructs staged Bounce Keys examples. | Repair timing and intent are assigned by the generator. Neither the demo nor the synthetic arms measure human behavior or learning. |

The frozen test replay contains 37 intentional gaps at exactly 1 ms, 27 of 28 accidental gaps at 5 ms, and 85 intentional suppressions below 33 ms. Validation contains 40, 31 of 32, and 88 respectively. The first 12 test attempts per profile offer 95 injected accidental opportunities across all 150 profiles. A combination of sparse opportunities and heuristic abstention prevents standard calibration. See [v1 assumptions](../research/SIMULATOR_ASSUMPTIONS.md), [v1 generator](../research/motor_simulator.py), and [legacy demo](../backend/simulator.py).

## Dataset capability matrix

| Local source | Participants and fields | Supported use |
|---|---|---|
| `data/raw/CoNLL_2020_Online_English.csv` | 101 Parkinson’s and 131 controls. Displayed prompt, submitted text, logical key, paired press/release ms, backspaces, diagnosis, and published medication sidecar. | Primary copy-typing replay, errors, repairs, and timing. Missing timestamps were interpolated without per-event flags. Physical code, OS repeat and hardware bounce intent are unavailable. |
| `data/raw/mendeley/timing.zip` | Timing logs join to 438 Parkinson flags and 168 controls. Date/clock, L/R/S, side transitions, hold, latency and flight in ms. | Supplementary personal/naturalistic timing only. Individual keys, target, entered text and edits are unavailable. |
| `data/raw/tappy/Archived-Data.zip` | Timing joins to 162 Parkinson flags and 55 controls. The 266 timing IDs and 622 user-month files also occur in Mendeley; 539 files are identical. | Historical overlap comparison. Same identity and intent limitations as Mendeley. |
| `data/raw/nqmitcsxpd/neuroQWERTY.zip` | 42 Parkinson’s and 43 controls across 116 visits. Key tokens and hold/release/press in seconds. Backspace tokens exist; some timestamps are invalid. | External keyboard timing check. No released visit-to-prompt mapping or verified target-aligned mistakes. |
| `data/raw/aalto.zip` | 168,593 keystroke files. Prompt, submitted text, logical key, legacy JS keycode, paired ms timestamps, Backspace; metadata includes layout and device. | General typing, with a verified replay and QWERTY desktop/laptop subset. No motor cohort designation. |

Sources: [Online English](https://osf.io/ean63/), [Mendeley](https://data.mendeley.com/datasets/z39mhdsynx/3), [neuroQWERTY](https://physionet.org/content/nqmitcsxpd/1.0.0/), [Tappy](https://physionet.org/content/tappy/1.0.0/), and [Aalto](https://cbl.aalto.fi/data/).

## Run and inspect v2

Work from the repository root with Python 3.11+, the research requirements installed, and Node 24+ for the TypeScript filter replay.

```bash
export PYTHONPATH=backend:research
backend/.venv/bin/python research/motor_v2.py audit
backend/.venv/bin/python research/motor_v2.py fit
backend/.venv/bin/python research/motor_v2.py generate
backend/.venv/bin/python research/motor_v2.py validate
backend/.venv/bin/python research/motor_v2.py evaluate
backend/.venv/bin/python research/motor_v2.py inspect --scenario bounce_overlap
backend/.venv/bin/python -m unittest discover -s research -p 'test_motor_v2*.py'
sha256sum -c research/motor-first-frozen.sha256
```

The first command verifies the official Online English CSV and retrieves the small OSF fold and medication sidecars if needed. To work offline, pass `audit --folds PATH --medication PATH`. Global options such as `--out PATH` and `--seed 702` precede the subcommand. Device and stress settings can be overridden with `generate --config FILE.json`. Keep a separate output directory for a different configuration. A changed input, generator, evaluator, or live policy invalidates existing validation for that run.

The generator follows one fitted donor per person, draws paired timing blocks, applies a separately learned error process, schedules key transitions, and replays the resulting physical sequence to produce the final text. Ground truth is stored alongside events for inspection and scoring. The browser harness and word ranker receive only the input visible at the decision. Real replay is restricted to append and trailing delete. The computed first pass is available only when all recorded repairs can be accounted for by unambiguous anchors. For the lexical counterfactual, a proposed correction affects the submitted buffer only if its original glyphs survive subsequent recorded edits.

`data/processed/motor_v2/` holds the local attempt records, model, evidence register, freeze manifest, validation plots, and feature reports. Keep participant-level records and donor banks local. The validation JSON gives per-metric support, counts and bootstrap results. The evaluation JSON gives policy and cohort denominators. Real repeated-key labels remain proxies, and synthetic stress labels identify the code path the generator injected. Differences in simulated exercise selection do not establish learning. Prediction savings are theoretical and include one acceptance key.

Collect physical key codes and browser repeat flags with unmodified paired events and user-confirmed intent to validate bounce and held repeats. Measure actual correction, prediction acceptance, and recovery in consented sessions before estimating the human effect of assistance.

## Reference run

Seed 702 generated 2,934 attempts. The primary Parkinson’s evaluation covers 168 replay-verified familiar-prompt attempts from 17 people and 31 unseen-prompt attempts from 14 people. First-pass text was reconstructable for 94 and 17 of those attempts, respectively. Report first-pass results with those coverage limits. The development comparisons select the empirical model. The final comparisons are reported with unchanged parameters, including mismatches.

| Held-out Parkinson’s, familiar prompts | Recorded median | Matched v1 | Matched v2 |
|---|---:|---:|---:|
| Hold, ms | 136.0 | 109.4 | 125.5 |
| Down-to-down, ms | 240.0 | 320.3 | 248.0 |
| Same-key release-to-press, ms | 94.4 | 191.4 | 95.0 |
| Active WPM | 39.1 | 36.1 | 40.9 |
| First-pass character error rate | 1.10% | 0% | 0.78% |
| Backspaces per 100 reference characters | 1.75 | 0 | 0 |

Backspaces and repair episode rates remain below the development comparison envelope on familiar Parkinson’s prompts. Median final character error rate is also lower in generated attempts, at 0% versus 0.78% in both Parkinson’s test slices. Broad envelopes can accommodate practical differences. The control panels show additional speed, error-mix, and repair mismatches. The simulation uses an immediate local repair with a measured wait and eligible repair exemplars. Longer or ambiguous repairs and damage to correct text are underrepresented. Sparse adjacent error pairs did not justify switching from independent error draws to a clustered process.

In the Bounce Keys replay, the 33 ms default blocked one of three labelled erased-repeat proxies in the chronological Parkinson’s scoring panel and zero of 81 deliberate-double proxies. No real profile entered validation under the current calibration gates. In equally seeded fast and overlapping stress panels, the default blocked 155 of 180 and zero of 180 injected extras, respectively. The overlap and key-invariant panels gave identical outcomes under personal global and per-key policies. Those stress panels share the same per-person gap law across keys, and no run selected a per-key threshold.

On Parkinson’s word decisions, the live ranker recovered 58 of 148 wrong words on familiar prompts and 9 of 20 on unseen prompts. The dictionary recovered 55 and 10, respectively. Neither changed a correctly typed word in those two slices. The prediction unigram’s top-five accuracy was 95.6% on familiar and 18.5% on unseen prompts. Treat reuse of familiar vocabulary as part of that benchmark. The fixed and adaptive practice arms each scored 70 simulated selections. Their mean realized durations were 37.6 and 35.9 seconds and their mean difficulty Brier scores were 0.01317 and 0.01354. These results assess selection policies on stationary copy-typing simulations.
