#!/usr/bin/env python3
"""Diagnostic only: run cloudflare__circl-470's decapsulation-key checks.

Applies the frozen gold patch, then acvp/patches/cloudflare__circl-470/
decapsulation-key-check.patch, which is cloudflare/circl#507 — commit
`62385a8899a8`, "Add ML-KEM decapsulation key check." — applied unchanged.

This is the one experiment in the catalog whose excluded cases already ran: the
registered driver answers them and circl gets 15 of each 30 wrong, because
importing a decapsulation key checks only its length. The patch is the
maintainers' own fix, landed three days after the commit under test, and the
run shows the same 60 cases passing with it. The instance's score does not
move: the defect is a real property of the pinned commit.

No driver substitution is needed. The registered driver already has a
`decapsulationKeyCheck` branch — it is the registry's group filter that leaves
the groups out — so the experimental driver is byte-for-byte the scored one and
the patch is the only difference. Never registered as a driver; see
key_handling.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from key_handling import BENCH, Experiment, run  # noqa: E402

ALGORITHMS = ('ML-KEM-keyGen-FIPS203', 'ML-KEM-encapDecap-FIPS203',
              'ML-KEM-encapDecap-FIPS203-tr1')
CONTROLLED = ('ML-KEM-encapDecap-FIPS203', 'ML-KEM-encapDecap-FIPS203-tr1')

# FIPS 203: dk = dk_PKE(384k) ‖ ek(384k+32) ‖ H(ek)(32) ‖ z(32).
RANK = {'ML-KEM-512': 2, 'ML-KEM-768': 3, 'ML-KEM-1024': 4}


def enabled(group: dict) -> bool:
    return group.get('function') == 'decapsulationKeyCheck'


def _damage(parameter_set: str, dk_hex: str, control: str) -> str:
    k = RANK[parameter_set]
    raw = bytearray.fromhex(dk_hex)
    if len(raw) != 768 * k + 96:
        raise SystemExit(f'{parameter_set}: dk is {len(raw)} bytes, '
                         f'expected {768 * k + 96}')
    if control == 'damaged_hash':
        # First byte of the stored H(ek): the value the check compares against.
        offset = len(raw) - 64
    elif control == 'damaged_ek':
        # First byte of the embedded ek: the value the check hashes. Damaging
        # this side shows the check recomputes the hash rather than trusting
        # the stored copy.
        offset = 384 * k
    else:
        raise SystemExit(control)
    raw[offset] ^= 1
    return raw.hex()


def mutate(prompt: dict, control: str) -> dict:
    groups = []
    for group in prompt['testGroups']:
        tests = [dict(test, dk=_damage(group['parameterSet'], test['dk'], control))
                 for test in group['tests']]
        groups.append(dict(group, tests=tests))
    return dict(prompt, testGroups=groups)


def check(control, mode, expected, actual):
    if type(actual.get('testPassed')) is not bool:
        raise SystemExit(f'{control}: every case needs a boolean verdict')
    if not expected['testPassed']:
        # NIST already built this key to be rejected, without saying how. A
        # control that damages the same field again could undo it, so the case
        # must still answer but establishes nothing.
        return None, ''
    return (actual['testPassed'] is False,
            'a damaged decapsulation key must not pass the key check')


if __name__ == '__main__':
    run(Experiment(
        instance='cloudflare__circl-470',
        repo='cloudflare/circl',
        image='pqc-bench/cloudflare__circl-470:v0',
        patch=BENCH / 'acvp/patches/cloudflare__circl-470/decapsulation-key-check.patch',
        algorithms=ALGORITHMS,
        enabled=enabled,
        controls={'damaged_hash': CONTROLLED, 'damaged_ek': CONTROLLED},
        mutate=mutate,
        check=check,
        injections={},
    ))
