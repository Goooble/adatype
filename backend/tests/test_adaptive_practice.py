import unittest
from uuid import uuid4

from adaptive_practice import (
    cholesky, choose, evidence_and_reward, feature_summary, forward_solve, infer, measure, new_model,
    read_trace, reward_for, score, update,
)
from practice_words import OFFLINE_PROMPTS, VOCABULARY_SIZE, WordPool, vocabulary


class Trace:
    """Build the same down, edit, up event stream the trainer submits."""

    def __init__(self):
        self.events = []
        self.text = ""
        self.time = 0

    def event(self, kind, key, **values):
        self.events.append({"kind": kind, "key": key, "ms": self.time, **values})

    def edit(self, kind, start, removed, inserted):
        self.text = self.text[:start] + inserted + self.text[start + len(removed):]
        self.event("edit", kind, edit={"start": start, "removed": removed, "inserted": inserted,
                                       "after": self.text})

    def stroke(self, key, *, hold=40, suppressed=False, bounced=False):
        code = "Space" if key == " " else "Key" + key.upper()
        self.event("down", key, code=code, eligible=True, at_end=True,
                   decision="bounce" if bounced else "accepted")
        if not bounced:
            self.edit("insertText", len(self.text), "", key)
        if suppressed:
            self.time += hold / 2
            self.event("down", key, code=code, eligible=True, at_end=True, repeat=True, decision="held")
            self.time -= hold / 2
        self.time += hold
        self.event("up", key, code=code)
        self.time += 70
        return self

    def type(self, text):
        for key in text:
            self.stroke(key)
        return self

    def backspace(self):
        self.event("boundary", "key-context")
        self.edit("deleteContentBackward", len(self.text) - 1, self.text[-1], "")
        self.time += 70

    def payload(self):
        return {"version": 1, "session_id": str(uuid4()), "events": self.events, "truncated": False}


