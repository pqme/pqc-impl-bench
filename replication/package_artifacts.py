"""Prepare GitHub Release assets locally. Does not upload or change Git history."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import shutil
import tempfile

try:
    from .download_artifacts import digest, matches, load_manifest, CHUNK
except ImportError:
    from download_artifacts import digest, matches, load_manifest, CHUNK

ROOT = Path(__file__).resolve().parents[1]
PART_BYTES = 1024**3


def record(path: Path) -> dict:
    return {'bytes': path.stat().st_size, 'sha256': digest(path)}


def pack(root: Path, output: Path, part_bytes: int = PART_BYTES) -> dict:
    if not 0 < part_bytes < 2 * 1024**3:
        raise ValueError('part size must be positive and smaller than 2 GiB')
    if output.exists():
        raise ValueError('output already exists; choose a new directory')
    lock = json.loads((root/'replication/artifacts.lock.json').read_text())
    release = root/'replication/release'
    approved = {r['file']: r for r in json.loads((release/'review-manifest.json').read_text())['files']}
    inputs = [
        ('dataset', 'dataset', 'pqc-bench/instances.jsonl', 'instances.jsonl.gz', 'gzip',
         ['pqc-bench/instances.jsonl', 'pqc-bench/instances.direct_pqc.implementations.nist_standard.jsonl']),
        ('openssl-split', 'dataset', 'pqc-bench/experiments/openssl_split/instances.jsonl', 'openssl-split.instances.jsonl.gz', 'gzip',
         ['pqc-bench/experiments/openssl_split/instances.jsonl']),
        ('snapshot', 'snapshot', 'vector-rag/pqc_specs-bf16.snapshot', 'pqc_specs-bf16.snapshot.gz', 'gzip',
         ['vector-rag/pqc_specs-bf16.snapshot']),
        ('runs', 'runs', 'replication/release/runs.tar.gz', 'runs.tar.gz', 'identity', ['replication/release/runs.tar.gz']),
        ('search-membership', 'search', 'replication/release/search/candidate-membership.jsonl.gz', 'candidate-membership.jsonl.gz', 'identity',
         ['replication/release/search/candidate-membership.jsonl.gz']),
        ('search-config', 'search', 'replication/release/search/search-config.json', 'search-config.json', 'identity',
         ['replication/release/search/search-config.json']),
    ]
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.assets-') as tmp:
        stage = Path(tmp)/'payload'; stage.mkdir()
        artifacts = []
        for iid, group, relative, name, encoding, targets in inputs:
            source = root/relative
            info = record(source)
            if relative.startswith('replication/release/'):
                expected = approved[relative.removeprefix('replication/release/')]
                if any(info[k] != expected[k] for k in info):
                    raise ValueError(f'unapproved or changed release artifact: {iid}')
            elif iid == 'dataset':
                if info['sha256'] != lock['dataset_sha256'] or not matches(root/targets[1], info):
                    raise ValueError('dataset aliases differ from the package lock')
            elif iid == 'snapshot' and info['sha256'] != lock['files'][relative]:
                raise ValueError('snapshot differs from the package lock')
            elif iid == 'openssl-split' and info['sha256'] != lock['files'][relative]:
                raise ValueError('historical OpenSSL manifest differs from the package lock')
            parts = []
            if encoding == 'gzip':
                path = stage/name
                with source.open('rb') as src, path.open('wb') as dst:
                    with gzip.GzipFile(filename='', fileobj=dst, mode='wb', mtime=0) as compressed:
                        shutil.copyfileobj(src, compressed, CHUNK)
                parts.append({'name': name, **record(path)})
            else:
                with source.open('rb') as src:
                    index = 0
                    while remaining := min(part_bytes, info['bytes'] - src.tell()):
                        filename = f'{name}.part{index:02}' if info['bytes'] > part_bytes else name
                        path = stage/filename
                        with path.open('wb') as dst:
                            while remaining:
                                block = src.read(min(CHUNK, remaining))
                                if not block: raise ValueError('source changed during packaging')
                                dst.write(block); remaining -= len(block)
                        parts.append({'name': filename, **record(path)}); index += 1
            artifacts.append({'id': iid, 'group': group, 'targets': targets, **info, 'encoding': encoding, 'parts': parts})
            print(f'Prepared {iid}: {len(parts)} asset(s)', flush=True)
        manifest = {'schema_version': 1, 'artifacts': artifacts}
        path = stage/'downloads.json';path.write_text(json.dumps(manifest, indent=2)+'\n')
        load_manifest(path)
        lines = [f'{part["sha256"]}  {part["name"]}' for item in artifacts for part in item['parts']]
        lines.append(f'{digest(path)}  downloads.json')
        (stage/'SHA256SUMS').write_text('\n'.join(lines)+'\n')
        stage.rename(output)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='New local directory for release assets')
    args = parser.parse_args()
    pack(ROOT, args.output.resolve())
    print('Prepared locally. Review downloads.json before copying it to replication/downloads.json.')


if __name__ == '__main__': main()
