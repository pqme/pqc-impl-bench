"""Offline validation: incomplete or inconsistent evidence must never silently score."""
import copy
import json
import unittest
from pathlib import Path
from replication.evidence import validate
from replication.reproduce import check, tables
import tempfile

ROOT = Path(__file__).resolve().parents[2]


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads((ROOT / 'replication/results/paper_results.json').read_text())

    def test_complete_grid(self):
        self.assertEqual(len(self.source['attempts']), 105)
        self.assertEqual({r['kind'] for r in self.source['runs']},
                         {'Correctness', 'Conformance', 'Statement only'})
        validate(self.source)

    def test_missing_attempt(self):
        data = copy.deepcopy(self.source)
        data['attempts'].pop()
        with self.assertRaisesRegex(ValueError, 'missing'):
            validate(data)

    def test_duplicate_attempt(self):
        data = copy.deepcopy(self.source)
        data['attempts'].append(data['attempts'][0])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            validate(data)

    def test_denominator_change(self):
        data = copy.deepcopy(self.source)
        data['attempts'][0]['metrics']['pr']['total'] += 1
        with self.assertRaisesRegex(ValueError, 'denominator'):
            validate(data)

    def test_pass_label_requires_all_cases(self):
        data = copy.deepcopy(self.source)
        counts = data['attempts'][0]['metrics']['pr']
        counts['passed'] = 0
        counts['outcome'] = 'Pass'
        with self.assertRaisesRegex(ValueError, 'outcome'):
            validate(data)

    def test_manual_decision_requires_reason(self):
        data = copy.deepcopy(self.source)
        item = next(a for a in data['attempts'] if a['manual'])
        item['adjudication'] = None
        with self.assertRaisesRegex(ValueError, 'explanation'):
            validate(data)

    def test_replay_tables_without_raw_runs(self):
        check()
        with tempfile.TemporaryDirectory() as tmp:
            tables(Path(tmp))


if __name__ == '__main__':
    unittest.main()
