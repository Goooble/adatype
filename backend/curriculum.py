"""Untimed, adaptive practice with an isolated Bayesian learner for each reachable key set."""
from collections import Counter
import json
from random import Random
from uuid import uuid4

from practice import text_evidence


PRIOR_CORRECT = 2
PRIOR_MISSED = 2
MIN_OPPORTUNITIES = 4
READY_RATE = 0.65
EVIDENCE_WINDOW = 24
MODEL = {
    "prior_successes": PRIOR_CORRECT,
    "prior_failures": PRIOR_MISSED,
    "min_key_opportunities": MIN_OPPORTUNITIES,
    "readiness_estimate": READY_RATE,
    "evidence_window": EVIDENCE_WINDOW,
    "evidence_window_unit": "scored_drills_per_key",
}
WORDS = (
    "a an as at am all and ant art arm are ate ask add bad bar bat bed bet bid bit big but by "
    "cab cad can car cat cot cut dad dear deal did dig dog do dot dry ear eat end era egg elf "
    "far fast fat fed fee fell felt fern fit flat fly for fort fun fur gal gap gas gel get glad "
    "had hand hard hat has hear heat held her here hill him hit home hot hug hut ice in ink is it "
    "jam jar jet job jog joy jug just keg kept key kick kid kit lad land last late lay led leg "
    "lend let lid lie light like line lit log lot low mad main map mat me melt men met mile milk "
    "mint mist mix moon mop mud mug nail name nap near neat nest net new no nod note now nut oak "
    "oar odd off oil old on one or ore our out owl own pace page pain pan park part past pat paw "
    "pea pear pen pet pie pin pit plan play plum pond pool pop port pot pour pull pump pun put "
    "quay quiz rag rail rain ran rat raw ray read red rent rest rid ride ring rip road roar rob "
    "rod roll root rope rose row rub rug run rush rust rye sad safe sag sail salt sand sat saw say "
    "sea seed sell sent set shed shell ship shot shut shy side silk sill sin sing sip sir sit six "
    "skin sky slab slam sled slim slip slot slow snap snow soap sock soft soil sold sole song soon "
    "sore sort spin spot star stay step stir stop such suit sun swam swan tail take tale tall tame "
    "tan tap tar tea teak team tear teen tell ten tent test text that the then thin tie tile till "
    "tin tip to toe told tone too took tool top tore torn toss town toy trap tray trim trip trod "
    "trot true tube tune turf turn twin two undo unit up us use van vat veil vein vent very vest "
    "via vice view vine wad wag wait wake walk wall wand want ward warm was wash way weak wear "
    "web wed weed week well went were west wet what when whip who why wick wide wig wild will wind "
    "wine wing wipe wire wise wish with woe woke wolf wood word wore work worn wow wrap wren yard "
    "yarn yawn year yell yes yet yoke you zeal zero zip zone"
).split()


def learner(keys, evidence):
    rows = []
    for key in keys:
        opportunities, correct = evidence.get(key, (0, 0))
        estimate = (PRIOR_CORRECT + correct) / (PRIOR_CORRECT + PRIOR_MISSED + opportunities)
        rows.append({"key": key, "opportunities": opportunities, "correct": correct, "estimate": estimate})
    return rows


def score_lesson(prompt, text):
    """Score only attempted positions for the learner and retain the planned denominator."""
    target = "".join(prompt.split())
    observed, misses = text_evidence(target, "".join(text.lower().split()))
    evidence = {
        key: [count, count - misses[key]]
        for key, count in observed.items()
        if len(key) == 1 and key in prompt
    }
    return {
        "attempted": sum(count for count, _ in evidence.values()),
        "correct": sum(count for _, count in evidence.values()),
        "target_characters": sum(key != " " for key in prompt),
    }, evidence


