# Guided motor-accessible touch typing

## Product goal

The trainer helps users practice finding and recalling reachable keyboard locations with a self-selected physical technique. Start with a comfortable key set, rehearse the same locations in short drills, and progress to sequences drawing from more of that set. The location guide helps establish an anchor. Users can turn it off when they want to practice recall. There is no required finger assignment, forced gaze pattern or speed threshold.

Learn tracks practice accuracy and offers separate transfer checks on new sequences. The checks measure entry accuracy on a different sequence. A browser cannot verify how much a user looked at the keyboard, how they placed their fingers, or whether practice transfers outside AdaType. Surface those limits in the interface.

## Explainable AI/ML

The learner estimates a probability of a correct response for each selected key. For a key with `c` correct attempts out of `n` observed opportunities, a Beta(2, 2) prior yields a Beta(2 + c, 2 + n − c) posterior. The posterior mean is `(2 + c) / (4 + n)`. This is a small Bayesian model with a neutral prior, and its inputs are observations from this curriculum. An estimate with little evidence remains near the prior.

The model reads up to 24 recent scored drills that observed each key. The lesson policy explores keys with sparse evidence and reinforces keys with lower estimates. Two keys with at least four observations each and an estimate of at least 65% unlock combination drills for those keys. If other keys need attention, the policy interleaves key-finding drills with combinations on the eligible subset. The reason near the next drill names the decision and gives its observed inputs. The expanded evidence view shows the formula. Thresholds are instructional choices awaiting human evaluation.

Effort and speed are distinct. Learn has no speed criterion. It aligns submitted letters to the attempted prompt prefix, ignoring spaces and case. It scores intended-letter accuracy rather than literal transcription or physical key presses. Finishing early or skipping avoids assuming that untyped keys are errors. Assisted longer-text Practice remains available alongside the curriculum.

## Verification

Run the synthetic curriculum check against a fresh temporary database. It goes through the actual FastAPI routes and SQLite persistence. It creates profiles with fixed but differing key accuracies and compares posterior predictions with the cold-start prior on independently seeded, matched responses. Transfer uses a fresh sequence with the same key mix and length as other checks on that set. It requires at least two keys and leaves the model unchanged. This check can verify that a statistical learner updates and uses user-specific evidence. It cannot show that a person learns from the drills.

```sh
PYTHONPATH=backend backend/.venv/bin/python research/verify_curriculum.py
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests -v
npm --prefix frontend test
npm --prefix frontend run build
```


Run the browser verification against a fresh Chromium profile and disposable API database:

```sh
node research/verify_learn.mjs http://127.0.0.1:5173/ http://127.0.0.1:9291
```

## Results

The 30 stationary scenarios each had 896 independent evaluation outcomes. Lower Brier loss means predicted probabilities better matched those outcomes. The same-history aggregate estimates one success probability for all of a profile's keys using identical observed lessons. The pooled oracle uses the simulated population's known marginal probability for each key. It represents a strong comparator with information the app does not have.

| Prior drills | Per-key learner | Same-history aggregate | Cold start | Pooled oracle |
|---:|---:|---:|---:|---:|
| 0 | 0.2500 | 0.2500 | 0.2500 | 0.0970 |
| 4 | 0.1842 | 0.1014 | 0.2500 | 0.0970 |
| 12 | 0.0991 | 0.0970 | 0.2500 | 0.0970 |
| 24 | 0.0884 | 0.0987 | 0.2500 | 0.0970 |

The simple aggregate performed better early. The per-key learner predicted the simulated outcomes better after 24 drills, once it had seen more of the key set. This comparison evaluates probabilities under the same lesson histories. It does not estimate whether adaptive ordering improves skill, whether 24 drills are an appropriate human dose, or whether the expected benefit is practical. The runner reproduced byte-for-byte across independent executions.

A separate perfect-input API check covering all 26 letters met readiness for all keys by 52 drills and retained that coverage through 128 drills. Controlled browser tests exercised individual key sets, displayed next-drill explanations, progression to combinations, skipping, fresh transfer content and persistence after reload. The transfer check records outcomes and never updates the practice posterior. Human evaluation should measure key-location recall and unassisted transfer with each participant's preferred access setup. [Existing pilot protocol](PILOT.md)
