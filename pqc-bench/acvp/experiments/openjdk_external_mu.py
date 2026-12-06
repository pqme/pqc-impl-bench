#!/usr/bin/env python3
"""Diagnostic only: inject external mu into a temporary copy of JDK #21364.

Never registered as an ACVP driver or added to the frozen benchmark patch.
The unchanged methods delegate to the original calculation; new overloads may
accept a supplied 64-byte mu. Expected results remain outside the container.
Run from any directory; --output-dir must be a new directory.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

BENCH = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BENCH))
from pqc_bench.acvp import vectors

INSTANCE = 'openjdk__jdk-21364'
PATCH_FILE = BENCH / 'acvp/patches' / INSTANCE / 'external-mu.patch'
HASHES = {
    'SHA2-256': ('sha256', 1), 'SHA2-384': ('sha384', 2),
    'SHA2-512': ('sha512', 3), 'SHA2-224': ('sha224', 4),
    'SHA2-512/224': ('sha512_224', 5), 'SHA2-512/256': ('sha512_256', 6),
    'SHA3-224': ('sha3_224', 7), 'SHA3-256': ('sha3_256', 8),
    'SHA3-384': ('sha3_384', 9), 'SHA3-512': ('sha3_512', 10),
    'SHAKE-128': ('shake_128', 11), 'SHAKE-256': ('shake_256', 12),
}


def prehash(name: str, context: bytes, message: bytes) -> bytes:
    algorithm, oid = HASHES[name]
    h = hashlib.new(algorithm, message)
    digest = h.digest(32 if oid == 11 else 64) if oid in (11, 12) else h.digest()
    return (bytes([1, len(context)]) + context
            + bytes.fromhex('06096086480165030402') + bytes([oid]) + digest)


def run(args: argparse.Namespace) -> None:
    root = args.output_dir.resolve()
    root.mkdir(parents=True, exist_ok=False)
    inputs = root / 'input'
    inputs.mkdir()
    with args.manifest.open() as f:
        row = next(obj for line in f if line.strip()
                   if (obj := json.loads(line))['instance_id'] == INSTANCE)
    patch = row['patch']
    hook = PATCH_FILE.read_text()
    (inputs/'gold.patch').write_text(patch)
    (inputs/'external-mu.patch').write_text(hook)
    helper = (BENCH/'acvp/drivers/openjdk/jdk/MlDsaHelper.java').read_text()
    helper = helper.replace('            case "KEYGEN": {', '''            case "SIGNMU": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                return ok(dsa.sigEncode(dsa.signInternal(true, bytes(w[3]), bytes(w[4]), bytes(w[2]))));
            }
            case "VERIFYMU": {
                ML_DSA dsa = new ML_DSA(level(w[1]));
                try {
                    return verdict(dsa.verifyInternal(true, bytes(w[2]), bytes(w[3]), bytes(w[4])));
                } catch (SignatureException e) {
                    return verdict(false);
                }
            }
            case "KEYGEN": {''')
    (inputs/'MlDsaHelper.java').write_text(helper)
    requests, records = [], []

    def add(command, want, label, *, different=False, error=False, **metadata):
        requests.append(' '.join(value or '-' for value in command))
        records.append(dict(want=want, label=label, different=different, error=error, **metadata))

    # Independent Python/Java cross-check of every hash mapping and SHAKE length,
    # with empty, short, and multi-block messages and both empty/full contexts.
    for name in HASHES:
        for msg in (b'', b'abc', bytes(range(256))):
            for ctx in (b'', bytes(range(255))):
                add(['PREHASH', name, ctx.hex(), msg.hex()],
                    'OK '+prehash(name, ctx, msg).hex(), 'adapter_hash', hashAlg=name)
    add(['PREHASH', 'unknown', '', ''], '', 'adapter_rejects_unknown_hash', error=True)
    add(['PREHASH', 'SHA2-256', '00'*256, ''], '', 'adapter_rejects_long_context', error=True)
    commits = {}
    for mode in ('keyGen', 'sigGen', 'sigVer'):
        algorithm = f'ML-DSA-{mode}-FIPS204'
        vs = vectors.load(algorithm)
        commits[algorithm] = vectors.commit_for(algorithm)
        expected = {(g['tgId'], t['tcId']): t
                    for g in vs.expected_results['testGroups'] for t in g['tests']}
        for g in vs.prompt['testGroups']:
            for t in g['tests']:
                e = expected[g['tgId'], t['tcId']]
                external_mu = bool(g.get('externalMu'))
                label = ('external_mu_' if external_mu else 'unchanged_scope_') + mode
                metadata = dict(tgId=g['tgId'], tcId=t['tcId'], parameterSet=g['parameterSet'])
                if mode == 'keyGen':
                    command = ['KEYGEN', g['parameterSet'], t['seed']]
                    want = 'OK '+e['pk'].lower()+' '+e['sk'].lower()
                else:
                    msg = bytes.fromhex(t['mu'] if external_mu else t['message'])
                    if not external_mu and t.get('messageLength', len(msg)*8) != len(msg)*8:
                        raise ValueError('non-byte-aligned message')
                    if g['signatureInterface'] == 'external':
                        ctx = bytes.fromhex(t.get('context', ''))
                        msg = (prehash(t['hashAlg'], ctx, msg) if g['preHash'] == 'preHash'
                               else bytes([0, len(ctx)]) + ctx + msg)
                    if mode == 'sigGen':
                        rnd = '00'*32 if g['deterministic'] else t['rnd']
                        command = ['SIGNMU' if external_mu else 'SIGN', g['parameterSet'],
                                   t['sk'], msg.hex(), rnd]
                        want = 'OK '+e['signature'].lower()
                    else:
                        command = ['VERIFYMU' if external_mu else 'VERIFY', g['parameterSet'],
                                   t['pk'], msg.hex(), t['signature']]
                        want = 'OK '+str(int(e['testPassed']))
                add(command, want, label, **metadata)
                if external_mu and mode == 'sigGen':
                    control = command.copy()
                    control[3] = bytes([msg[0] ^ 1]).hex() + msg[1:].hex()
                    add(control, want, 'changed_mu_signature', different=True, **metadata)
                if external_mu:
                    invalid = command.copy()
                    invalid[3] = '00'*63
                    add(invalid, '', 'rejects_short_mu_'+mode, error=True, **metadata)
    (inputs/'requests.txt').write_text('\n'.join(requests)+'\n')
    # This file is deliberately outside the only mounted directory.
    (root/'expected-host-only.json').write_text(json.dumps(records))
    script = '''set -eu
cd /repo
git apply --whitespace=nowarn /experiment/gold.patch
git apply /experiment/external-mu.patch
make jdk >&2
jdk="build/$(ls build)/jdk"
mkdir -p /tmp/mu-helper
"$jdk/bin/javac" --add-exports=java.base/sun.security.provider=ALL-UNNAMED -d /tmp/mu-helper /experiment/MlDsaHelper.java >&2
"$jdk/bin/java" --add-exports=java.base/sun.security.provider=ALL-UNNAMED -cp /tmp/mu-helper MlDsaHelper < /experiment/requests.txt
'''
    print(f'EXPERIMENTAL modified JDK: {len(requests)} requests', flush=True)
    # An explicit name permits cleanup if the client times out during compilation.
    name = 'acvp-jdk-mu-' + hashlib.sha256(str(root).encode()).hexdigest()[:12]
    with (root/'responses.txt').open('w') as out, (root/'build.log').open('w') as err:
        try:
            completed = subprocess.run(['docker', 'run', '--rm', '--name', name, '--network', 'none',
                '-v', str(inputs)+':/experiment:ro', args.image, 'sh', '-c', script],
                stdout=out, stderr=err, timeout=args.timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
            raise
    if completed.returncode:
        raise RuntimeError(f'container failed; see {root / "build.log"}')
    replies = (root/'responses.txt').read_text().splitlines()
    if len(replies) != len(records):
        raise RuntimeError(f'expected {len(records)} replies, got {len(replies)}')
    counts, failures = {}, []
    for record, reply in zip(records, replies):
        want = record['want']
        passed = (reply.startswith('ERR ') if record['error'] else
                  reply.startswith('OK ') and ((reply != want) if record['different'] else reply == want))
        count = counts.setdefault(record['label'], Counter())
        count['total'] += 1
        count['passed'] += passed
        if not passed:
            failures.append({k: v for k, v in record.items() if k != 'want'})
    report = dict(instance_id=INSTANCE, experimental=True,
                  scope='Modified JDK with external-mu overloads; NOT frozen gold conformance.',
                  checked_at=datetime.now(timezone.utc).isoformat(), image=args.image,
                  image_id=subprocess.check_output(['docker','image','inspect','--format={{.Id}}',args.image],text=True).strip(),
                  base_commit=row['base_commit'], gold_patch_sha256=hashlib.sha256(patch.encode()).hexdigest(),
                  acvp_patch=PATCH_FILE.relative_to(BENCH).as_posix(),
                  hook_sha256=hashlib.sha256(hook.encode()).hexdigest(),
                  experiment_script_sha256=hashlib.sha256(
                      Path(__file__).read_bytes()).hexdigest(),
                  vectors_commits=commits, counts=counts, failures=failures)
    (root/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--manifest', type=Path,
                        default=BENCH/'instances.direct_pqc.implementations.nist_standard.jsonl')
    parser.add_argument('--image', default='pqc-bench/openjdk__jdk-21364:v0')
    parser.add_argument('--timeout', type=int, default=1200)
    run(parser.parse_args())
