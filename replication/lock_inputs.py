"""Maintainer-only: explicitly refresh the replication lock after reviewing inputs."""
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', required=True)
    parser.parse_args()
    files = set()
    patterns = [
        'pqc-bench/experiments/**/evidence/**/*.tar.gz',
        'pqc-bench/experiments/**/evidence/**/artifacts.json',
        'pqc-bench/validation/aaai-workshop-r123-20261110/logs.tar.gz',
        'pqc-bench/validation/aaai-workshop-r123-20261110/checksums.json',
        'pqc-bench/experiments/openssl_split/instances.jsonl',
        'replication/downloads.json', 'replication/results/*.json', 'replication/*.py', 'replication/specs/**/*',
        'replication/third_party/**/*', 'LICENSE', 'CITATION.cff',
        'vector-rag/src/vector_rag/*.py', 'vector-rag/pyproject.toml',
        'pqc-bench/pqc_bench/individual_adapters/run.py',
        'pqc-bench/recipes/**/*.toml', 'harness/src/pqcbench/**/*.py',
        'harness/docker/**/*', 'harness/scripts/*.py',
        'vector-rag/pqc_specs-bf16.snapshot',
        'replication/scripts/generate_*tables.py',
        'replication/expected_tables/*.tex',
        'harness/configs/experiments/paper-*.yaml', 'harness/configs/runs/*-main.yaml',
        'harness/configs/models/gpt-6.1-sol.yaml', 'harness/configs/models/kimi-k3.1-pro.yaml',
        'harness/configs/models/glm-5.3-flashx.yaml', 'harness/templates/prompts/*.j2',
        'harness/instances/*.toml', 'harness/specs/specs.lock.json',
        'pqc-bench/acvp/vectors/manifest.json', 'harness/uv.lock', 'vector-rag/uv.lock',
    ]
    for pattern in patterns:
        files.update(p for p in ROOT.glob(pattern) if p.is_file() and "__pycache__" not in p.parts)
    # Include every prompt template regardless of extension.
    files.update(p for p in (ROOT / 'harness/templates').rglob('*') if p.is_file())
    data_path = ROOT / 'pqc-bench/instances.jsonl'
    rows = [json.loads(line) for line in data_path.read_text().splitlines() if line.strip()]
    images = {r['instance_id']: r['pqc_bench']['execution']['base_image'] for r in rows}
    if any(not re.fullmatch(r'sha256:[0-9a-f]{64}', image) for image in images.values()):
        raise ValueError('released task images must be immutable local Docker image IDs')
    for row in rows:
        grading = row['pqc_bench']['grading']
        files.add(ROOT / 'pqc-bench' / grading['reference'])
        files.update(p for p in (ROOT / 'pqc-bench' / grading['adapter']).rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts)
    lock = dict(schema_version=1,
        source_revision='replication-package-source',
        dataset_sha256=hashlib.sha256(data_path.read_bytes()).hexdigest(), images=images,
        files={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)})
    target = ROOT / 'replication/artifacts.lock.json'
    target.write_text(json.dumps(lock, indent=2) + '\n')
    print(f'Pinned {len(files)} input files and {len(images)} image references.')


if __name__ == '__main__':
    main()