class EvidenceTests(unittest.TestCase):
    def test_feature_summary_uses_only_recent_live_evidence(self):
        wrong, _ = evidence_and_reward("cat", Trace().type("cot").payload(), None, "manual")
        extra, _ = evidence_and_reward("cat", Trace().type("caxt").payload(), None, "manual")
        correct, _ = evidence_and_reward("cat", Trace().type("cat").payload(), None, "manual")
        summary = feature_summary([
            {"timing_method": "simulated", "adaptive_evidence": wrong},
            {"timing_method": "first_input"},
            {"adaptive_evidence": wrong},
            {"adaptive_evidence": extra},
            {"adaptive_evidence": correct},
        ])
        self.assertEqual(summary["attempts"], 3)
        letters = {key["letter"]: key for key in summary["keys"]}
        self.assertEqual((letters["a"]["errors"], letters["a"]["attempted"]), (1, 3))
        self.assertEqual(letters["a"]["hold"], {"samples": 2, "median_ms": 40})
        self.assertEqual(letters["z"]["hold"], {"samples": 0, "median_ms": None})
        transitions = {row["pair"]: row["gap"] for row in summary["transitions"]}
        self.assertEqual(transitions["at"], {"samples": 1, "median_ms": 110})
        self.assertEqual(summary["insertions"], [{"pair": "at", "letter": "x", "count": 1, "opportunities": 2}])
        many = feature_summary([{"adaptive_evidence": correct}] * (summary["attempt_limit"] + 1))
        self.assertEqual(many["attempts"], summary["attempt_limit"])

    def test_autocorrected_and_directly_repaired_substitutions(self):
        trace = Trace().type("cot")
        trace.edit("correction", 0, "cot", "cat")
        features = measure("cat", read_trace(trace.payload()))
        self.assertEqual(features["errors"]["error:a"], 1)
        trace = Trace().type("co")
        trace.backspace()
        trace.type("at")
        features = measure("cat", read_trace(trace.payload()))
        self.assertEqual(features["errors"]["error:a"], 1)
        self.assertEqual(features["distance"], 1)
        partial = measure("cat beyond", read_trace(trace.payload()), prefix=True)
        self.assertEqual({key: n for key, n in partial["n"].items() if key.startswith("error:")},
                         {"error:c": 1, "error:a": 1, "error:t": 1})

    def test_insertion_context_and_repeat_opportunities(self):
        trace = Trace().type("caxt cat")
        features = measure("cat cat", read_trace(trace.payload()))
        self.assertEqual(features["contexts"]["at"], 2)
        self.assertEqual(features["errors"]["insert:x:at"], 1)
        self.assertFalse(any(key.startswith("error:") for key in features["errors"]))
        trace = Trace().type("caxt")
        trace.backspace()
        trace.backspace()
        trace.stroke("t")
        features = measure("cat", read_trace(trace.payload()))
        self.assertEqual(features["errors"], {"insert:x:at": 1})
        self.assertEqual(features["distance"], 1)
        trace = Trace().type("bal").stroke("l", bounced=True).type("d ball")
        features = measure("bald ball", read_trace(trace.payload()))
        self.assertEqual(features["n"]["repeat:l"], 1)
        self.assertEqual(features["errors"], {"repeat:l": 1})
        trace = Trace().type("ba").stroke("l", hold=250, suppressed=True).type("d ball")
        features = measure("bald ball", read_trace(trace.payload()))
        self.assertEqual(features["errors"], {"repeat:l": 1})
        self.assertEqual(features["distance"], 1)

    def test_timing_rollover_and_boundary(self):
        events = [
            {"kind": "down", "code": "KeyA", "key": "a", "ms": 0, "eligible": True, "at_end": True,
             "decision": "accepted"},
            {"kind": "edit", "key": "insertText", "ms": 0,
             "edit": {"start": 0, "removed": "", "inserted": "a", "after": "a"}},
            {"kind": "down", "code": "KeyB", "key": "b", "ms": 40, "eligible": True, "at_end": True,
             "decision": "accepted"},
            {"kind": "edit", "key": "insertText", "ms": 40,
             "edit": {"start": 1, "removed": "", "inserted": "b", "after": "ab"}},
            {"kind": "up", "code": "KeyA", "key": "A", "ms": 80},
            {"kind": "boundary", "key": "pause", "ms": 100},
            {"kind": "up", "code": "KeyB", "key": "b", "ms": 120},
        ]
        trace = read_trace({"events": events, "truncated": False})
        self.assertEqual(measure("ab", trace)["samples"], {"hold:a": [80], "gap:ab": [40]})
        self.assertIsNone(read_trace({"events": events, "truncated": True}))
        events[4] = {"kind": "boundary", "key": "composition", "ms": 80}
        self.assertIsNone(read_trace({"events": events, "truncated": False}))

    def test_inter_key_intervals_use_the_published_five_second_cutoff(self):
        for interval in (5, 5000, 5001):
            with self.subTest(interval=interval):
                trace = Trace().stroke("a")
                trace.time = interval
                # The first release can follow the next press during rollover.
                if trace.events[-1]["ms"] > interval:
                    trace.events.pop()
                trace.stroke("b")
                measured = measure("ab", read_trace(trace.payload()))
                self.assertEqual(measured["samples"].get("gap:ab"), [interval] if interval <= 5000 else None)

    def test_only_matched_probe_blocks_contribute_reward(self):
        target = "cat cat ample practice cat cat"
        issued = {"target": "error:a", "spans": [[0, 7], [23, 30]]}
        trace = Trace().type("cot cot utterly changed cat cat")
        evidence, reward = evidence_and_reward(target, trace.payload(), issued, "automatic")
        self.assertGreater(evidence["errors"]["error:a"], 0)
        self.assertGreater(reward["value"], .85)
        for text in ("cot cot ample practice cat", "cot cot ample practice"):
            _, reward = evidence_and_reward(target, Trace().type(text).payload(), issued, "manual")
            self.assertIsNone(reward)
        trace = Trace().type("cot cot ")
        trace.edit("correction", 0, "cot", "cat")
        trace.type("ample practice cat cat")
        evidence, reward = evidence_and_reward(target, trace.payload(), issued, "automatic")
        self.assertIsNotNone(evidence)
        self.assertIsNone(reward)
        trace = Trace().type("cot")
        trace.event("boundary", "pause")
        trace.type(" cot ample practice cat cat")
        self.assertIsNone(evidence_and_reward(target, trace.payload(), issued, "automatic")[1])
        self.assertAlmostEqual(reward_for("error:a", (.25, 1, 10), (0, .95, 30))["value"], .6)


