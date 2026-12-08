# AdaType

AdaType is a local research prototype for physical-keyboard users with limited hand or finger motor control. It offers untimed calibration, adaptive practice, optional word correction, separate filtering for Bounce Keys and held-key repeats, and progress against your own baseline. The browser also includes a free-typing workspace.

## Run locally

Start the API with Python 3.11 or later.

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8000
```

Start the frontend in a second terminal with Node.js 22.12 or later.

```sh
cd frontend
npm ci
npm run dev
```

Open the app or the API docs. Set `ADATYPE_API_URL` when starting Vite if the API uses a different port. A fresh checkout uses the bundled corpus-derived starter prompts and built-in defaults. The API reads the legacy `data/processed/runtime-priors.json` when available. Restart the API after regenerating that file. The motor-first artifacts are for offline research. [App](http://localhost:5173) · [API docs](http://localhost:8000/docs)

Practice timing starts on your first text entry. Press **Enter** in the practice field to finish whenever you are ready. AdaType scores the submitted text. Word correction checks completed words after a space. Paused time is excluded from WPM. Pasted attempts show accuracy only and are excluded from practice history.

Guest practice saves scores in this browser unless you turn off **Save guest scores in this browser**. With profile recording enabled, AdaType sends the practice attempt to the local API and saves a browser copy of the score. The local profile stores scores, derived statistics, and the prompt, key events, and text edits used for Bounce Keys calibration. The browser copy contains metrics only and remains available if profile saving fails. **Progress** shows the latest and recent results for assisted and unassisted practice, marks where each score was saved, and exports a scores-only CSV. Use **Clear guest scores** in Progress to remove the browser’s guest history.

In **Free typing**, Bounce Keys runs in the browser and the local API receives the current and preceding words when correction is enabled. Deleting a profile removes its attempts, feedback, Bounce Keys data, and cached scores.

See [Bounce Keys](debounce.md) for the keyboard map, threshold policy, published evidence, and replay results.

## Research workflow

Run these commands from the repository root. Acquisition uses `curl` and Info-ZIP `unzip`. Datasets and generated artifacts are ignored by Git and remain on the machine.

```sh
backend/.venv/bin/python -m pip install -r research/requirements.txt
python3 research/acquire.py
python3 research/acquire.py --verify-only
python3 research/import_data.py --timing-only
python3 research/import_data.py --aalto-only
PYTHONPATH=backend OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 backend/.venv/bin/python research/benchmark.py
```

To verify or fetch one source, pass its name to the acquisition command. It accepts `aalto`, `tappy`, `neuroqwerty`, `york`, and `mendeley`. The source manifest records the verified SHA-256 hashes. The data audits report the observed schemas, counts, timing distributions, and exclusions. The benchmark writes JSON results, a correction chart, and local runtime priors under `data/processed/`. Add `--quick` for a smaller run that writes separate preview results. A full run updates the runtime priors.

### Week 3 and Week 4

Generate the seeded simulator splits, then train with a two-trial calibration prefix on held-out users.

```sh
PYTHONPATH=backend backend/.venv/bin/python research/simulation_dataset.py
PYTHONPATH=backend OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 backend/.venv/bin/python research/train_difficulty.py
```

The simulator writes JSONL and a profile, prompt, and checksum manifest under `data/processed/synthetic/`. Use `--profiles 140 30 30 --trials-per-profile 100` to generate 20,000 trials. The trainer writes model artifacts and held-out results under `data/processed/difficulty/`. Use `--synthetic-only` to train without a local Aalto import.

See the [study design and data contract](research/STUDY_DESIGN.md) for hypotheses, error definitions, data splits, and the logging rules. See the [evaluation report](research/REPORT.md) and [demo presentation](research/presentation.html) for results and limitations. The [pilot protocol](research/PILOT.md) defines the future volunteer evaluation.

## Weeks 3–4 diagnostic audit

Run the acquisition, import, and simulation commands above. Then run these commands from the repository root. The baseline comparison uses scikit-learn 1.9.1 and checks against the original difficulty evaluation. Keep the original evaluation and model bundle for comparison.

```sh
backend/.venv/bin/python -m pip install 'nbclient>=0.10,<1' 'ipykernel>=6,<8' 'scikit-learn==1.9.1'
export PYTHONPATH="$PWD/backend"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
test -f data/processed/difficulty/evaluation.json || backend/.venv/bin/python research/train_difficulty.py
backend/.venv/bin/python research/audit_baseline.py
backend/.venv/bin/python research/audit_aalto.py
backend/.venv/bin/python research/evaluate_improvements.py
PATH="$PWD/backend/.venv/bin:$PATH" MPLBACKEND=module://matplotlib_inline.backend_inline \
  backend/.venv/bin/jupyter execute --timeout=180 \
  --output=../data/processed/verification/WEEKS_3_4_AUDIT_executed \
  research/WEEKS_3_4_AUDIT.ipynb
