# AdaType

AdaType is a local research prototype for physical-keyboard users with limited hand or finger motor control. It offers untimed calibration, adaptive practice, optional correction and held-key repeat filtering, and progress against your own baseline. The browser also includes a free-typing workspace.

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

Open the app or the API docs. Set `ADATYPE_API_URL` when starting Vite if the API uses a different port. A fresh checkout runs with original practice prompts and built-in defaults. The API reads the legacy `data/processed/runtime-priors.json` when available. Restart the API after regenerating that file. The motor-first artifacts are for offline research. [App](http://localhost:5173) · [API docs](http://localhost:8000/docs)

Practice timing starts on your first text entry. Choose **Finish attempt** whenever you are ready. Practice settings let you turn off the Enter shortcut or show live speed. AdaType scores the submitted text. Word correction checks completed words after a space. Paused time is excluded from WPM. Pasted attempts show accuracy only and are excluded from practice history.

Guest practice saves scores in this browser unless you turn off **Save guest scores in this browser**. With profile recording enabled, AdaType saves a browser copy of each score and sends the practice attempt to the local API. The API stores derived statistics and scores. The browser copy contains metrics only and remains available if profile saving fails. **Progress** shows the latest and recent results for assisted and unassisted practice, marks where each score was saved, and exports a scores-only CSV. Use **Clear guest scores** in Progress to remove the browser’s guest history.

In **Free typing**, the text remains in browser memory and the local API receives the current and preceding words when correction is enabled. Deleting a profile removes its attempts, feedback, and cached scores for that profile.

## Product audit

Open **Why this phrase?**, **Why this correction?**, and **How your scores are calculated** in the app. The settings panel also explains the statistical selector and the word ranker. The audit distinguishes live behavior, synthetic results, and open study questions. [Product audit](research/PRODUCT_AUDIT.md) · [Evidence audit](research/PRODUCT_EVIDENCE.md)

To verify the main browser journey, run the API and frontend with a disposable database, then start a fresh Chromium profile as in the repeat verification below. Use the same app URL and browser debugging port:

```sh
node research/verify_product.mjs http://127.0.0.1:5191/ http://127.0.0.1:9291
```

## Learn touch typing

Open **Learn** and choose a small group of keys you can comfortably reach. Use whichever hand, fingers and landmarks work for you. Start by finding the keys, then practice alternating them. Use the location guide when helpful and try recalling the positions before looking when you feel ready. The drills have no countdown or speed target.

The explanation next to the drill identifies its focus and the observations behind it. A Bayesian learner tracks accuracy for each chosen key, updates from saved practice attempts, and uses that evidence to choose the next exercise. Transfer checks use a new sequence at the same scope and stay outside the model's practice history. They show how you typed a different sequence, and the app cannot tell where you looked or which finger you used.

**Practice** remains available for longer prompts and optional motor assistance. Learn combines explicit technique practice with personalization. [Curriculum design and verification](research/TOUCH_TYPING_CURRICULUM.md)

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

Practice profiles learn from saved attempts. The first three eligible attempts calibrate the selector. **Fixed practice** follows the prompt order, **Practice difficult keys** favors letters with higher estimated error rates, and **Adaptive practice** also uses key transitions, typing pace, editing burden, and recent practice. Estimates use recent key gaps and are guidance for exercise choice. Choose **Finish attempt** when you are ready, or use Enter if the shortcut is enabled.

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

## Verification

```sh
npm --prefix frontend run build
npm --prefix frontend test
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s research -p 'test_*.py' -v
```
