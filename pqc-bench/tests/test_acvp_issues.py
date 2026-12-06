"""Keep the opt-in full-ACVP task variant complete and separate from PR tasks."""

from pathlib import Path, PurePosixPath
import json
import unittest

from pqc_bench.model_visible_issue import load_issue_fields, render_issue_fields

BENCH = Path(__file__).resolve().parents[1]
ISSUES = BENCH / 'acvp/issues'


class AcvpIssueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        coverage = json.loads((BENCH / 'acvp/findings/coverage.json').read_text())
        cls.ids = {row['instance_id'] for row in coverage['rows']}
        cls.rows = [json.loads(line) for line in (ISSUES / 'tasks.jsonl').read_text().splitlines()]

    def test_overlay_has_exactly_the_selected_instances_and_only_task_fields(self):
        self.assertEqual(len(self.rows), len(self.ids))
        self.assertEqual({row['instance_id'] for row in self.rows}, self.ids)
        self.assertEqual({p.stem for p in ISSUES.glob('*.md')} - {'README'}, self.ids)
        for row in self.rows:
            with self.subTest(instance=row['instance_id']):
                self.assertEqual(set(row), {'instance_id', 'problem_statement', 'requirements', 'interface'})
                expected = load_issue_fields(row['instance_id'], issues_dir=ISSUES)
                self.assertEqual({k: v for k, v in row.items() if k != 'instance_id'}, expected)
                visible = render_issue_fields(row)
                for private in ('## Reconstruction Evidence', '## Requirement Coverage',
                                'gold_patch', 'expectedResults.json', 'acvp/patches/'):
                    self.assertNotIn(private, visible)
                for entry in row['interface']:
                    for location in entry['location'].split('; '):
                        path = PurePosixPath(location)
                        self.assertFalse(path.is_absolute(), location)
                        self.assertNotIn('..', path.parts)
                        self.assertNotIn('://', location)
                        self.assertNotIn('github.com', location)

    def test_current_pr_requirements_are_preserved_with_explicit_botan_extension(self):
        for row in self.rows:
            iid = row['instance_id']
            with self.subTest(instance=iid):
                original = load_issue_fields(iid)
                removed = set(original['requirements']) - set(row['requirements'])
                if iid == 'randombit__botan-3893':
                    self.assertEqual(removed, {
                        'ML-KEM private keys are stored as the 64-byte `d || z` seed representation, '
                        'and loading the expanded decapsulation-key format is unsupported.'
                    })
                    self.assertTrue(any('expanded-only key raises `Encoding_Error`' in r
                                        for r in row['requirements']))
                else:
                    self.assertEqual(removed, set())
                original_names = {entry['name'] for entry in original['interface']}
                self.assertLessEqual(original_names, {entry['name'] for entry in row['interface']})
                self.assertNotEqual(original, load_issue_fields(iid, issues_dir=ISSUES))

    def test_liboqs_task_scope_omits_unmeasured_maintenance(self):
        # Maintenance was part of the source PR, but neither scoring path
        # checks it. Keep it out of the task text and the agent budget.
        for iid in ('open-quantum-safe__liboqs-1919', 'open-quantum-safe__liboqs-2175'):
            for directory in (BENCH / 'issues', ISSUES):
                with self.subTest(instance=iid, directory=directory):
                    visible = render_issue_fields(load_issue_fields(iid, directory)).lower()
                    for text in ('upstream-import', 'bill of materials', 'datasheet',
                                 'continuous integration', 'symbol-namespace',
                                 'constant-time test exceptions'):
                        self.assertNotIn(text, visible)

        # PQC algorithm requirements stay in both task texts even when the PR
        # tests do not measure them; only maintenance work is removed.
        iid = 'open-quantum-safe__liboqs-2175'
        correctness = render_issue_fields(load_issue_fields(iid))
        conformance = render_issue_fields(load_issue_fields(iid, ISSUES))
        for visible in (correctness, conformance):
            self.assertIn('The pre-hash parameter sets defined by the standard are registered', visible)
            self.assertIn('SPHINCS+ algorithms remain registered and unchanged', visible)
            self.assertIn('longer than 255 bytes', visible)
            # The library spells the SHAKE digests SHAKE_128/SHAKE_256, not FIPS 205's SHAKE128.
            self.assertIn('SLH_DSA_SHAKE_128_PREHASH_SHA2_128S', visible)
            self.assertIn('`SHAKE_128` and `SHAKE_256`, not `SHAKE128` and `SHAKE256`', visible)
        self.assertIn('SLH_DSA_SHA2_256_PREHASH_SHAKE_192F', conformance)
        self.assertIn('slh_sign_internal(', conformance)
        self.assertNotIn('slh_sign_internal(', correctness)

        iid = 'open-quantum-safe__liboqs-1919'
        for directory in (BENCH / 'issues', ISSUES):
            visible = render_issue_fields(load_issue_fields(iid, directory))
            self.assertIn('`ML-DSA-*-ipd` registrations are removed', visible)
            self.assertIn('pre-standard Dilithium algorithms remain registered', visible)

    def test_every_modified_interface_and_adapter_only_contract_is_declared(self):
        # These are the bindings consumed by the reviewed full-scope adapters.
        expected = {
            'openjdk__jdk-21364': ('signInternal(boolean externalMu', 'verifyInternal(boolean externalMu'),
            'cloudflare__circl-480': ('func SignMuTo(', 'func VerifyMu('),
            'RustCrypto__signatures-877': ('pub fn sign_mu(', 'pub fn verify_mu('),
            'Xor-el__CryptoLib4Pascal-115': ('function SignRawExternalMu(', 'function VerifyRawExternalMu('),
            'open-quantum-safe__liboqs-1919': ('pqcrystals_ml_dsa_44_ref_signature_extmu(',
                                             'pqcrystals_ml_dsa_44_ref_verify_extmu('),
            'orion-rs__orion-431': ('pub fn unprotected_as_bytes(&self) -> &[u8]',),
            'orion-rs__orion-654': ('orion::hazardous::dsa::ml_dsa_internal',
                                   'pub fn sign_internal(', 'pub fn verify_internal('),
            'randombit__botan-3893': ('enum class MlPrivateKeyFormat', 'private_key_bits_with_format('),
            'cloudflare__circl-470': ('Unpack(buf []byte) error', 'kem.ErrPrivKey'),
            'open-quantum-safe__liboqs-2175': ('slh_sign_internal(', 'slh_verify_internal('),
        }
        modified = {p.parent.name for p in (BENCH / 'acvp/patches').glob('*/*.patch')}
        self.assertEqual(set(expected), modified | {'open-quantum-safe__liboqs-2175'})
        for iid, names in expected.items():
            with self.subTest(instance=iid):
                fields = load_issue_fields(iid, issues_dir=ISSUES)
                interfaces = '\n'.join(entry['description'] for entry in fields['interface'])
                for name in names:
                    self.assertIn(name, interfaces)


if __name__ == '__main__':
    unittest.main()
