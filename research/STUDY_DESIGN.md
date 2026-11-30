# AdaType study design and data contract

## Questions and comparisons

| Hypothesis | Comparison | Evidence and outcome |
|---|---|---|
| Personal edit patterns help correct unfamiliar typing errors. | Personalized correction versus population-only correction, with correction off as a baseline. | Held-out Aalto and synthetic replay. Compare character error rate, false corrections, and results by amount of calibration. |
| Adaptive practice selects more manageable prompts. | Adaptive, fixed-order, and weak-key selection for the same simulated profiles. | Compare error rates on the selected prompts. A separate volunteer pilot is needed to study transfer or retention. |
| Filtering held-key repeats helps where involuntary repeats are common. | Matched synthetic streams with and without repeat filtering. | Measure character error rate and confirm separate physical presses still produce intentional double letters. |
| A history of key transitions helps predict difficulty. | Pooled statistics, linear models, and gradient-boosted trees. | Compare error probability and calibration, and median absolute error for inter-key latency on held-out trials. |

Use participant- or profile-level paired comparisons. Reserve validation data for model and threshold selection. The [offline report](REPORT.md) records the exploratory baseline results, and the [pilot protocol](PILOT.md) defines the prospective human study.

## Evidence and error taxonomy

The categories below describe observable input behavior. Character alignment alone cannot establish whether a person intended to hold a key, press it twice, or correct it manually. [Trewin and Pain research archive](https://www.dai.ed.ac.uk/papers/authors/shari.html) · [How They Type](https://www.mingmingfan.com/papers/CHI26-CerebralPalsyTyping.pdf)

| Pattern | Representation |
|---|---|
| Omission | A target character has no aligned observed character. |
| Substitution | The aligned observed character differs. Neighboring keys are tagged separately in simulation and receive a different correction cost. |
| Insertion | An observed character has no aligned target. A duplicate of the preceding character is a candidate repeat. |
| Held-key repeat or long hold | Browser repeat flags identify held-key repeat events. Paired key press/release times measure hold duration. The simulation labels injected repeats and long holds. |
| Adjacent transposition | Two neighboring characters appear in reverse order. |
| Modifier error | Casing or modifier behavior differs from the target. Live browser scoring is case-sensitive. Aalto text is normalized to lowercase, so it cannot assess case errors in this pipeline. |
| Manual correction | A user-initiated deletion edit contributes to correction burden. Imported Aalto records supply recorded backspaces. |

## Dataset and split gates

- Verify the downloaded sources with the [committed lock](source-lock.json). Use `python3 research/acquire.py --verify-only` for offline SHA-256 and size checks. A full acquisition also checks archive integrity and source metadata.
- Aalto supplies prompt, final text, key events, and press/release timestamps. The importer samples 1,600 participant files with seed 42. It reserves the full York phrase set, assigns participants and normalized prompts independently by SHA-256, then keeps trials whose assignments agree. It verifies disjoint participants and prompts and reports retained, excluded, and replay-verified trial counts by split. Supervised replay uses only verified text.
- Tappy, neuroQWERTY, and Mendeley supply timing references. Their audits document parsed columns, units, record counts and filters. NeuroQWERTY visits are mapped through the publisher metadata. Mendeley and Tappy are kept separate because cohort overlap remains unresolved.
- Synthetic tests use distinct profiles and prompts and a different error regime. Prior observations for a held-out user or profile are limited to earlier calibration or completed trials. The CHI 2026 dataset stays outside the pipeline pending verified public access.

## Practice and logging

- Calibration and fixed practice use the same accessible input and scoring flow. There is no deadline. The timer begins with text entry, excludes pauses, and stops at a recognized phrase ending or explicit finish.
- Only consented, active practice collects focused-field keydown, keyup, edit-type, and boundary events. Timestamps are monotonic milliseconds relative to active practice time. Blur, pause, and composition mark timing boundaries. Unmatched key releases and composing key events are excluded from timing features. Negative flight time indicates overlapping presses.
- The API derives median hold, press-to-press latency, release-to-next-press flight time, and target-to-observed edit counts. Browser score backups contain metrics only. Pasted attempts and free-typing drafts stay out of saved practice history.
- Raw WPM uses displayed characters per five-character word and active minutes. Final character error rate uses adjacent-transposition edit distance divided by target length. Effective WPM uses target characters minus edit distance, floored at zero, per five-character word and active minute. The summary also reports the number of manual deletion edits.
