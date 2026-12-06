"""Exercise Botan's damaged-key control through the shared experiment grader."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import botan_expanded_keys as botan
import key_handling as runner


class BotanDamagedKeyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.algorithm = botan.ENCAP_DECAP[0]
        self.experiment = runner.Experiment(
            instance='test', repo='randombit/botan', image='', patch=Path('unused'),
            injections={}, algorithms=(self.algorithm,), enabled=botan.enabled,
            controls={'damaged_key': (self.algorithm,)}, check=botan.check)
        prompt = {'testGroups': [
            {'tgId': 1, 'function': 'decapsulation', 'keyFormat': 'expanded',
             'tests': [{'tcId': 1}, {'tcId': 2}]},
            {'tgId': 2, 'function': 'decapsulationKeyCheck',
             'tests': [{'tcId': 3}]}]}
        expected = {'testGroups': [
            {'tgId': 1, 'tests': [{'tcId': 1, 'k': 'ab' * 32},
                                  {'tcId': 2, 'k': 'cd' * 32}]},
            {'tgId': 2, 'tests': [{'tcId': 3, 'testPassed': True}]}]}
        loader = patch.object(runner.vectors, 'load', return_value=SimpleNamespace(
            prompt=prompt, expected_results=expected))
        loader.start()
        self.addCleanup(loader.stop)

    def grade(self, first):
        response = {'testGroups': [
            {'tgId': 1, 'tests': [dict(first, tcId=1),
                                  {'tcId': 2, 'k': 'ef' * 32}]},
            {'tgId': 2, 'tests': [{'tcId': 3, 'testPassed': True}]}]}
        (self.root / f'damaged_key.{self.algorithm}.json').write_text(json.dumps(response))
        return runner._grade_controls(self.experiment, self.root)

    def assert_rejected(self, answer):
        counts, failures = self.grade(answer)
        self.assertEqual({'total': 2, 'passed': 1}, counts['damaged_key_encapDecap'])
        self.assertEqual(1, len(failures))
        self.assertEqual(1, failures[0]['tcId'])

    def test_missing_shared_key_cannot_pass(self):
        self.assert_rejected({})

    def test_malformed_shared_keys_cannot_pass(self):
        for value in ('', None, False, 7, [], {}, '00', 'aa' * 31, 'aa' * 33,
                      'gg' * 32, 'ab' * 31 + '  ', 'ab' * 31 + '\n\t'):
            with self.subTest(value=value):
                self.assert_rejected({'k': value})

    def test_unchanged_key_cannot_pass_even_with_different_hex_case(self):
        for value in ('ab' * 32, 'AB' * 32):
            with self.subTest(value=value):
                self.assert_rejected({'k': value})

    def test_changed_full_length_hex_key_passes(self):
        for value in ('ef' * 32, 'EF' * 32):
            with self.subTest(value=value):
                counts, failures = self.grade({'k': value})
                self.assertEqual({'total': 2, 'passed': 2},
                                 counts['damaged_key_encapDecap'])
                self.assertEqual([], failures)


if __name__ == '__main__':
    unittest.main()
