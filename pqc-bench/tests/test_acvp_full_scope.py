"""Full diagnostic coverage must never mean silently dropped cases or fixed gold."""
import hashlib
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

BENCH = Path(__file__).resolve().parents[1]
EXPERIMENTS = BENCH/'acvp/experiments'
import full_scope

class CompleteAnswersTests(unittest.TestCase):
    def setUp(self):
        self.vectors = SimpleNamespace(
            prompt={'testGroups':[{'tgId':1,'tests':[{'tcId':1},{'tcId':2}]}]},
            expected_results={'testGroups':[{'tgId':1,'tests':[{'tcId':1,'testPassed':True},{'tcId':2,'testPassed':False}]}]})

    def response(self, tests):
        return {'testGroups':[{'tgId':1,'tests':tests}]}

    def test_missing_duplicate_and_unexpected_answers_are_errors(self):
        cases = [[{'tcId':1,'testPassed':True}],
                 [{'tcId':1,'testPassed':True},{'tcId':1,'testPassed':True}],
                 [{'tcId':1,'testPassed':True},{'tcId':2,'testPassed':False},{'tcId':3,'testPassed':False}]]
        for tests in cases:
            with self.subTest(tests=tests), self.assertRaises(ValueError):
                full_scope.strict_grade(self.response(tests),self.vectors)

    def test_complete_incorrect_answers_remain_failures(self):
        results=full_scope.strict_grade(self.response([
            {'tcId':1,'testPassed':False},{'tcId':2,'testPassed':False}]),self.vectors)
        self.assertEqual([False,True],[r.passed for r in results])

class RecordedFullScopeTests(unittest.TestCase):
    EXPECTED={
        'liboqs_slh_full':(1248,1248,912,1056),
        'orion_dsa_full':(615,615,345,783),
    }

    def test_all_cases_controls_and_provenance_are_recorded(self):
        for name,(total,passed,registered,controls) in self.EXPECTED.items():
            with self.subTest(runner=name):
                module=importlib.import_module(name);experiment=module.experiment()
                path=BENCH/'acvp/findings/evidence'/experiment.instance/'full-scope-experiment.json'
                report=json.loads(path.read_text())
                self.assertTrue(report['experimental'])
                self.assertEqual(total,sum(c['executed'] for c in report['counts'].values()))
                self.assertEqual(total,sum(c['published'] for c in report['counts'].values()))
                self.assertEqual(passed,sum(c['passed'] for c in report['counts'].values()))
                self.assertEqual(0,sum(c['excluded'] for c in report['counts'].values()))
                self.assertEqual(registered,sum(c['registered_passed'] for c in report['counts'].values()))
                self.assertEqual(registered,sum(c['registered_total'] for c in report['counts'].values()))
                self.assertEqual(total-passed,len(report['failures']))
                self.assertEqual([],report['unexpected_failure_sets'])
                self.assertEqual([],report['control_failures'])
                self.assertEqual(controls,sum(c['total'] for c in report['controls'].values()))
                self.assertTrue(all(c['passed']==c['total'] for c in report['controls'].values()))
                for key,file in [('runner_sha256',EXPERIMENTS/'full_scope.py'),('experiment_script_sha256',EXPERIMENTS/(name+'.py'))]:
                    self.assertEqual(report[key],hashlib.sha256(file.read_bytes()).hexdigest())
                for file,digest in report['control_runner_sha256'].items():
                    self.assertEqual(digest,hashlib.sha256((EXPERIMENTS/file).read_bytes()).hexdigest())
                self.assertEqual([p.relative_to(BENCH).as_posix() for p in experiment.patches],
                                 [p['path'] for p in report['modification_patches']])
                for patch in report['modification_patches']:
                    self.assertEqual(patch['sha256'],hashlib.sha256((BENCH/patch['path']).read_bytes()).hexdigest())
                self.assertEqual(bool(experiment.patches),report['implementation_modified'])
                for relative,transform in experiment.injections.items():
                    source=(BENCH/'acvp/drivers'/relative).read_text()
                    self.assertEqual(report['injected_drivers'][relative],hashlib.sha256(transform(source).encode()).hexdigest())

if __name__=='__main__':unittest.main()
