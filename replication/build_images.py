"""Build task base images from public upstream sources, without a benchmark registry.

Keep tracked manifests/references unchanged during builds. Write a separate local execution
manifest whose grading targets are unchanged and whose image IDs identify this build.
"""
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / 'pqc-bench'
sys.path.insert(0, str(BENCH))
from pqc_bench.recipes import get_recipe
from pqc_bench.individual_cases import fingerprint
from pqc_bench.individual_adapters.grading import load_reference

LOCAL = BENCH / '.local-images'
# Public base/toolchain manifests used by the original build environments.
BASES = {
    'debian:bookworm': 'debian@sha256:9344f8b8992482f80cba753f323adeaf17690076c095ccff6cc9536be98185dc',
    'rust:slim': 'rust@sha256:34fb2f168c432d421a09883c663b275b33cbb30f6b18642fbd09a684c6546d0e',
    'golang:1.24-bookworm': 'golang@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac',
    'ubuntu:22.04': 'ubuntu@sha256:0e0a0fc6d18feda9db1590da249ac93e8d5abfea8f4c3c0c849ce512b5ef8982',
    'eclipse-temurin:23-jdk-noble': 'eclipse-temurin@sha256:7cb6c8eff24b3ef437ed54f73d62387ceb74a763f8b76891ce1f37bfd0f23454',
}


def render(row: dict, jobs: int) -> str:
    recipe = get_recipe(row['repo'], row['instance_id'])
    base = row['base_commit']
    if not re.fullmatch(r'[0-9a-f]{40}', base) or jobs < 1:
        raise ValueError('require a full base commit and positive job count')
    commands = list(recipe.build_commands)
    repo = row['repo']
    # Cache dependencies for both the starting tree and hidden PR tests. These
    # temporary gold sources are removed in the same layer; no gold build outputs.
    if repo in {'RustCrypto/signatures', 'orion-rs/orion', 'cloudflare/circl'}:
        fetch = 'cargo fetch' if repo != 'cloudflare/circl' else 'GOTOOLCHAIN=auto go mod download'
        commands = [
            f'{fetch} && git apply /tmp/test.patch && git apply /tmp/fix.patch && {fetch}'
            f' && git reset --hard {base} && git clean -fdx',
        ]
    elif repo == 'openssl/openssl':
        commands = ['./Configure no-shared no-docs', 'make errors', f'make -j{jobs}']
    elif repo == 'openjdk/jdk':
        commands = [c.replace('make images', f'make JOBS={jobs} images').replace('make test-image', f'make JOBS={jobs} test-image') for c in commands]
    elif repo == 'open-quantum-safe/liboqs':
        # Base compilation is preparation, not an expected missing-feature test.
        commands = ['cmake -GNinja -B build -DCMAKE_BUILD_TYPE=Release',
                    f'cmake --build build --target oqs --parallel {jobs}']
    # This task's existing probe checks a generated header against base ancestry.
    # Preserve that ancestry instead of changing the probe's allowlist.
    depth = '' if row['instance_id'] == 'openssl__openssl-26715-b' else '--depth=1 '
    lines = [
        f'FROM {BASES[recipe.base_image]}',
        'ENV DEBIAN_FRONTEND=noninteractive',
        'RUN apt-get update && apt-get install -y --no-install-recommends '
        + ' '.join(recipe.system_packages) + ' && rm -rf /var/lib/apt/lists/*',
        'WORKDIR /repo',
        'RUN git init && git remote add origin ' + shlex.quote(recipe.clone_url(repo))
        + f' && git fetch {depth}origin {base} && git checkout --detach {base}',
        'COPY test.patch /tmp/test.patch',
        'COPY fix.patch /tmp/fix.patch',
        *[f'RUN {c}' for c in commands],
        # Native builds regenerate tracked headers; restore the exact base sources.
        f'RUN test "$(git rev-parse HEAD)" = "{base}" && git diff --stat && git reset --hard {base} && git diff --quiet HEAD',
    ]
    return '\n'.join(lines) + '\n'


