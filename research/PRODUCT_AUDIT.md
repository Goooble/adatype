# AdaType product audit

## Direction

AdaType should help people with limited hand or finger motor control practice transferable keyboard entry using their preferred physical technique. It supports deliberate pacing, choice of assistance, and avoiding difficult letters. It currently observes text and key events and has no way to identify finger placement, preferred gaze or movement capacity. The product goal is more usable keyboard practice, with transferable learning as a study question. The interface presents its immediate results without prescribing a ten-finger technique or a speed target.

The Weeks 7–8 baseline had a runnable local application, a supervised pilot workflow, offline evaluations and a final demo. The live app estimates key difficulty from practice summaries and uses a conservative lexical ranker. The offline Ridge, boosted and experimental correction models are research comparators. The audit retained the useful live mechanisms and prioritized control and measurement before any model replacement. [Live model and evidence audit](PRODUCT_EVIDENCE.md)

## What changed

| Priority | Finding | Decision and implementation |
|---|---|---|
| Practice control | Enter could accidentally end a trial, and retained key repeats could reach the next focused control. The live speed readout could add pressure. | Provide a separate Finish attempt button, an optional Enter shortcut and a speed display preference. The live display starts hidden. Held activation keys do not repeat a button action. Restart asks before clearing a draft. |
| Personalization integrity | Early completion fed an untouched suffix to the word ranker as deletions. Automatic replacements sent their own positive feedback. | Keep the full-phrase score, but learn from the attempted prefix. Use explicit accepted suggestions and undo actions for correction feedback. Unlike newly saved summaries, older entries can still include suffix deletions. |
| Comparable observations | Pasted input could reach the API, and composition could be mistaken for motor events. The prior “Unassisted” label also included attempts with suggestions enabled and no changes applied. | Reject attempts marked as pasted at the server. Composition attempts can score and are excluded from personalization. Group progress by whether assistance was applied. A supervised unassisted probe still requires the facilitator to turn assistance off. |
| Capital selection | The archived matched-case test showed that a single encounter could bias prompt selection toward capitals long afterward. | Enable the dedicated capitalization signal only after capital misses in two separate eligible attempts. The live adapter masks that signal before ranking until it qualifies. It preserves original observations and the frozen policy used for historical reports. |
| Explainability | Recommendation labels and displayed scores did not expose the observations or methods behind them. | Show the number of eligible attempts, pace and observed features of a selected prompt. Show the correction rule, actual ranking margin, available edit evidence and context counts. Expose score definitions and technical methods in expandable sections. The evidence counts are descriptive and do not apportion the ranking score. |

Live estimates still use recent median key gaps. They can underestimate accumulated pauses and repairs. The displayed pace target allows some leeway, and the prompt remains open until the user chooses to finish. Practice records with scoring assistance remain separated in history from attempts with no applied change. The interface explains that final metrics use the text that was actually submitted and that full-prompt mistakes include the untyped suffix.

## Architecture and model decisions

1. The browser controls text entry, settings, correction undo, and guest score storage. A consented practice attempt sends its prompt, pre-assistance and final text, counters, and timing events to the local API. Pilot scores stay in the tab until exported.
2. The API computes scores, keeps derived summaries in SQLite, and returns exercise evidence from the same saved history the selector reads. The selector combines pooled starting statistics with recent observations. The capitalization gate runs only in the live selection path.
3. Word suggestions use English word frequency, edit cost, keyboard layout and preceding-word context. Saved personal edits can adjust the ranking. The score gap is a margin and does not estimate the probability that a change is correct.
4. Frozen offline experiments remain reproducible. An ignored optional runtime-prior file can change correction behavior. The clean install uses bundled defaults, and the explanation identifies that condition.

## Evidence and verification

The independent data audit checked checksum manifests, trial order and prompt, donor and profile splits. A new matched comparison on the same 560 synthetic probes established 1.739% final character error with bundled defaults and 1.693% with optional legacy priors. The difference was +0.046 percentage points (95% paired donor interval +0.017 to +0.084). Correction off was 1.958%. These are immediate synthetic outcomes. Earlier adaptive experiments share some donor populations and cannot be aggregated as fully independent replications. [Methods, coverage and reproduction](PRODUCT_EVIDENCE.md)

The controlled capitalization regression reverses the order of equally long lowercase and capitalized prompts. Multiple misses during a single attempt leave no case preference attributable to the dedicated signal. Misses on separate attempts can activate that signal. The check verifies the gate and preserves the old benchmark as a historical comparison. It does not estimate a population benefit.

Chromium checks exercised guest scoring, recorded calibration, reload and persistent progress, recommendation explanations, suggestion acceptance and undo, and profile removal through the browser and API. Motor-control checks exercised the optional Enter setting, held activation, pause and restart, focus, and a narrow viewport. The pilot dry runs used a disposable database and both AB and BA orders. Classroom laptop or phone access, physical assistive devices, screen readers with participants, and actual study outcomes are outside the evidence from these runs.

## Remaining work

- Recruit and consent pilot participants through the approved protocol. Measure interruptions, time, edits, and perceived workload with each participant's usual settings. Compare retention and transfer on fresh, unassisted text in a separate longitudinal design. [Pilot protocol](PILOT.md)
- Check intentional versus accidental hold behavior and keyboard access needs with a broader range of real techniques. A browser repeat event cannot reveal intent. Practice can expose troublesome keys without prescribing how to reach them.
- Evaluate uncertainty-aware pacing before replacing the current estimate. Review shorter or progressively graded prompt pools using user input. Existing simulations support the immediate pacing mechanism but do not establish skill gains or clinically meaningful improvement. [Pacing findings and proposal](REPORT.md#week-6-follow-up)

AdaType is a functioning explainable research prototype with a local pilot path. Its claims about improved motor-impaired users' typing depend on future human evidence.
