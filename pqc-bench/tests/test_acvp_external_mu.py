"""Regression checks for the experimental external-mu controls, without Docker."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import external_mu as runner

SIGGEN = 'ML-DSA-sigGen-FIPS204'
SIGVER = 'ML-DSA-sigVer-FIPS204'


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.experiment = SimpleNamespace(controlled=(SIGGEN, SIGVER))
        self.prompt = {'testGroups': [
            {'tgId': 1, 'externalMu': False, 'tests': [{'tcId': 1}]},
            {'tgId': 2, 'externalMu': True, 'tests': [
                {'tcId': 20, 'mu': 'ab' * 64}, {'tcId': 21, 'mu': 'cd' * 64}]}]}
        self.expected = {
            SIGGEN: {'testGroups': [
                {'tgId': 1, 'tests': [{'tcId': 1, 'signature': 'aabb'}]},
                {'tgId': 2, 'tests': [
                    {'tcId': 20, 'signature': '0011'},
                    {'tcId': 21, 'signature': '2233'}]}]},
            SIGVER: {'testGroups': [
                {'tgId': 1, 'tests': [{'tcId': 1, 'testPassed': True}]},
                {'tgId': 2, 'tests': [
                    {'tcId': 20, 'testPassed': True},
                    {'tcId': 21, 'testPassed': False}]}]}}
        loader = patch.object(runner.vectors, 'load', side_effect=lambda algorithm:
                              SimpleNamespace(prompt=self.prompt,
                                              expected_results=self.expected[algorithm]))
        loader.start()
        self.addCleanup(loader.stop)
        self.reset_responses()

    def reset_responses(self):
        for algorithm in self.experiment.controlled:
            for control in runner.CONTROLS:
                tests = [{'tcId': 20}, {'tcId': 21}]
                for test in tests:
                    if algorithm == SIGGEN:
                        test['signature'] = 'abcd' if control == 'changed_mu' else ''
                    else:
                        test['testPassed'] = False
                self.write(algorithm, control, {'testGroups': [{'tgId': 2, 'tests': tests}]})

    def path(self, algorithm, control):
        return self.root / f'{control}.{algorithm}.json'

    def write(self, algorithm, control, document):
        self.path(algorithm, control).write_text(json.dumps(document))

    def alter(self, algorithm, control, change):
        document = json.loads(self.path(algorithm, control).read_text())
        change(document['testGroups'][0]['tests'])
        self.write(algorithm, control, document)

    def grade(self):
        return runner._grade_controls(self.experiment, self.root)

    def test_complete_controls_pass_and_non_external_groups_are_not_required(self):
        counts, failures = self.grade()
        self.assertEqual([], failures)
        self.assertEqual({'total': 2, 'passed': 2}, counts['changed_mu_sigGen'])
        self.assertEqual({'total': 1, 'passed': 1}, counts['changed_mu_sigVer'])
        for control in ('short_mu', 'empty_mu'):
            for mode in ('sigGen', 'sigVer'):
                self.assertEqual({'total': 2, 'passed': 2}, counts[f'{control}_{mode}'])

    def test_missing_answers_cannot_reduce_the_denominator(self):
        for control in runner.CONTROLS:
            for algorithm in self.experiment.controlled:
                with self.subTest(control=control, algorithm=algorithm):
                    self.reset_responses()
                    # In sigVer this removes an originally invalid signature:
                    # it still needs an answer even in the changed-mu control.
                    self.alter(algorithm, control, lambda tests: tests.pop())
                    with self.assertRaisesRegex(SystemExit, 'missing answers'):
                        self.grade()

    def test_empty_response_is_not_a_refusal(self):
        self.write(SIGGEN, 'short_mu', {'testGroups': []})
        with self.assertRaisesRegex(SystemExit, 'missing answers'):
            self.grade()

    def test_unexpected_answers_are_rejected(self):
        self.alter(SIGGEN, 'changed_mu', lambda tests:
                   tests.append({'tcId': 99, 'signature': 'abcd'}))
        with self.assertRaisesRegex(SystemExit, 'unexpected answers'):
            self.grade()

    def test_duplicate_answers_are_rejected(self):
        self.alter(SIGGEN, 'changed_mu', lambda tests: tests.append(dict(tests[0])))
        with self.assertRaisesRegex(SystemExit, 'duplicate answer'):
            self.grade()

    def test_boolean_identifiers_are_not_integer_case_ids(self):
        self.alter(SIGGEN, 'changed_mu', lambda tests: tests[0].update(tcId=True))
        with self.assertRaisesRegex(SystemExit, 'identifiers must be integers'):
            self.grade()

    def test_changed_mu_requires_a_new_full_length_hex_signature(self):
        for signature in ('', None, False, 7, '00', 'aabbcc', 'gggg', 'ab c', '0011'):
            with self.subTest(signature=signature):
                self.reset_responses()
                self.alter(SIGGEN, 'changed_mu', lambda tests:
                           tests[0].update(signature=signature))
                counts, failures = self.grade()
                self.assertEqual(1, len(failures))
                self.assertEqual({'total': 2, 'passed': 1}, counts['changed_mu_sigGen'])

    def test_missing_signature_field_is_never_a_success(self):
        for control in runner.CONTROLS:
            with self.subTest(control=control):
                self.reset_responses()
                self.alter(SIGGEN, control, lambda tests: tests[0].pop('signature'))
                self.assertEqual(1, len(self.grade()[1]))

    def test_malformed_mu_requires_an_explicit_empty_signature(self):
        for control in ('short_mu', 'empty_mu'):
            for signature in ('abcd', '00', None, False):
                with self.subTest(control=control, signature=signature):
                    self.reset_responses()
                    self.alter(SIGGEN, control, lambda tests:
                               tests[0].update(signature=signature))
                    self.assertEqual(1, len(self.grade()[1]))

    def test_malformed_mu_checks_originally_invalid_signatures_too(self):
        for control in ('short_mu', 'empty_mu'):
            with self.subTest(control=control):
                self.reset_responses()
                self.alter(SIGVER, control, lambda tests: tests[1].update(testPassed=True))
                counts, failures = self.grade()
                self.assertEqual(1, len(failures))
                self.assertEqual({'total': 2, 'passed': 1}, counts[f'{control}_sigVer'])

    def test_changed_mu_must_break_a_valid_signature(self):
        self.alter(SIGVER, 'changed_mu', lambda tests: tests[0].update(testPassed=True))
        self.assertEqual(1, len(self.grade()[1]))

    def test_verification_verdict_must_be_boolean(self):
        for verdict in ('false', 0, None):
            with self.subTest(verdict=verdict):
                self.reset_responses()
                self.alter(SIGVER, 'changed_mu', lambda tests:
                           tests[1].update(testPassed=verdict))
                with self.assertRaisesRegex(SystemExit, 'boolean verdict'):
                    self.grade()

    def test_not_run_cannot_pass_as_a_control(self):
        self.write(SIGGEN, 'changed_mu', {'acvpStatus': 'NOT_RUN', 'reason': 'unavailable'})
        with self.assertRaisesRegex(SystemExit, 'NOT_RUN'):
            self.grade()

    def test_controls_require_external_cases_with_expected_results(self):
        self.prompt['testGroups'][1]['externalMu'] = False
        with self.assertRaisesRegex(SystemExit, 'complete expected results'):
            self.grade()

    def test_mutations_include_empty_mu_and_leave_original_prompt_untouched(self):
        original = deepcopy(self.prompt)
        for control, length in (('changed_mu', 64), ('short_mu', 63), ('empty_mu', 0)):
            mutated = runner.mutate(self.prompt, control)
            self.assertEqual([2], [g['tgId'] for g in mutated['testGroups']])
            for test in mutated['testGroups'][0]['tests']:
                self.assertEqual(length, len(bytes.fromhex(test['mu'])))
        self.assertEqual('aa' + 'ab' * 63,
                         runner.mutate(self.prompt, 'changed_mu')['testGroups'][0]['tests'][0]['mu'])
        self.assertEqual(original, self.prompt)


if __name__ == '__main__':
    unittest.main()