def local_row(row: dict, reference: dict, image_id: str, reference_path: str) -> tuple[dict, dict]:
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
        raise ValueError('invalid local image ID')
    copied = copy.deepcopy(row)
    local_ref = copy.deepcopy(reference)
    local_ref['image_id'] = image_id
    local_ref['local_build'] = {
        'source_reference_sha256': fingerprint(reference),
        'source_image_id': reference['image_id'],
        'note': 'Historical target selection retained; execution image rebuilt locally. Validate with replication/calibrate.py before experiments.',
    }
    copied['pqc_bench']['execution']['base_image'] = image_id
    copied['pqc_bench']['grading'].update(reference=reference_path, reference_sha256=fingerprint(local_ref))
    return copied, local_ref


def publish(manifest: Path, row: dict, order: list[str]) -> None:
    """Merge one completed build without losing a concurrent task's result."""
    with manifest.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = {r['instance_id']: r for r in map(json.loads, manifest.read_text().splitlines())} if manifest.exists() else {}
        current[row['instance_id']] = row
        temp = manifest.with_suffix('.tmp')
        temp.write_text(''.join(json.dumps(current[iid], ensure_ascii=False) + '\n' for iid in order if iid in current))
        temp.replace(manifest)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance', action='append', help='Build only these task IDs; default all 15')
    parser.add_argument('--jobs', type=int, default=4, help='Native compilation jobs (default 4)')
    parser.add_argument('--prepare-only', action='store_true', help='Write Dockerfiles/patches without building')
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error('--jobs must be positive')
    rows = [json.loads(s) for s in (BENCH/'instances.jsonl').read_text().splitlines() if s.strip()]
    wanted = set(args.instance or [r['instance_id'] for r in rows])
    unknown = wanted - {r['instance_id'] for r in rows}
    if unknown:
        parser.error(f'unknown instances: {sorted(unknown)}')
    LOCAL.mkdir(exist_ok=True)
    manifest = LOCAL/'instances.jsonl'
    for row in rows:
        iid = row['instance_id']
        if iid not in wanted:
            continue
        reference, _ = load_reference(row)
        context = LOCAL/'contexts'/iid
        context.mkdir(parents=True, exist_ok=True)
        (context/'Dockerfile').write_text(render(row, args.jobs))
        # Use the reviewed split verbatim; never run the automatic splitter again.
        for key, filename in [('patch', 'fix.patch'), ('test_patch', 'test.patch')]:
            (context/filename).write_text(row[key])
        (context/'.dockerignore').write_text('*\n!Dockerfile\n!test.patch\n!fix.patch\n')
        if args.prepare_only:
            print(iid, 'prepared', flush=True)
            continue
        tag = f'pqc-local/{iid.lower()}:base'
        log = context/'build.log'
        print(iid, 'building; log:', log, flush=True)
        with log.open('w') as stream:
            subprocess.run(['docker', 'build', '--platform=linux/amd64', '--progress=plain', '-t', tag, str(context)], stdout=stream, stderr=subprocess.STDOUT, check=True)
        image_id = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', tag], text=True).strip()
        subprocess.run(['docker', 'run', '--rm', '--network=none', '--entrypoint=sh', image_id,
                        '-c', 'test "$(git -C /repo rev-parse HEAD)" = "$1" && git -C /repo diff --quiet HEAD', 'verify', row['base_commit']], check=True)
        path = f'.local-images/references/{iid}/{image_id[7:]}.json'
        copied, local_ref = local_row(row, reference, image_id, path)
        target = BENCH/path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(local_ref, indent=2) + '\n')
        load_reference(copied)
        publish(manifest, copied, [r['instance_id'] for r in rows])
        (context/'build.json').write_text(json.dumps({
            'instance_id': iid, 'image_id': image_id, 'base_commit': row['base_commit'],
            'dockerfile_sha256': hashlib.sha256((context/'Dockerfile').read_bytes()).hexdigest(),
            'source_reference_sha256': fingerprint(reference), 'calibrated': False,
        }, indent=2) + '\n')
        print(iid, image_id, flush=True)
    if not args.prepare_only:
        # Source this before data import, calibration, regrading or model runs.
        (LOCAL/'env.sh').write_text(
            f'export PQCBENCH_SOURCE={shlex.quote(str(manifest))}\n'
            f'export PQCBENCH_DATA={shlex.quote(str(LOCAL/"data"))}\n'
            f'export PQCBENCH_OUT={shlex.quote(str(LOCAL/"out"))}\n'
        )
        print('Activate: source ' + str(LOCAL/'env.sh'), flush=True)
        print('Then import data and run replication/calibrate.py before model experiments.', flush=True)


if __name__ == '__main__':
    main()