```

The [audit notebook](research/WEEKS_3_4_AUDIT.ipynb) reproduces metrics from exported predictions and walks through the simulator, raw trial fields, labels, features, and split checks. Predictions, executed notebook outputs, and trial-level audit files are written to `data/processed/verification/`.

## Motor-first simulator and models

The [motor-first v2 research workflow](analysis/MOTOR_V2.md) adds real event replay, empirical simulator validation, and separate offline assistance comparisons. The commands below reproduce the frozen v1 experiments.

The motor-first experiment uses the locally acquired Mendeley and neuroQWERTY archives. Run from the repository root with the research dependencies installed. All four stages run on CPU.

```sh
export PYTHONPATH="$PWD/backend"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
backend/.venv/bin/python research/motor_timing.py
backend/.venv/bin/python research/motor_simulator.py
backend/.venv/bin/python research/motor_evaluate.py
backend/.venv/bin/python research/motor_correction.py
```

The scripts write empirical timing blocks, 16,000 simulated trials, model artifacts, and evaluations under `data/processed/motor_first/`. Archive and participant-level files stay local. Run the original Aalto import and retain the original runtime priors to reproduce the secondary benchmark and legacy correction comparator described in the [report](research/REPORT.md#motor-first-simulator-and-models).

### Verify the frozen motor-first run

Run the audit after generating the artifacts and retaining the original priors and Aalto import. It reads the local files without regenerating them. [Audit results](research/REPORT.md#independent-motor-first-verification)

```sh
python3 research/acquire.py --verify-only mendeley neuroqwerty tappy aalto
PYTHONPATH=backend OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 \
  backend/.venv/bin/python research/verify_motor_first.py
```

To exercise repeat suppression through the browser's keyboard and editing pipeline, start Vite and a disposable Chrome instance in separate terminals. The script uses an isolated local tab and prints each verified input result.

```sh
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5191 --strictPort
google-chrome --headless --no-first-run --remote-debugging-port=9291 \
  --user-data-dir="$(mktemp -d)" about:blank
