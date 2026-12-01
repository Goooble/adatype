import unittest

from difficulty import EXTENDED_FEATURE_NAMES, features


class DifficultyTests(unittest.TestCase):
    def test_held_out_outcomes_do_not_update_calibration_features(self):
        def trial(error, hold, latency):
            return [{"key": "b", "previous": "a", "error": error, "hold": hold, "latency": latency}]

        rows = [("profile", item) for item in (trial(False, 80, 150), trial(True, 100, 250),
                                                trial(True, 500, 600), trial(False, 50, 100))]
        first, second = features(rows, calibration_trials=2, extended=True)
        self.assertEqual(first[0], second[0])
        self.assertEqual(len(first[0]), len(EXTENDED_FEATURE_NAMES))
        self.assertEqual(first[0][-2:], [0.09, 0.05])
        self.assertEqual((first[1], second[1]), (1, 0))
        uncapped = features(rows)
        self.assertNotEqual(uncapped[-2][0], uncapped[-1][0])