def practice_prompt(keys, evidence, nonce, attempt_index=0, skip_focus=None):
    rows = learner(keys, evidence)
    unready = [row for row in rows if row["opportunities"] < MIN_OPPORTUNITIES or row["estimate"] < READY_RATE]
    rng = Random(f"ada-practice:{keys}:{nonce}")
    ready = [row for row in rows if row not in unready]
    combine = len(ready) >= 2 and (not unready or attempt_index % 2 == 1)
    if not combine:
        options = unready or rows
        if len(options) > 1 and skip_focus:
            options = [row for row in options if row["key"] != skip_focus]
        sparse = [row for row in options if row["opportunities"] < MIN_OPPORTUNITIES]
        if sparse:
            focus = min(sparse, key=lambda row: (row["opportunities"], row["estimate"], row["key"]))
        else:
            focus = min(options, key=lambda row: (row["estimate"], row["opportunities"], row["key"]))
        key = focus["key"]
        why = ("one of the least-observed available keys" if sparse
               else "the available key with the lowest estimated accuracy")
        if len(keys) == 1:
            why = "your chosen key"
        reason = (f"{key.upper()} is {why}. The model recorded {focus['correct']} correct across "
                  f"{focus['opportunities']} attempted positions and estimates {focus['estimate']:.0%} accuracy. "
                  f"Combinations become available once two keys each have {MIN_OPPORTUNITIES} attempted positions "
                  f"and at least a {READY_RATE:.0%} estimate.")
        return " ".join([key * 2] * 3), "locate", key, reason

    focus = min(ready, key=lambda row: (row["estimate"], row["opportunities"], row["key"]))
    key = focus["key"]
    allowed = {row["key"] for row in ready}
    words = [word for word in WORDS if 2 <= len(word) <= 4 and key in word and set(word) <= allowed]
    if len(words) > 1:
        prompt = " ".join(rng.sample(words, min(3, len(words))))
    else:
        others = sorted(allowed - {key})
        prompt = " ".join(key + rng.choice(others) + key for _ in range(3))
    reason = (f"{len(ready)} of {len(keys)} chosen keys meet the combination threshold. "
              f"{key.upper()} has the lowest estimated accuracy among these available keys "
              f"({focus['estimate']:.0%}, {focus['correct']} correct across "
              f"{focus['opportunities']} attempted positions). Ties favor fewer observations, then alphabetic order. "
              + ("Key-finding drills still alternate for the other keys." if unready else ""))
    return prompt, "combine", key, reason


