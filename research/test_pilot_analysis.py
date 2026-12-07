import csv
from pathlib import Path
import tempfile
import unittest

from pilot_analysis import BLOCKS, FIELDS, PLAN, PROMPTS, analyze, load


def fixture(order, code):
    for block, ids in zip(BLOCKS, PROMPTS):
        for prompt in ids:
            enabled = (order, block) in {("ab", "second"), ("ba", "first")}
            yield (code, order, block, "suggest" if enabled else "off", prompt, PLAN[prompt],
                   "scored", 5000, 36 if enabled else 30, 0 if enabled else .02, 1, 0)


class PilotAnalysisTests(unittest.TestCase):
    def test_counterbalanced_attempts_give_paired_scores_without_identifiers(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = []
            for order, code in (("ab", "P001"), ("ba", "P002")):
                path = Path(folder, code + ".csv")
                with path.open("w", newline="") as stream:
                    csv.writer(stream).writerows([FIELDS, *fixture(order, code)])
                paths.append(path)
            result = analyze(load(paths))
            self.assertEqual(result["effects"]["suggestions_minus_off"]["effective_wpm"], {
                "participants": 2, "mean_difference": 6, "ci95": [6, 6],
            })
            self.assertNotIn("P001", str(result))
            with self.assertRaisesRegex(ValueError, "duplicate participant"):
                load(paths + [paths[0]])

    def test_partial_file_is_counted_and_excluded_from_paired_effects(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "partial.csv")
            with path.open("w", newline="") as stream:
                csv.writer(stream).writerows([FIELDS, next(fixture("ab", "P001"))])
            result = analyze(load([path]))
            self.assertEqual(result["outcomes"], {"scored": 1})
            self.assertEqual(result["effects"]["suggestions_minus_off"]["effective_wpm"]["participants"], 0)


if __name__ == "__main__":
    unittest.main()
