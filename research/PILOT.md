# AdaType usability pilot protocol

Use this protocol after institutional approval and informed consent. Keep the offline correction and recommendation benchmark as a separate analysis. This pilot measures usability, immediate assistance effects, and exploratory retention.

## Setup

- Use the same physical keyboard and browser for all sessions for each participant. Let participants use their usual setup and access settings. Record the configuration as study metadata.
- Use a fresh study profile with an assigned code. Store the link between study codes and participant identities outside AdaType. Collect opt-in practice metrics and brief usability feedback. Keep free typing out of the study dataset.
- Prepare six disjoint phrase groups of similar length and difficulty. Assign one group each to calibration, baseline, immediate transfer, and follow-up transfer. Balance the remaining two practice groups across the intervention orders. Use the same first-input timing rules and options in all blocks.

## Session sequence

1. **Calibration and baseline.** Offer a brief orientation and untimed familiarization. Then record an unassisted block with correction and held-key filtering off. Tell participants they can pause, finish with errors, skip, or stop at any time.
2. **Counterbalanced practice.** Assign participants evenly to one of two orders using the participant code in the study roster. One order starts with suggestions and then uses correction off. The other order reverses those conditions. Keep the exercise strategy fixed across both blocks, use different prompt groups, and allow a break between blocks. Use the same number of prompts per block.
3. **Immediate transfer.** Turn correction and held-key filtering off. Use the fresh transfer group to measure unassisted performance. Collect optional feedback about correction, effort, and controls.
4. **Follow-up.** At a predeclared interval, repeat unassisted testing on the fourth phrase group. Record absences and incomplete sessions. Compare retained performance with baseline and immediate transfer.

## Measures and interpretation

Use effective WPM, character error rate, and manual correction actions. Export scores from Progress after each block. The CSV includes timestamps, assistance applied, and completion method, without typed text, key events, or profile identifiers. Keep the study roster and block labels separately. Record assistance mode, block order, prompt group, skipped attempts, and whether an attempt was ended early. Summarize differences within each participant and report paired participant-level intervals. Check whether the assistance effect changes by order. Define exclusion and retention rules before recruitment. Treat changes in the follow-up block as exploratory because the pilot has no separate control group for learning.

Keep the pilot local until the approval and data-handling arrangements are complete. Report the number of participants and attempts contributing to each comparison.

## Weeks 7–8 supervised session

The app provides a scores-only pilot for the immediate assistance and usability question. This session uses ordinary unrestricted typing or the participant's usual access settings. Record relevant settings separately using the assigned study code. Run the session only after the study team has the required approval and has obtained informed consent. The app's confirmation checkbox records readiness to start in the tab. The facilitator remains responsible for the consent record.

1. Assign a non-identifying code such as `P014` and balance assignments between **AB** and **BA**. In a fresh local browser tab, open `http://localhost:5173/?pilot=ab` or `http://localhost:5173/?pilot=ba`. Verify the local API is running and smoke-test suggestions before the session.
2. Start with two unassisted baseline prompts. **AB** then receives three prompts with suggestions off, followed by three with suggestions available. **BA** reverses the conditions on the same two prompt blocks. Repeat filtering stays off and the exercise sequence stays fixed. The participant chooses whether to accept or ignore a suggestion. Allow a break between blocks and use the same hardware and usual access settings throughout.
3. End with two fresh unassisted prompts. The participant can press Enter at any time to finish, pause, skip, or stop. Record early finishes, device settings and optional feedback separately. In the debrief, ask what helped, what interrupted typing, and whether the controls were understandable. Use the approved study documents for withdrawal, storage and retention.
4. Let the participant download or decline to download the scores. The dedicated flow stores scores in tab memory and bypasses browser history and local profiles. The CSV has the assigned code, order, prompt IDs, condition and metrics. It excludes typed text and event streams. The suggestions condition still sends the current and preceding word to the local API for processing. Keep exports and any separate study records in the approved local storage. Never put them in Git.

Analyze complete condition pairs and report skips, pastes and unavailable suggestions alongside the count of excluded sessions. The analysis retains order-specific summaries and pairs within each participant. Its metrics are effective words per minute, character error percentage, and manual corrections per 100 intended characters. An exploratory transfer contrast compares baseline and final unassisted blocks. It cannot isolate learning, retention or a clinical effect in this single-session design. The earlier longitudinal protocol remains available for an approved separate study.

```sh
python3 research/pilot_analysis.py /approved/local/pilot-exports/*.csv
```

The browser workflow can be rehearsed without enrolling anyone. Label rehearsal scores as dry-run fixtures and keep them out of human analyses. The project has no enrolled-participant results.
