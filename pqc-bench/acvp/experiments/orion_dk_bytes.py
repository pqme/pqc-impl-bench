#!/usr/bin/env python3
"""Diagnostic only: run orion-rs__orion-431's ML-KEM key-generation set.

Applies the frozen gold patch, then acvp/patches/orion-rs__orion-431/
decapsulation-key-bytes.patch, which gives `DecapsulationKey` the byte
accessor orion's other secret types already have, following the one upstream
settled on. ACVP key generation expects both `ek` and `dk`; at the pinned
commit `ek` is readable and `dk` is not, so the whole 75-case set is
registered unsupported.

The registered driver is reused with the substitutions below, which add a
`keygen` mode to the Rust crate. Never registered as a driver; see
key_handling.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from key_handling import BENCH, Experiment, run  # noqa: E402

DRIVER = 'orion-rs/orion/driver/src/main.rs'

KEYGEN = 'ML-KEM-keyGen-FIPS203'
ALGORITHMS = (KEYGEN, 'ML-KEM-encapDecap-FIPS203', 'ML-KEM-encapDecap-FIPS203-tr1')

# keyGen has no registered command strings: the whole set is registered
# unsupported. The experiment supplies the shell driver's own `keygen` mode,
# which the substituted Rust crate now answers.
REGISTRY_OVERRIDES = {KEYGEN: {
    'source': 'orion-rs/orion/ml_kem_acvp.sh',
    'dest': '/repo/acvpdriver.sh',
    'build': '',
    'run': 'sh /repo/acvpdriver.sh keygen {prompt}',
}}


def enabled(group: dict) -> bool:
    """Only the keyGen groups: they carry no `function`."""
    return group.get('function') is None


def _flip(hex_value: str, offset: int) -> str:
    raw = bytearray.fromhex(hex_value)
    raw[offset] ^= 1
    return raw.hex()


def mutate(prompt: dict, control: str) -> dict:
    field = {'changed_seed': 'd', 'changed_z': 'z'}[control]
    groups = []
    for group in prompt['testGroups']:
        tests = [dict(test, **{field: _flip(test[field], 0)})
                 for test in group['tests']]
        groups.append(dict(group, tests=tests))
    return dict(prompt, testGroups=groups)


def _well_formed(value, expected: str) -> bool:
    return (isinstance(value, str) and len(value) == len(expected)
            and all(c in '0123456789abcdefABCDEF' for c in value))


def check(control, mode, expected, actual):
    for name in ('ek', 'dk'):
        if not _well_formed(actual.get(name), expected[name]):
            return False, f'{name} must be a correctly sized hex string'
    ek, dk = actual['ek'].lower(), actual['dk'].lower()
    want_ek, want_dk = expected['ek'].lower(), expected['dk'].lower()
    if control == 'changed_seed':
        # d drives K-PKE.KeyGen, so both halves must move.
        if ek == want_ek:
            return False, 'a changed d must change ek'
        return dk != want_dk, 'a changed d must change dk'
    if control == 'changed_z':
        # FIPS 203 Algorithm 16: dk = dk_PKE ‖ ek ‖ H(ek) ‖ z, and z is used
        # nowhere else. Changing it must leave ek and the first three parts
        # alone and change only the trailing 32 bytes, which is what shows
        # the exported dk really carries that layout.
        if ek != want_ek:
            return False, 'a changed z must not change ek'
        if dk[:-64] != want_dk[:-64]:
            return False, 'a changed z must not change dk before z'
        return dk[-64:] != want_dk[-64:], 'a changed z must change dk at z'
    raise SystemExit(control)


FIELDS_OLD = """    /// FIPS 203 section 7.2 check, performed by `EncapsulationKey::from_slice`.
"""
FIELDS_NEW = """    /// EXPERIMENT ONLY: (d || z) -> (ek, dk), over the patched byte accessor.
    generate: fn(&[u8]) -> Result<(Vec<u8>, Vec<u8>), String>,
    /// FIPS 203 section 7.2 check, performed by `EncapsulationKey::from_slice`.
