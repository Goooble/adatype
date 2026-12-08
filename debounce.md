# Bounce Keys

The keyboard map below **Typing practice** shows printable keys and their configured thresholds. Each key is color-coded and labeled by source: global default, personal global, or per-key calibration. Printable keys use the most specific available setting. Practice settings let you turn filtering on or off, check calibration, or reset thresholds and their recorded evidence while keeping practice scores.

AdaType checks for calibration after every completed, recorded attempt, including while filtering is off. It compares physical input with the prompt and uses repeats it can label as likely accidental or intentional. Learned thresholds apply from the next attempt. Calibration can start after the first recorded phrase containing usable repeat examples of both kinds.

## Why the global threshold is 33 ms

**33 ms** is AdaType’s starting threshold when you enable Bounce Keys. Trewin and Pain’s 1997 publication reported personalized settings of 2–5 ticks after replaying Macintosh keydown and keyup logs from a study of 20 typists with motor disabilities and six comparison typists. The logs used sixtieths of a second, so the shortest reported setting was `2 × 1000 ÷ 60 ≈ 33.3 ms`. AdaType uses that lower endpoint rounded to 33 ms because a shared starting value needs to leave room for fast intentional repeats. The paper’s error counts were estimates from replaying individualized settings. [Dynamic Modelling of Keyboard Skills, sections 4 and 8](https://homepages.inf.ed.ac.uk/rbf/MY_DAI_OLD_FTP/rp862.pdf)

Filtering is opt-in because a single delay can block intentional repeats. In AdaType’s frozen test replay, applying 33 ms suppressed all 28 injected accidental repeats and also suppressed 85 of 824 intentional repeats. The value is a literature-derived starting point. Its benefit for AdaType users needs prospective evaluation. The map shows the configured value even when filtering is off.

- In *Keyboard and Mouse Errors Due to Motor Disabilities* (1999, *International Journal of Human-Computer Studies*), Trewin and Pain studied 20 computer users with motor disabilities and six comparison participants. They distinguished separate, unintended strikes from operating-system repeats after a prolonged hold. Seven participants made bounce errors, with substantial differences in frequency. [Published paper](https://www.sciencedirect.com/science/article/pii/S1071581998902385) · [Author manuscript, section 5.5](https://homepages.inf.ed.ac.uk/rbf/MY_DAI_OLD_FTP/rp838.pdf)
- Trewin’s 1998 thesis defines the repeat interval from the first key’s release to the second key’s press. In one evaluation, the model recommended 2–9 ticks per individual. Applying those settings to the recorded logs was estimated to remove 19 of 38 non-Caps Lock bounce errors and four deliberate presses. [Towards Intelligent, Adaptive Input Devices for Users with Physical Disabilities, chapter 7](https://era.ed.ac.uk/server/api/core/bitstreams/fd373214-6613-4dde-abeb-cb96ffb8d110/content#page=194)
- In *A Model of Keyboard Configuration Requirements* (1999, *Behaviour & Information Technology*), Trewin and Pain evaluated a model with 20 participants with motor disabilities and ten comparison participants. For three of the people recommended a delay, applying the selected setting or the larger of two proposed settings would have blocked more deliberate repeats than bounce errors. [Published article, section 4.4 and Table 2](https://citeseerx.ist.psu.edu/document?doi=6c127a678078ffc8e38b408d2df5736a78941058&repid=rep1&type=pdf)
- In *Automating Accessibility: The Dynamic Keyboard* (ASSETS 2004), Trewin reported preliminary field results from people using adaptive accessibility settings and raised concerns about dynamically adjusting debounce. AdaType holds a threshold steady during an attempt. [IBM Research publication](https://research.ibm.com/publications/automating-accessibility-the-dynamic-keyboard)
- In *Improving Web Accessibility Through an Enhanced Open-Source Browser* (2005, *IBM Systems Journal*), Hanson and colleagues give 50 ms as an example of a more typical personally indicated delay than the Windows 500 ms minimum they tested. AdaType includes 50 ms as a comparison in the simulated replay. [Published paper, pp. 582–583](https://doi.org/10.1147/SJ.443.0573)

## Timing and calibration

The browser checks the elapsed monotonic time between a physical keyup and the next keydown for the same physical key. The key must be consecutive, with no intervening non-Shift key action or focus boundary. Filtering uses a strict less-than comparison. Each release, including one from a blocked press, starts a new interval within a burst. Held-key repeats have their own setting. The browser can only measure events delivered to the focused AdaType field. The operating system, keyboard firmware, input methods, and assistive devices can swallow events or omit a dependable physical key code. AdaType breaks the timing chain on focus loss or inconsistent events. Calibration skips pasted or composed attempts and excludes text it cannot reliably link to physical events.

Live calibration fits hierarchical logistic regression to the profile's accumulated observations. The model starts with a fixed curve anchored at the configured default threshold and estimates a shared profile adjustment plus a nested adjustment for each physical key. Centered Gaussian priors pull sparse per-key estimates toward the profile estimate and the profile toward the default. The fit uses maximum a posteriori estimates and the profile's own practice data.

The curve decreases as the gap grows, so the browser can keep using one integer millisecond threshold per key. With the default 3:1 cost ratio, the model proposes blocking when estimated accidental-repeat probability exceeds 75%. The API rounds the proposed boundary down, caps it, and checks the recorded examples before applying it. A learned threshold must preserve all labelled intentional repeats in its scope and reduce observed weighted loss against its fallback. Both repeat types must occur in a scope before a fitted threshold can be applied there. Keys without a qualifying override inherit the profile threshold or global default. These checks use calibration data. They do not measure how the filter performs on future attempts.

Set API environment variables to adjust the policy. Restart the API after changes.

| Variable | Default |
| --- | ---: |
| `ADATYPE_BOUNCE_DEFAULT_MS` | 33 |
| `ADATYPE_BOUNCE_MAX_MS` | 250 |
| `ADATYPE_BOUNCE_INTENTIONAL_COST` | 3 |

The additional settings below apply to the historical replay.

| Variable | Default |
| --- | ---: |
| `ADATYPE_BOUNCE_TRAIN_TOTAL` | 20 |
| `ADATYPE_BOUNCE_TRAIN_EACH` | 5 |
| `ADATYPE_BOUNCE_TRAIN_ATTEMPTS` | 3 |
| `ADATYPE_BOUNCE_VALIDATE_TOTAL` | 10 |
| `ADATYPE_BOUNCE_VALIDATE_EACH` | 3 |
| `ADATYPE_BOUNCE_VALIDATE_ATTEMPTS` | 2 |
| `ADATYPE_BOUNCE_MIN_IMPROVEMENT` | 2 |

## Replay results

Run the replay against the frozen motor-first simulator from the repository root. The replay applies each threshold when scoring its condition, fits on each profile’s earlier attempts, and scores the four final attempts against the simulator’s injected intent.

```sh
PYTHONPATH=backend backend/.venv/bin/python research/bounce_evaluate.py --split test
```

Add `--calibration logistic` to replay the live logistic policy against the same frozen attempts. In that replay, 23 of 150 profiles had both labels and reached a model fit. Fourteen profiles applied a personal threshold and one applied a per-key override. With both levels enabled, the policy blocked 22 of 28 injected extra repeats and 70 of 824 intentional repeats. The fixed 33 ms setting blocked all 28 extras and 85 intentional repeats. A diagnostic replay of the previous live threshold search produced the same aggregate counts as the logistic policy.

In the historical replay, none of the 150 test profiles met the later-validation requirements in the first 12 attempts, so both personalized conditions used the 33 ms fallback. The 600 test holdout attempts had 28 accidental repeats, 824 intentional repeats, and two attempts with a burst of at least three physical strikes.

| Test condition | Accidental repeats suppressed | Accidental repeats missed | Intentional repeats suppressed | Weighted loss |
| --- | ---: | ---: | ---: | ---: |
| Filtering off | 0 | 28 | 0 | 28 |
| 33 ms global fallback | 28 | 0 | 85 | 255 |
| 50 ms comparison | 28 | 0 | 115 | 345 |

On the separate validation split, 17 ms suppressed 31 of 32 accidental repeats and blocked 68 of 782 intentional repeats. At 33 ms, the counts were 32 and 88, respectively. A previous validation run with a 0 ms fallback and lower sample gates (8 training observations with at least 2 of each class and 5 validation observations with at least 1 of each class) let 10 of 150 profiles reach validation and 4 adopt a global threshold. It caught one of 32 accidental holdout repeats with no intentional suppressions and produced no per-key thresholds.