class SelectionTests(unittest.TestCase):
    def test_count_gates_and_held_keys_require_repeat_evidence(self):
        evidence = {"n": {"error:a": 20, "error:b": 80, "repeat:a": 20, "repeat:b": 80},
                    "errors": {"error:a": 5, "repeat:a": 5}, "contexts": {},
                    "samples": {"gap:ab": [220] * 8, "gap:bc": [100] * 20,
                                "hold:a": [300] * 8, "hold:b": [60] * 20, "hold:c": [250] * 8}}
        weaknesses, pace = infer([evidence])
        self.assertEqual(pace, 100)
        self.assertEqual({item.target for item in weaknesses}, {"error:a", "repeat:a", "hold:a", "gap:ab"})
        evidence["errors"].clear()
        self.assertEqual([item.target for item in infer([evidence])[0]], ["gap:ab"])

    def test_explanations_match_selected_prompt_and_recorded_evidence(self):
        timing = {"n": {}, "errors": {}, "contexts": {"th": 8, "he": 15},
                  "samples": {"gap:th": [200] * 8, "gap:he": [100] * 15}, "version": 1}
        history = [{"adaptive_evidence": timing}]
        sample_prompt = choose([], new_model(), demo_evidence=[timing])
        self.assertEqual(sample_prompt["explanation"]["source"], "demo")
        prompt = choose(history, new_model(), demo_evidence=[timing])
        explanation = prompt["explanation"]
        self.assertNotIn("source", explanation)
        self.assertEqual((explanation["feature"], explanation["focus"]), ("gap", "th"))
        self.assertEqual(explanation["observation"], {"count": 8, "median_ms": 200, "typical_ms": 100})
        self.assertEqual(explanation["matching_words"], sum("th" in word for word in prompt["practice_words"]))
        self.assertEqual(explanation["highlights"], [
            [start, start + 2] for start in range(len(prompt["text"])) if prompt["text"].startswith("th", start)
        ])
        self.assertEqual(choose(history, new_model(), avoid="t")["explanation"]["kind"], "constraints")

        repeats = {"n": {"repeat:l": 12}, "errors": {"repeat:l": 4},
                   "contexts": {}, "samples": {}, "version": 1}
        repeats["n"]["repeat:a"] = 30
        prompt = choose([{"adaptive_evidence": repeats}], new_model())
        explanation = prompt["explanation"]
        self.assertEqual((explanation["feature"], explanation["focus"]), ("repeat", "l"))
        self.assertEqual(explanation["observation"], {"count": 12, "errors": 4})
        self.assertTrue(explanation["highlights"])
        for start, end in explanation["highlights"]:
            self.assertEqual(prompt["text"][start:end], "l")
            self.assertNotEqual(prompt["text"][start - 1:start], "l")
            self.assertNotEqual(prompt["text"][end:end + 1], "l")

    def test_word_assembly_and_cold_start(self):
        words, _ = vocabulary()
        self.assertEqual(len(words), VOCABULARY_SIZE)
        self.assertEqual(len(set(words)), VOCABULARY_SIZE)
        previous = []
        for prompt in OFFLINE_PROMPTS.values():
            self.assertEqual(WordPool("", previous).general()["text"], prompt)
            previous.extend(prompt.split())
        pool = WordPool("z", ())
        for intensity in (30, 50, 70):
            prompt = pool.targeted("gap:th", intensity)
            self.assertEqual(prompt, pool.targeted("gap:th", intensity))
            self.assertEqual(sum("th" in word for word in prompt["practice_words"]), intensity // 10)
            self.assertNotIn("z", prompt["text"])
            spans = prompt["spans"]
            self.assertEqual(prompt["text"][slice(*spans[0])], prompt["text"][slice(*spans[1])])
        initial = choose([], new_model())
        following = choose([], new_model(), skipped=initial["text"])
        self.assertEqual(initial["reason"], "Calibration")
        self.assertEqual(initial["explanation"], {"kind": "calibration"})
        self.assertFalse(set(initial["text"].split()) & set(following["text"].split()))
        self.assertIsNone(WordPool("abcdefghijklmnopqrstuvwxyz", ()).general())
        self.assertIsNone(WordPool("t", ()).targeted("gap:th", 50))

    def test_shared_model_prefers_an_improving_action(self):
        model = new_model()
        first = [1, .5, .5, 0, 0, .5, 1, 0, 0, 0, 0]
        second = [1, .5, .5, 0, 0, .5, 0, 1, 0, 0, 0]
        lower = cholesky(model["A"])
        projected = forward_solve(lower, model["b"])
        self.assertEqual(score(lower, projected, first), score(lower, projected, second))
        update(model, second, .8)
        lower = cholesky(model["A"])
        projected = forward_solve(lower, model["b"])
        self.assertGreater(score(lower, projected, second), score(lower, projected, first))
