"""Release restoration must reject partial downloads without damaging local files."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from replication.download_artifacts import POINTER, load_manifest, restore, safe_path
from replication import reproduce


def info(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.assets = self.root/'assets'; self.assets.mkdir()
        self.dest = self.root/'dest'; self.dest.mkdir()
        self.cache = self.root/'cache'
        self.payload = b'example benchmark payload\n' * 100

    def artifact(self, compressed=False):
        data = gzip.compress(self.payload, mtime=0) if compressed else self.payload
        chunks = [data] if compressed else [data[:1000], data[1000:]]
        parts = []
        for i, chunk in enumerate(chunks):
            name = f'payload.part{i}'
            (self.assets/name).write_bytes(chunk)
            parts.append({'name': name, **info(chunk)})
        return dict(id='dataset', group='dataset', targets=['data.jsonl', 'alias.jsonl'],
                    encoding='gzip' if compressed else 'identity', parts=parts, **info(self.payload))

    def run_restore(self, artifact, **kwargs):
        restore(artifact, self.dest, self.assets.as_uri(), self.cache, **kwargs)

    def test_split_and_gzip_round_trip_with_lfs_aliases(self):
        for compressed in (False, True):
            with self.subTest(compressed=compressed):
                artifact = self.artifact(compressed)
                for name in artifact['targets']:
                    (self.dest/name).write_bytes(POINTER + b'oid sha256:placeholder\n')
                self.run_restore(artifact)
                for name in artifact['targets']:
                    self.assertEqual((self.dest/name).read_bytes(), self.payload)
                # Verified destinations need neither a remote nor a cached download.
                with patch('replication.download_artifacts.fetch', side_effect=AssertionError):
                    self.run_restore(artifact)

    def test_truncated_and_corrupt_download_preserve_pointer(self):
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt):
                artifact = self.artifact()
                part = self.assets/artifact['parts'][1]['name']
                data = part.read_bytes()
                part.write_bytes(b'X' * len(data) if corrupt else data[:-1])
                (self.dest/'data.jsonl').write_bytes(POINTER)
                with self.assertRaisesRegex(ValueError, 'incomplete or corrupt'):
                    self.run_restore(artifact)
                self.assertEqual((self.dest/'data.jsonl').read_bytes(), POINTER)
                self.assertFalse((self.dest/'alias.jsonl').exists())

    def test_assembled_checksum_is_checked(self):
        artifact = self.artifact()
        artifact['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'assembled checksum'):
            self.run_restore(artifact)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_changed_file_requires_force(self):
        artifact = self.artifact()
        (self.dest/'data.jsonl').write_bytes(b'local edits')
        with self.assertRaisesRegex(ValueError, 'refusing to overwrite'):
            self.run_restore(artifact)
        self.assertEqual((self.dest/'data.jsonl').read_bytes(), b'local edits')
        self.run_restore(artifact, force=True)
        self.assertEqual((self.dest/'data.jsonl').read_bytes(), self.payload)

    def test_paths_and_manifest_validation(self):
        for name in ('../escape', '/absolute', '.', 'a/../b', 'a//b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                safe_path(self.dest, name)
        (self.dest/'link').symlink_to(self.assets, target_is_directory=True)
        with self.assertRaises(ValueError):
            safe_path(self.dest, 'link/asset')
        manifest = {'schema_version': 1, 'artifacts': [self.artifact()]}
        path = self.root/'downloads.json'; path.write_text(json.dumps(manifest))
        self.assertEqual(load_manifest(path), manifest)
        bad = copy.deepcopy(manifest)
        bad['artifacts'][0]['parts'][0]['bytes'] += 1
        path.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, 'part sizes'):
            load_manifest(path)

    def test_offline_replay_does_not_require_snapshot(self):
        # Keep all other integrity checks; only the separately downloaded index is optional.
        with patch('replication.reproduce.check_files', return_value=[]) as checked:
            reproduce.check()
        files = checked.call_args.args[1]['files']
        self.assertNotIn('vector-rag/pqc_specs-bf16.snapshot', files)
        self.assertIn('replication/results/paper_results.json', files)


class PackageTests(unittest.TestCase):
    def test_pack_restore_and_reject_changed_source(self):
        from replication.package_artifacts import pack
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'source'; root.mkdir()
            paths = {
                'pqc-bench/instances.jsonl': b'benchmark dataset\n',
                'pqc-bench/instances.direct_pqc.implementations.nist_standard.jsonl': b'benchmark dataset\n',
                'pqc-bench/experiments/openssl_split/instances.jsonl': b'historical manifest\n',
                'vector-rag/pqc_specs-bf16.snapshot': b'index snapshot\n',
                'replication/release/runs.tar.gz': b'compressed runs bytes' * 10,
                'replication/release/search/candidate-membership.jsonl.gz': b'search archive\n',
                'replication/release/search/search-config.json': b'{"search":true}\n',
            }
            for name, data in paths.items():
                path = root/name; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            lock = {'dataset_sha256': info(paths['pqc-bench/instances.jsonl'])['sha256'],
                    'files': {name: info(data)['sha256'] for name, data in paths.items()}}
            (root/'replication/artifacts.lock.json').write_text(json.dumps(lock))
            approved = {'files': [{'file': name.removeprefix('replication/release/'), **info(data)}
                                  for name, data in paths.items() if name.startswith('replication/release/')]}
            (root/'replication/release/review-manifest.json').write_text(json.dumps(approved))
            assets = Path(tmp)/'assets'
            manifest = pack(root, assets, part_bytes=64)
            self.assertEqual(manifest, load_manifest(assets/'downloads.json'))
            dest = Path(tmp)/'restore'
            for artifact in manifest['artifacts']:
                restore(artifact, dest, assets.as_uri(), assets)
            for name, data in paths.items():
                self.assertEqual((dest/name).read_bytes(), data)
            again = pack(root, Path(tmp)/'again', part_bytes=64)
            self.assertEqual(manifest, again)
            (root/'replication/release/runs.tar.gz').write_bytes(b'changed run archive')
            rejected = Path(tmp)/'rejected'
            with self.assertRaisesRegex(ValueError, 'unapproved or changed'):
                pack(root, rejected, part_bytes=64)
            self.assertFalse(rejected.exists())


if __name__ == '__main__':
    unittest.main()