def probe_prompt(keys, nonce, issued):
    # Keep key mix and length constant for a given track while holding sequences out of practice.
    repeats = max(1, (12 + len(keys) - 1) // len(keys))
    original = list(keys * repeats)
    rng = Random(f"ada-probe:{keys}:{nonce}")
    for _ in range(4096):
        letters = original.copy()
        rng.shuffle(letters)
        text = " ".join("".join(letters[start:start + 3]) for start in range(0, len(letters), 3))
        if text not in issued:
            return text
    raise ValueError("This key set has run out of fresh probe sequences")


def merge_evidence(entries):
    opportunities, correct = Counter(), Counter()
    for entry in entries:
        for key, (total, hits) in entry.items():
            opportunities[key] += total
            correct[key] += hits
    return {key: [total, correct[key]] for key, total in opportunities.items()}


def saved_evidence(connection, profile, keys):
    rows = connection.execute(
        "SELECT evidence FROM curriculum_lessons WHERE profile_id = ? AND keys = ? "
        "AND mode = 'practice' AND evidence IS NOT NULL ORDER BY rowid DESC", (profile, keys),
    )
    included = Counter()
    recent = []
    for row in rows:
        entry = {key: counts for key, counts in json.loads(row["evidence"]).items()
                 if included[key] < EVIDENCE_WINDOW}
        recent.append(entry)
        included.update(entry.keys())
        if all(included[key] == EVIDENCE_WINDOW for key in keys):
            break
    return merge_evidence(recent)


def curriculum_state(connection, profile):
    track = connection.execute(
        "SELECT keys, active_lesson_id FROM curriculum_state WHERE profile_id = ?", (profile,)
    ).fetchone()
    keys = track["keys"] if track else ""
    evidence = saved_evidence(connection, profile, keys)
    key_evidence = learner(keys, evidence)
    attempts = connection.execute(
        "SELECT count(*) FROM curriculum_lessons WHERE profile_id = ? AND keys = ? "
        "AND mode = 'practice' AND evidence IS NOT NULL", (profile, keys)
    ).fetchone()[0]
    probes = connection.execute(
        "SELECT count(*) FROM curriculum_lessons WHERE profile_id = ? AND keys = ? "
        "AND mode = 'probe' AND evidence IS NOT NULL", (profile, keys)
    ).fetchone()[0]
    probe_rows = connection.execute(
        "SELECT result FROM curriculum_lessons WHERE profile_id = ? AND keys = ? "
        "AND mode = 'probe' AND evidence IS NOT NULL ORDER BY rowid DESC LIMIT 20", (profile, keys)
    ).fetchall()
    lesson = None
    if track and track["active_lesson_id"]:
        found = connection.execute(
            "SELECT id, prompt AS text, mode, stage, focus, reason FROM curriculum_lessons "
            "WHERE id = ? AND profile_id = ? AND result IS NULL", (track["active_lesson_id"], profile)
        ).fetchone()
        if found:
            lesson = dict(found)
    estimate = (sum(row["estimate"] for row in key_evidence) / len(key_evidence)) if evidence else None
    return {"keys": keys, "attempts": attempts, "probes": probes, "estimate": estimate,
            "key_evidence": key_evidence, "lesson": lesson, "model": MODEL,
            "probe_history": [json.loads(row["result"]) for row in reversed(probe_rows)]}


def request_lesson(connection, profile, keys, mode):
    pending = connection.execute(
        "SELECT id FROM curriculum_lessons WHERE profile_id = ? AND keys = ? AND mode = ? AND result IS NULL",
        (profile, keys, mode),
    ).fetchone()
    if pending:
        lesson_id = pending["id"]
    else:
        lesson_id = str(uuid4())
        if mode == "practice":
            evidence = saved_evidence(connection, profile, keys)
            previous = connection.execute(
                "SELECT focus, result FROM curriculum_lessons WHERE profile_id = ? AND keys = ? "
                "AND mode = 'practice' AND result IS NOT NULL ORDER BY rowid DESC", (profile, keys),
            ).fetchall()
            skip_focus = previous[0]["focus"] if previous and json.loads(previous[0]["result"])["skipped"] else None
            prompt, stage, focus, reason = practice_prompt(keys, evidence, lesson_id, len(previous), skip_focus)
        else:
            issued = {row["prompt"] for row in connection.execute(
                "SELECT prompt FROM curriculum_lessons WHERE profile_id = ? AND keys = ? AND mode = 'probe'",
                (profile, keys),
            )}
            prompt = probe_prompt(keys, lesson_id, issued)
            stage, focus = "transfer", ""
            reason = ("This check uses a fresh sequence with the same mix of reachable keys as your prior checks. "
                      "Its score is separate from the practice model.")
        connection.execute(
            "INSERT INTO curriculum_lessons (id, profile_id, keys, mode, stage, focus, reason, prompt) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (lesson_id, profile, keys, mode, stage, focus, reason, prompt),
        )
    connection.execute(
        "INSERT INTO curriculum_state (profile_id, keys, active_lesson_id) VALUES (?, ?, ?) "
        "ON CONFLICT(profile_id) DO UPDATE SET keys = excluded.keys, active_lesson_id = excluded.active_lesson_id",
        (profile, keys, lesson_id),
    )
    return curriculum_state(connection, profile)


def record_lesson(connection, profile, lesson_id, text, skipped):
    lesson = connection.execute(
        "SELECT prompt, mode, result FROM curriculum_lessons WHERE id = ? AND profile_id = ?", (lesson_id, profile),
    ).fetchone()
    if not lesson:
        return None
    if lesson["result"]:
        return {"state": curriculum_state(connection, profile), "result": json.loads(lesson["result"])}
    score, evidence = score_lesson(lesson["prompt"], "" if skipped else text)
    score.update(skipped=skipped, mode=lesson["mode"])
    analysis = None
    if not skipped and evidence:
        # Probe rows are counted in probe history but never read by saved_evidence.
        analysis = json.dumps(evidence if lesson["mode"] == "practice" else {})
    connection.execute(
        "UPDATE curriculum_lessons SET result = ?, evidence = ? WHERE id = ?",
        (json.dumps(score), analysis, lesson_id),
    )
    connection.execute(
        "UPDATE curriculum_state SET active_lesson_id = NULL WHERE profile_id = ? AND active_lesson_id = ?",
        (profile, lesson_id),
    )
    return {"state": curriculum_state(connection, profile), "result": score}