node research/verify_repeat.mjs
```

## Week 5 correction experiment

Run from the repository root with the frozen motor-first files in place. The checksum lock covers the Week 4 simulator source, datasets, evaluation artifacts, and historical comparators. The local snapshot of this run is under `data/processed/frozen/week-4-motor-first/`. Week 5 writes aggregate results only to `data/processed/week5/`.

```sh
sha256sum --check research/motor-first-frozen.sha256
export PYTHONPATH="$PWD/backend"
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
backend/.venv/bin/python research/week5_correction.py diagnose
backend/.venv/bin/python research/week5_correction.py select --verify-scores
backend/.venv/bin/python research/week5_correction.py test --verify-scores
sha256sum --check research/motor-first-frozen.sha256
```

`diagnose` and `select` read validation. `test` uses the saved validation selection and records its hash. With `--verify-scores`, the independent edit scorer checks the counts for each distinct proposed output. See the results and the deployment decision in the [Week 5 report](research/REPORT.md#week-5-personalized-autocorrection).

## Week 6 adaptive practice

Profiles use saved physical keystrokes to generate practice. Calibration continues until a target has enough usable observations. When a target qualifies, prompts include matched assessment words that measure immediate changes in typing performance. Change **Letters to avoid** to exclude keys from future prompts. Press Enter whenever you are ready to finish.

### Vocabulary provenance

Live prompts use the English **large** list in Robyn Speer's [Wordfreq 3.1.1 release](https://pypi.org/project/wordfreq/3.1.1/). The release documents seven English domains, including subtitles, news, web text and books. The subtitle data include the freely available [SUBTLEX-US frequencies by Marc Brysbaert and Boris New](https://www.ugent.be/pp/experimentele-psychologie/en/research/documents/subtlexus/overview.htm). Wordfreq documents its data under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and its code under Apache 2.0.

The PyPI wheel was checked against the publisher's SHA-256 `4b1c6ecffc6198be3396d5cf871c4423ca71c907c231348d352dd54d62b97473`. AdaType takes the first 10,000 entries that match ASCII lowercase words of 2–12 characters in the published rank order. The runtime checks the SHA-256 of that exact list, serialized as ASCII with one word per line and a final newline. The filter and vocabulary size define AdaType's prompt inventory. Guest and offline starters are frozen outputs from the same list. Older phrase IDs are still accepted for saved or retried attempts, and the separate pilot and demo banks keep their established content.

### Measurement evidence and open validation

- [Dhakal et al., CHI 2018](https://userinterfaces.aalto.fi/136Mkeystrokes/resources/chi-18-analysis.pdf) define inter-key interval as keydown-to-keydown and keypress duration as keydown-to-keyup. AdaType uses a five-second upper bound for inter-key intervals, following their preprocessing. Speed uses the published five-characters-per-word convention.
- [Soukoreff and MacKenzie, CHI 2003](https://www.yorku.ca/mack/chi03.html) distinguish corrected and uncorrected typing errors. This supports keeping repair evidence separate from visible final accuracy. AdaType's rules for identifying repeat episodes, attributing insertions to adjacent letters, and targeting long holds only when repeats co-occur are implementation choices. Their reliability on AdaType users still needs validation.
- The replay-verified validation and test splits of the local [Aalto 136M Keystrokes dataset](https://userinterfaces.aalto.fi/136Mkeystrokes/) contained 639 trials from 326 participants. Of 16,717 adjacent-letter intervals, 59 exceeded the old two-second cutoff and two exceeded five seconds. Among 90 participants with at least three usable trials, two reached eight observations of any one bigram in their first three trials and none also met the 25% slow-bigram threshold. AdaType now starts targeting when evidence qualifies, with no fixed trial count. The corpus could assemble an unrestricted practice block and matching assessments for 375, 356 and 340 of the 459 observed bigrams at 30%, 50% and 70%, respectively. These counts describe coverage in this sample.
- [Li et al., WWW 2010](https://www.microsoft.com/en-us/research/wp-content/uploads/2016/02/p661.pdf) support the LinUCB method and identify exploration as an application parameter. AdaType's exploration coefficient, observation gates and shrinkage, history windows, severity cutoffs, reward scales, and probe sizes remain provisional. The 30/50/70 exercise levels and 70/20/10 reward weights are product settings. The Aalto recordings do not contain randomized AdaType exercises or later retention measurements. A controlled study with matched later assessments is needed to estimate training effects or tune those settings. [Winstein et al., 1994](https://pubmed.ncbi.nlm.nih.gov/7886280/) separately measured acquisition, retention, and transfer in a motor-learning experiment.

Reproduce the coverage check against the processed Aalto data produced by the existing import workflow. The audit prints its input SHA-256 and aggregate results.

```sh
PYTHONPATH=backend backend/.venv/bin/python research/audit_live_practice.py
```

Reproduce the pooled statistics and selection comparison from the frozen motor-first trials. The commands work from the repository root and write aggregate reports under `data/processed/week6/`.

```sh
sha256sum --check research/motor-first-frozen.sha256
export PYTHONPATH="$PWD/backend"
backend/.venv/bin/python research/week6_practice.py fit
cmp data/processed/week6/priors.json backend/practice-priors.json
backend/.venv/bin/python research/week6_practice.py validation
backend/.venv/bin/python research/week6_practice.py test
backend/.venv/bin/python -m unittest discover -s backend/tests -v
```

The training split supplies pooled statistics. Validation checks the policy before the held-out replay. The replay measures exercise selection and immediate difficulty. [Week 6 methods and results](research/REPORT.md#week-6-adaptive-practice)

### Week 6 follow-up

Run from the repository root with the frozen files and research dependencies in place. The follow-up reads the existing timing bank and writes separate aggregate results, including the controlled capitalization benchmark, under `data/processed/week6_followup/`.

```sh
sha256sum --check research/motor-first-frozen.sha256 research/week6-frozen.sha256
export PYTHONPATH="$PWD/backend"
export OPENBLAS_NUM_THREADS=2
backend/.venv/bin/python research/week6_followup.py development
backend/.venv/bin/python research/week6_followup.py evaluation
sha256sum --check research/motor-first-frozen.sha256 research/week6-frozen.sha256
```

The development and evaluation scenarios use distinct donors, prompts, and seeds. The length-only baseline is part of the research runner. [Follow-up results](research/REPORT.md#week-6-follow-up) · [Simulator assumptions](research/SIMULATOR_ASSUMPTIONS.md)

## Weeks 7–8 evaluation and demo

Run the benchmark from a checkout with the research dependencies installed. Use `--processed-dir` to point to the frozen local artifacts from another worktree. Results write to `data/processed/week78/` unless you set `--output-dir`.

```sh
export PYTHONPATH="$PWD/backend"
export OPENBLAS_NUM_THREADS=2
backend/.venv/bin/python research/week78_evaluation.py development
backend/.venv/bin/python research/week78_evaluation.py evaluation
```

Open [the project presentation](research/presentation.html) for the results and demo sequence. The supervised pilot runs at `/?pilot=ab` or `/?pilot=ba` on the local app. Follow [the pilot protocol](research/PILOT.md#weeks-78-supervised-session) before any volunteer session. [Final research results](research/REPORT.md#week-7-experimental-evaluation-and-week-8-ablation)

## Evaluate live practice with simulated motor profiles

The live evaluation uses source-verified motor-v2 donor data and runs the production API against a temporary database. Each simulated profile types the live trainer's prompts and a paired general-practice control. When the trainer selects a target, both arms type the same assessment words around their respective practice blocks. The report counts target exposure, usable traces, eligible rewards and saved updates. The simulator holds motor behavior stationary across attempts.

With the research dependencies and [fitted motor-v2 artifacts](analysis/MOTOR_V2.md#run-and-inspect-v2) available, run from the repository root:

```sh
export PYTHONPATH=backend:research
backend/.venv/bin/python research/evaluate_live_practice.py
```

This runs 20 rounds for 16 Parkinson's-derived and 16 control-derived profiles by default. Set `--profiles-per-cohort`, `--rounds`, `--cohort`, `--seed`, or `--out` to change the run. By default, aggregate JSON goes to `data/processed/live_practice/`. Donor parameters, raw traces and the temporary database stay out of the report.

The device stress runs use motor-v2's existing synthetic scenarios. Bounce Keys replay calls the production TypeScript filter and requires Node 24 or newer.

```sh
backend/.venv/bin/python research/evaluate_live_practice.py --cohort parkinsons \
  --profiles-per-cohort 8 --rounds 15 --scenario bounce_fast --bounce-keys
backend/.venv/bin/python research/evaluate_live_practice.py --cohort parkinsons \
  --profiles-per-cohort 8 --rounds 15 --scenario os_repeat --suppress-repeats
```

See the [live practice evaluation](analysis/LIVE_PRACTICE_EVALUATION.md) for the reference results and evidence limits.

## Verification

```sh
npm --prefix frontend run build
npm --prefix frontend test
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s research -p 'test_*.py' -v
```
