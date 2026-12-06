"""Local builds may change image identity, never the task or grading targets."""
import copy
import json
import tempfile
from pathlib import Path
import unittest

from replication.build_images import fingerprint, local_row, publish, render


class LocalBuildTests(unittest.TestCase):
    def test_local_reference_preserves_targets_and_source(self):
        row = {'patch': 'implementation', 'test_patch': 'tests',
               'FAIL_TO_PASS': ['a'], 'PASS_TO_PASS': ['b'],
               'pqc_bench': {'execution': {'base_image': 'historical', 'test_command': 'run'},
                             'grading': {'reference': 'original', 'reference_sha256': 'old'}}}
        reference = {'image_id': 'old', 'grading_targets': {'FAIL_TO_PASS': ['a'], 'PASS_TO_PASS': ['b']}}
        original = copy.deepcopy((row, reference))
        new, ref = local_row(row, reference, 'sha256:' + 'a'*64, '.local-images/reference.json')
        self.assertEqual((row, reference), original)
        self.assertEqual(ref['grading_targets'], reference['grading_targets'])
        self.assertEqual(ref['local_build']['source_reference_sha256'], fingerprint(reference))
        self.assertEqual(new['pqc_bench']['grading']['reference_sha256'], fingerprint(ref))
        for key in ('patch', 'test_patch', 'FAIL_TO_PASS', 'PASS_TO_PASS'):
            self.assertEqual(new[key], row[key])

    def test_build_uses_upstream_sources_and_removes_temporary_gold(self):
        row = {'repo': 'cloudflare/circl', 'instance_id': 'cloudflare__circl-470', 'base_commit': 'a'*40}
        dockerfile = render(row, 2)
        self.assertNotIn('ghcr.io', dockerfile)
        self.assertIn('git fetch --depth=1 origin ' + row['base_commit'], dockerfile)
        self.assertIn('go mod download', dockerfile)
        self.assertIn('git reset --hard ' + row['base_commit'] + ' && git clean -fdx', dockerfile)

    def test_openssl_keeps_ancestry_required_by_existing_probe(self):
        row = {'repo': 'openssl/openssl', 'instance_id': 'openssl__openssl-26715-b', 'base_commit': 'a'*40}
        dockerfile = render(row, 2)
        self.assertIn('git fetch origin ' + row['base_commit'], dockerfile)
        self.assertNotIn('--depth', dockerfile)
        self.assertIn('git reset --hard ' + row['base_commit'], dockerfile)

    def test_completed_builds_merge_without_dropping_other_tasks(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'instances.jsonl'
            publish(path, {'instance_id': 'b', 'image': 'old'}, ['a', 'b'])
            publish(path, {'instance_id': 'a', 'image': 'first'}, ['a', 'b'])
            publish(path, {'instance_id': 'b', 'image': 'new'}, ['a', 'b'])
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows, [{'instance_id': 'a', 'image': 'first'}, {'instance_id': 'b', 'image': 'new'}])

    def test_build_rejects_non_commit_ref(self):
        row = {'repo': 'cloudflare/circl', 'instance_id': 'cloudflare__circl-470', 'base_commit': 'main'}
        with self.assertRaises(ValueError):
            render(row, 4)
