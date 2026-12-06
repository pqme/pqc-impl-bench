"""Exercise the Perl adapter's protocol, especially pre-hash preparation errors."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ADAPTER = Path(__file__).resolve().parents[1] / 'acvp/drivers/openjdk/jdk/ml_dsa_acvp.pl'


@unittest.skipUnless(shutil.which('perl'), 'Perl is required by the JDK adapter')
class JdkAdapterTests(unittest.TestCase):
    def run_adapter(self, mode, groups, reject_prehash=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prompt = root / 'prompt.json'
            prompt.write_text(json.dumps({'vsId': 1, 'testGroups': groups}))
            helper = root / 'helper.py'
            helper.write_text('''import json, sys
with open(sys.argv[1], 'w') as log:
    for line in sys.stdin:
        words = line.split()
        log.write(json.dumps(words)+'\\n')
        log.flush()
        if words[0] == 'PREHASH':
            print('ERR unsupported hash' if sys.argv[2] == 'True' else 'OK beef', flush=True)
        elif words[0] == 'SIGN':
            print('OK aabb', flush=True)
        else:
            print('OK 0', flush=True)
''')
            requests = root / 'requests.jsonl'
            result = subprocess.run(['perl', str(ADAPTER), mode, str(prompt),
                                     sys.executable, str(helper), str(requests), str(reject_prehash)],
                                    text=True, capture_output=True, timeout=10)
            calls = [json.loads(line) for line in requests.read_text().splitlines()]
            return result, calls

    def group(self, **changes):
        group = {'tgId': 1, 'parameterSet': 'ML-DSA-44', 'signatureInterface': 'external',
                 'preHash': 'preHash', 'deterministic': False,
                 'tests': [{'tcId': 2, 'hashAlg': 'SHAKE-128', 'context': '',
                            'message': '', 'sk': 'aa', 'pk': 'bb', 'rnd': 'cc'*32,
                            'signature': 'dd'}]}
        group.update(changes)
        return group

    def test_prehash_signing_uses_prepared_input_and_supplied_randomness(self):
        result, calls = self.run_adapter('siggen', [self.group()])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([['PREHASH', 'SHAKE-128', '-', '-'],
                          ['SIGN', 'ML-DSA-44', 'aa', 'beef', 'cc'*32]], calls)
        self.assertEqual('aabb', json.loads(result.stdout)['testGroups'][0]['tests'][0]['signature'])

    def test_prehash_verification_preserves_rejection(self):
        result, calls = self.run_adapter('sigver', [self.group()])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(['VERIFY', 'ML-DSA-44', 'bb', 'beef', 'dd'], calls[-1])
        self.assertIs(False, json.loads(result.stdout)['testGroups'][0]['tests'][0]['testPassed'])

    def test_hash_preparation_error_is_not_a_verification_rejection(self):
        result, calls = self.run_adapter('sigver', [self.group()], reject_prehash=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('helper failed PREHASH', result.stderr)
        self.assertEqual(1, len(calls))
        self.assertEqual('', result.stdout)

    def test_pure_context_and_deterministic_randomness(self):
        group = self.group(preHash='pure', deterministic=True)
        group['tests'][0].update(context='abcd', message='1234')
        result, calls = self.run_adapter('siggen', [group])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([['SIGN', 'ML-DSA-44', 'aa', '0002abcd1234', '00'*32]], calls)

    def test_internal_message_is_not_wrapped_and_external_mu_is_skipped(self):
        group = self.group(signatureInterface='internal', externalMu=False)
        group.pop('preHash')
        group['tests'][0]['message'] = '1234'
        excluded = self.group(tgId=3, signatureInterface='internal', externalMu=True)
        result, calls = self.run_adapter('siggen', [group, excluded])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual([['SIGN', 'ML-DSA-44', 'aa', '1234', 'cc'*32]], calls)
        self.assertEqual([1], [g['tgId'] for g in json.loads(result.stdout)['testGroups']])


if __name__ == '__main__':
    unittest.main()
