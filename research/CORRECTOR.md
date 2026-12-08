# Learned personal autocorrect

`backend/learned_corrector.py` replaces the hand-weighted word scorer with a model that is pretrained
globally and keeps learning from each profile. The old scorer remains as the fallback
(`ADATYPE_CORRECTOR=heuristic`, or if `backend/corrector-priors.json` is missing).

## How it works

1. **Candidates.** Dictionary words (`wordfreq`, top 60k) within about two edits: any single edit, up to
   two extra letters, or one edit plus one missing letter. The typed word itself ("keep") is always a
   candidate, plus words the person has accepted for that exact typo or uses often.
2. **Ranker.** A conditional-logit (softmax) model scores every candidate from 19 features: word
   frequency, frequency gain over the typed word, edit cost, edit type (swap, adjacent-key, far-key,
   omission, insertion, doubled key), first-letter mismatch, bigram context, and five personal features
   (key habits, edit-type habits, words they use, accept/reject history for this exact typo, their error rate).
3. **Decision.** `p >= tau_suggest` (0.5) shows a suggestion; `p >= tau_auto` applies it. `tau_auto` is
   calibrated on development typists so automatic changes are about 99% correct there.
4. **Learning.** After each labelled word the profile gets (a) updated counts and (b) one SGD step on a small
   per-profile weight correction (L2-bounded). Labels come from accepted and rejected suggestions
   (`PUT /feedback`, applied once per feedback id) and from practice attempts, where the target phrase
   gives the intended word for each typed word (`POST /attempts`, pasted attempts excluded).
5. **Control.** `GET /profiles/{id}/corrector` shows what was learned; `DELETE` resets it.

Stored per profile: counts of edit patterns, words the person meant, and typo -> fix pairs (capped at
about 1,500 entries each). Practice prompts are fixed, so this is low sensitivity, but it is more
than the old character-level statistics.

## Reproduce

    PYTHONPATH=backend python research/corrector_ml.py train        # ~2 min, writes backend/corrector-priors.json
    PYTHONPATH=backend python research/corrector_ml.py evaluate     # held-out typists vs the old scorer
    PYTHONPATH=backend python research/corrector_ml.py personalize  # learning curve

## Results (simulated typists only)

36 held-out simulated typists, 7,576 words, never used for training or threshold choice:

| | typos fixed | wrong fix | clean words changed | auto: typos fixed | auto precision |
|---|---|---|---|---|---|
| Old heuristic | 63.5% | 4.2% | 0.00% | 53.2% | 98.7% |
| Learned, cold start | 78.0% | 4.7% | 0.07% | 69.3% | 98.1% |

Gain in typos fixed: +14.3 points, 95% user-bootstrap CI [+10.1, +18.3]. 47 well-known human misspellings
(recieve, definately, thier...): 30 fixed vs 10 for the old scorer, 1 wrong each.

Learning curve (12 typists, fresh text, counts + online weights): typos fixed 80.2% with no history,
84.0% after 25 labelled words, 85.2% after 100, 85.9% after 300. Wrong fixes fall from 4.1% to 2.5%.

## Limits

* Typists are the project's simulator, whose habits are consistent by construction, so personal gains
  here are an upper bound. Real users need the pilot to confirm them.
* About 9% of simulated typos are outside candidate coverage (three or more edits).
* 1.5% of rare correct words (ranks 20k-40k) get changed, against 0% for the old scorer.
* The per-profile weight correction helps only slightly (about one point fewer wrong fixes and
  false changes); most of the personalisation comes from the count features.
* Bigram context uses only the demo prompts unless `data/processed/runtime-priors.json` exists.
