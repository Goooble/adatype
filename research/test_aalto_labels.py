import unittest

from aalto_labels import final_observations, final_positions
from audit_aalto import replay


class FinalLabelsTests(unittest.TestCase):
    def test_insertions_omissions_and_swaps_label_intended_positions(self):
        for target, text, count in (("cat", "ct", 1), ("book", "boook", 1),
                                    ("ab", "ba", 2), ("book", "book", 0)):
            with self.subTest(target=target, text=text):
                positions = final_positions(target, text)
                self.assertEqual("".join(item["key"] for item in positions), target)
                self.assertEqual(sum(item["error"] for item in positions), count)

    def test_backspace_replay_preserves_remaining_key_timestamps(self):
        events = [("a", 10, 30), ("x", 100, 115), ("BKSP", 200, 210), ("b", 280, 330)]
        surviving, removed = replay(events)
        self.assertEqual(surviving, [events[0], events[-1]])
        self.assertEqual(removed, [(1, "x")])
        labels = list(final_observations({"target": "ab", "typed": "ab"},
                                         {"events": events, "surviving_events": surviving}))
        self.assertEqual([item["error"] for item in labels], [False, False])
        self.assertEqual([item["hold"] for item in labels], [20, 50])
        self.assertIsNone(labels[-1]["latency"])

    def test_replay_rejects_unsupported_cursor_controls(self):
        surviving, _ = replay([("a", 10, 30), ("ARW_LEFT", 100, 115)])
        self.assertIsNone(surviving)
