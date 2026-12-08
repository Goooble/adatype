import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from motor_v2_data import (align, canonical_prompt, fingerprint, load, mark_chronology,
                           PROMPT_SALT, replay, stroke_rows, timing_blocks, verify_partitions)


def press(*keys):
    return stroke_rows([(key, index * 160, index * 160 + 50, index)
                        for index, key in enumerate(keys)])


class MotorV2DataTests(unittest.TestCase):
    def test_alignment_abstains_on_repeat_position_and_distinguishes_edit_types(self):
        duplicate = align('letter', 'lettter')
        self.assertFalse(duplicate['unique'])
        self.assertEqual(duplicate['operations'][0]['kind'], 'duplicate')
        for expected, typed, label in (('cat', 'cta', 'transposition'),
                                       ('cat', 'ca', 'deletion'),
                                       ('cat', 'coat', 'insertion'),
                                       ('cat', 'vat', 'substitution'),
                                       ('Cat', 'cat', 'capitalization')):
            with self.subTest(label=label):
                scored = align(expected, typed, case_sensitive=True)
                self.assertTrue(scored['unique'])
                self.assertEqual(scored['distance'], 1)
                self.assertEqual(scored['operations'][0]['kind'], label)

    def test_backspace_replay_separates_observed_repeat_proxy_from_final_text(self):
        observed = replay('Sheep walk.', 'Sheep walk.',
                          press('Shift', *'sheeep', 'Backspace', 'Backspace', *'p walk.'))
        self.assertEqual(observed['status'], 'verified')
        self.assertEqual(observed['backspace_count'], 2)
        self.assertEqual(observed['replayed_text'], 'sheep walk.')
        self.assertNotIn('repeat', observed['repairs'][0]['kind'] if observed['repairs'] else '')

        anchored = replay('cat', 'cat', press('c', 'a', 'a', 'Backspace', 't'))
        self.assertEqual(anchored['first_text'], 'caat')
        self.assertEqual(anchored['repairs'][0]['kind'], 'duplicate')
        self.assertEqual(anchored['repeat_labels'][0]['label'], 'accidental')
        self.assertEqual(anchored['repeat_labels'][0]['provenance'], 'accidental_candidate')
        self.assertEqual(anchored['repeat_labels'][0]['gap_ms'], 110)

    def test_only_paired_and_matched_glyphs_are_intentional_repeat_proxies(self):
        first = replay('letter', 'letter', press(*'letter'))
        self.assertEqual([row['label'] for row in first['repeat_labels']], ['intentional'])
        self.assertEqual(first['repeat_labels'][0]['gap_ms'], 110)
        editable = replay('letter', 'letter', press('ArrowLeft', *'letter'))
        self.assertEqual(editable['status'], 'unsupported')
        self.assertEqual(editable['repeat_labels'], [])
        mismatch = replay('letter', 'letter', press(*'lett'))
        self.assertEqual(mismatch['status'], 'mismatch')

    def test_single_pop_does_not_give_an_oracle_substitution(self):
        result = replay('cat', 'cat', press('c', 's', 'Backspace', 'a', 't'))
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['repairs'][0]['kind'], 'ambiguous')
        self.assertIsNone(result['first_text'])

    def test_timing_blocks_break_at_control_and_use_current_hold(self):
        strokes = press(*'abcdefghijk', 'Backspace', *'abcdefghijkl')
        strokes[1]['up'] += 13
        blocks = timing_blocks({'strokes': strokes})
        self.assertEqual(list(map(len, blocks)), [10, 11])
        self.assertEqual(blocks[0][0], [63, 160])

    def test_historical_order_flags_ties_and_missing_starts(self):
        attempts = [
            {'person': 'person', 'attempt': 'second-tied', 'started_ms': 10, 'last_down_ms': 15},
            {'person': 'person', 'attempt': 'missing', 'started_ms': None, 'last_down_ms': None},
            {'person': 'person', 'attempt': 'earlier-tied', 'started_ms': 10, 'last_down_ms': 12},
            {'person': 'person', 'attempt': 'unique', 'started_ms': 30, 'last_down_ms': 35},
            {'person': 'other', 'attempt': 'first', 'started_ms': 10, 'last_down_ms': 15},
        ]
        mark_chronology(attempts)
        summaries = {row['attempt']: (row['chronology_index'], row['chronology_ambiguous'])
                     for row in attempts}
        self.assertEqual(summaries, {'earlier-tied': (0, True), 'second-tied': (1, True),
                                     'unique': (2, False), 'missing': (3, True),
                                     'first': (0, False)})

    def test_composite_response_ids_and_participant_prompt_partitions(self):
        prompts = ['Alpha', 'Bravo', 'Charlie', 'Delta', 'Echo']
        reserved = set(sorted(prompts, key=lambda value: fingerprint(PROMPT_SALT + canonical_prompt(value)))[:3])
        with TemporaryDirectory() as directory:
            data, folds = (Path(directory) / item for item in ('data.csv', 'folds.csv'))
            folds.write_text('Participant_ID,Sentence_ID,fold\n1,1,0\n2,1,3\n3,1,4\n')
            with data.open('w', newline='') as stream:
                writer = csv.writer(stream)
                writer.writerow(('key', 'response_id', 'response_content', 'participant_id',
                                 'sentence_id', 'sentence_content', 'diagnosis', 'keydown', 'keyup'))
                for person in (1, 2, 3, 4):
                    for ordinal, prompt in enumerate(prompts):
                        for index, glyph in enumerate(prompt.lower()):
                            writer.writerow((glyph, ordinal, prompt, person, ordinal + 1,
                                             prompt, int(person % 2 == 0), index * 160, index * 160 + 50))
            records = load(data, folds)
        self.assertEqual(len(records), 20)
        self.assertTrue(all(row['status'] == 'verified' for row in records))
        self.assertEqual({row['target'] for row in records if row['split'] == 'test_unseen'}, reserved)
        self.assertFalse({row['target'] for row in records if row['split'] in {'fit', 'dev'}} & reserved)
        self.assertEqual(len({row['person'] for row in records}), 4)
        self.assertTrue(all('code' not in event and 'repeat' not in event
                            for row in records for event in row['events']))
        fit = next(row for row in records if row['split'] == 'fit')
        test = next(row for row in records if row['split'] == 'test_familiar')
        with self.assertRaisesRegex(ValueError, 'Participant leakage'):
            verify_partitions([fit, {**test, 'person': fit['person']}])


if __name__ == '__main__':
    unittest.main()