"""

MACRO_OLD = """            encapsulation_key_ok: |ek| $module::EncapsulationKey::from_slice(ek).is_ok(),
"""
MACRO_NEW = """            generate: |seed| {
                let seed = $module::Seed::from_slice(seed)
                    .map_err(|_| "seed has the wrong length".to_string())?;
                let pair = $module::KeyPair::try_from(&seed)
                    .map_err(|_| "key generation failed".to_string())?;
                Ok((
                    pair.public().as_ref().to_vec(),
                    pair.private().unprotected_as_bytes().to_vec(),
                ))
            },
            encapsulation_key_ok: |ek| $module::EncapsulationKey::from_slice(ek).is_ok(),
"""

USAGE_OLD = """//! Usage: orion-ml-kem-acvp encapdecap <prompt.json>
//!
//! Prints the ACVP response on stdout; any error exits non-zero. Key generation
//! is not driven: orion's `DecapsulationKey` exposes no bytes to report.
"""
USAGE_NEW = """//! Usage: orion-ml-kem-acvp keygen|encapdecap <prompt.json>
//!
//! Prints the ACVP response on stdout; any error exits non-zero.
//!
//! EXPERIMENT ONLY: the `keygen` mode reports `dk` through the byte accessor
//! added by acvp/patches/orion-rs__orion-431/decapsulation-key-bytes.patch.
//! The registered driver has no such mode.
"""

ARGS_OLD = """        eprintln!("usage: orion-ml-kem-acvp encapdecap <prompt.json>");
"""
ARGS_NEW = """        eprintln!("usage: orion-ml-kem-acvp keygen|encapdecap <prompt.json>");
"""

MODE_OLD = """    if mode != "encapdecap" {
        return Err(format!("unknown mode {mode}"));
    }
"""
MODE_NEW = """    if mode != "encapdecap" && mode != "keygen" {
        return Err(format!("unknown mode {mode}"));
    }
"""

CALL_OLD = """            let result = answer(&kem, group, test)
"""
CALL_NEW = """            let result = answer(mode, &kem, group, test)
"""

ANSWER_OLD = """fn answer(kem: &Kem, group: &Value, test: &Value) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    match field(group, "function")? {
"""
ANSWER_NEW = """fn answer(mode: &str, kem: &Kem, group: &Value, test: &Value) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    if mode == "keygen" {
        // keyGen groups carry no "function": the whole set is one operation.
        let mut seed = bytes(test, "d")?;
        seed.extend(bytes(test, "z")?);
        let (ek, dk) = (kem.generate)(&seed)?;
        return Ok(json!({
            "tcId": tc_id,
            "ek": hex::encode(ek),
            "dk": hex::encode(dk),
        }));
    }
    match field(group, "function")? {
"""

DRIVER_REPLACEMENTS = ((USAGE_OLD, USAGE_NEW), (FIELDS_OLD, FIELDS_NEW),
                       (MACRO_OLD, MACRO_NEW), (ARGS_OLD, ARGS_NEW),
                       (MODE_OLD, MODE_NEW), (CALL_OLD, CALL_NEW),
                       (ANSWER_OLD, ANSWER_NEW))


def _apply(label, replacements):
    def inject(text: str) -> str:
        for old, new in replacements:
            if text.count(old) != 1:
                raise SystemExit(f'{label}: {text.count(old)} matches for '
                                 f'{old.strip().splitlines()[0]!r}')
            text = text.replace(old, new)
        return text
    return inject


if __name__ == '__main__':
    run(Experiment(
        instance='orion-rs__orion-431',
        repo='orion-rs/orion',
        image='pqc-bench/orion-rs__orion-431:v0',
        patch=BENCH / 'acvp/patches/orion-rs__orion-431/decapsulation-key-bytes.patch',
        algorithms=ALGORITHMS,
        enabled=enabled,
        controls={'changed_seed': (KEYGEN,), 'changed_z': (KEYGEN,)},
        mutate=mutate,
        check=check,
        registry_overrides=REGISTRY_OVERRIDES,
        injections={DRIVER: _apply(DRIVER, DRIVER_REPLACEMENTS)},
    ))
