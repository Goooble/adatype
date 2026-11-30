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
