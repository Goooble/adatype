# How AdaType was tested with simulated typing

The evaluation checked whether AdaType could find a practice target, write a prompt that gives it enough practice, and save the results correctly. The simulator kept each profile’s typing behavior the same throughout the run. This let us see how much the scores can change from one attempt to the next even when typing ability stays the same.

## Where the typing came from

The simulator uses patterns from a published English copy-typing study with people with Parkinson’s and a control group. Each simulated profile draws on one distinct participant’s fitted patterns for the main run. The simulator uses recorded timing patterns and examples of mistakes and repairs to generate new keystrokes for AdaType’s prompts. Some timestamps in the source data were filled in by the study authors. An earlier check against separate recordings found similar typical timing, with fewer repairs in the simulation. All words came from the same verified Wordfreq list used by the trainer. [Typing study](https://aclanthology.org/2020.conll-1.47/) · [Publisher checksums](https://api.osf.io/v2/nodes/ean63/files/osfstorage/) · [Earlier validation](MOTOR_V2.md#reference-run) · [Word list](../README.md#vocabulary-provenance)

## How each round worked

1. Each simulated typist used two fresh AdaType accounts. One received adaptive practice. The other was the comparison account and received general practice.
2. Both accounts typed the same prompt while the trainer was gathering enough evidence to find a target. Once it found one, both got the same two check words at the start and end. The middle contained ten practice words. Only the adaptive account’s middle block was built around the chosen target.
3. Both attempts started with the same random seed, a number that lets the run be repeated. Different words could produce different keystrokes. The simulator sent presses, releases, and edits to the same save endpoint the browser uses.
4. The runner checked which words contained the target, whether the check words matched, and whether the trainer saved one update for each usable score. It also resent each adaptive account’s first attempt and checked that the saved history counted it once. All attempts went into a temporary database.

## Settings used

| Setting | Value |
| --- | --- |
| Random seed | 702 for all three runs |
| Main run | 16 Parkinson’s-derived profiles and 16 control-derived profiles, 20 rounds each, both repeat filters off |
| Fast extra presses | Eight Parkinson’s-derived profiles, 15 rounds each, Bounce Keys on. The simulator gave each correctly typed letter a 2.5% chance of an extra press and used one quarter of the sampled same-key gap for those extras. Bounce Keys started at 33 ms. |
| Held-key repeats | Eight Parkinson’s-derived profiles, 15 rounds each, held-letter filtering on. Each simulated press had a 1% chance of a prolonged hold of 425–700 ms, with repeats starting at 350 ms and continuing every 65 ms. |
| Target selection | Up to 20 recent usable attempts. A slow key pair needed at least eight timing samples and a typical gap at least 25% above the profile’s overall typical gap. An error target needed at least 12 chances, three mistakes, and an adjusted rate at least five percentage points above the profile’s overall rate for that kind of mistake. A long hold also needed evidence of unintended repeats. |
| Practice intensity | Three, five, or seven of the ten practice words contained the target. The trainer started at 50% when feasible and used its LinUCB selection model after the first usable reward, with exploration set to 0.1. |
| Score and update | Each check block needed at least two usable observations of the target. The score combined 70% target improvement, 20% raw accuracy improvement, and 10% speed improvement after placing each change on the same scale. An accuracy drop cancelled any positive speed gain. |

The device settings were deliberate stress-test inputs. The target and scoring settings describe the trainer tested here.

## What happened

| Run | Attempts across both accounts | Profiles that reached a target | Targeted rounds | Adaptive rounds with a usable score |
| --- | ---: | ---: | ---: | ---: |
| Main run | 1,280 | 32 of 32 | 140 | 138 of 140 |
| Fast extra presses | 240 | 8 of 8 | 31 | 25 of 31 |
| Held-key repeats | 240 | 6 of 8 | 18 | 16 of 18 |

- Across the 140 targeted rounds in the main run, **41.3%** of adaptive practice words contained the target, compared with **4.4%** in the same rounds of general practice. The median was 11 rounds to reach the first target, with a range of 5 to 20 rounds.
- All **1,760 attempts** produced usable keystroke evidence. Each targeted exercise delivered its requested number of target words. Saved updates and retry counts matched what the runner expected. Bounce Keys blocked 299 presses in its stress run, and held-letter filtering blocked 524 repeat events in its run. These counts include both accounts.
- Positive and negative rewards each appeared **69 times** in the main adaptive run while simulated ability stayed fixed. In the 134 rounds where both accounts had a usable score, the average paired difference was **+0.004** on the reward scale. Resampling whole profiles gave a 95% interval from **−0.061 to +0.072**.
- Slow key pairs made up **137 of 140** main-run targets. The simulator assigns most timing patterns independently of the keys being typed, so some apparent slow pairs can arise through normal variation. Repeated measurements with real users are needed to see whether the same targets come back and whether any gains last.

## Reproduce

From the repository root with [motor-v2 artifacts prepared](MOTOR_V2.md#run-and-inspect-v2):

```sh
export PYTHONPATH=backend:research
backend/.venv/bin/python research/evaluate_live_practice.py \
  --out data/processed/live_practice/reference-typical.json
backend/.venv/bin/python research/evaluate_live_practice.py --cohort parkinsons \
  --profiles-per-cohort 8 --rounds 15 --scenario bounce_fast --bounce-keys \
  --out data/processed/live_practice/reference-bounce-fast.json
backend/.venv/bin/python research/evaluate_live_practice.py --cohort parkinsons \
  --profiles-per-cohort 8 --rounds 15 --scenario os_repeat --suppress-repeats \
  --out data/processed/live_practice/reference-os-repeat.json
```

The JSON files record the settings, results for each group, and the counts used to calculate each result. They also record checksums that identify the exact inputs and code used.
