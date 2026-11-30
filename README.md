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

Open [the app](http://localhost:5173) or [the API docs](http://localhost:8000/docs). Set `ADATYPE_API_URL` when starting Vite if the API uses a different port. A fresh checkout runs with original practice prompts and built-in defaults. Restart the API after generating new research priors to use them in practice.

Practice timing starts on your first text entry. AdaType can recognize the end of a prompt even when the entry contains typos, and it scores what you actually typed. If an ending is ambiguous, add a space, press **Enter**, or select **Finish attempt**. Paused time is excluded from WPM. Pasted attempts show accuracy only and are excluded from practice history.

Guest practice saves scores in this browser unless you turn off **Save guest scores in this browser**. With profile recording enabled, AdaType saves a browser copy of each score and sends the practice attempt to the local API. The API stores derived statistics and scores. The browser copy contains metrics only and remains available if profile saving fails. **Progress** shows the latest and recent results for assisted and unassisted practice, marks where each score was saved, and exports a scores-only CSV. Use **Clear guest scores** in Progress to remove the browser’s guest history.

In **Free typing**, the text remains in browser memory and the local API receives the current and preceding words when correction is enabled. Deleting a profile removes its attempts, feedback, and cached scores for that profile.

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

See the [study design and data contract](research/STUDY_DESIGN.md) for hypotheses, error definitions, data splits, and the logging rules. See the [evaluation report](research/REPORT.md) and [demo presentation](research/presentation.html) for results and limitations. The [pilot protocol](research/PILOT.md) defines the future volunteer evaluation.

## Verification

```sh
npm --prefix frontend run build
npm --prefix frontend test
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s research -p 'test_*.py' -v
```
