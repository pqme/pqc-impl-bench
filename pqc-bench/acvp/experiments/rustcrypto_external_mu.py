#!/usr/bin/env python3
"""Diagnostic only: run RustCrypto__signatures-877's external-mu groups.

Applies the frozen gold patch, then acvp/patches/RustCrypto__signatures-877/
external-mu.patch, which is RustCrypto/signatures#1023's own extraction of
`raw_sign_mu` / `raw_verify_mu` plus the two public entry points the ACVP
groups need. The registered driver crate is reused with the substitutions
below. Never registered as a driver; see external_mu.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from external_mu import BENCH, Experiment, run  # noqa: E402

DRIVER = 'RustCrypto/signatures/driver/src/main.rs'

SUPPORTS_OLD = """    mode == "keygen" || group["externalMu"] != true
"""
SUPPORTS_NEW = """    let _ = (mode, group);
    true
"""

DISPATCH_OLD = """    let internal = group["signatureInterface"] == "internal";
"""
DISPATCH_NEW = """    if group["externalMu"] == true {
        return answer_external_mu::<P>(mode, group, test);
    }

    let internal = group["signatureInterface"] == "internal";
"""

HELPER = """/// EXPERIMENT ONLY: answers the `externalMu = true` groups through the patched
/// entry points, which take the message representative itself.
///
/// The representative's type alias is crate-private upstream, so `mu` is built
/// by inference from those entry points' own parameters rather than named
/// here. FIPS 204 fixes it at 64 bytes, so a wrong length is refused rather
/// than padded into a different operation; the refusal is an answer, not a
/// harness error, because the short-mu control feeds exactly that input.
fn answer_external_mu<P: MlDsaParams>(
    mode: &str,
    group: &Value,
    test: &Value,
) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    let refused = if mode == "siggen" {
        json!({"tcId": tc_id, "signature": ""})
    } else {
        json!({"tcId": tc_id, "testPassed": false})
    };
    let mu_bytes = bytes(test, "mu")?;
    let Ok(mu) = mu_bytes.as_slice().try_into() else {
        return Ok(refused);
    };

    if mode == "siggen" {
        let encoded = EncodedSigningKey::<P>::try_from(bytes(test, "sk")?.as_slice())
            .map_err(|_| "signing key has the wrong length".to_string())?;
        // Deterministic signing is signing with an all-zero rnd (FIPS 204 Algorithm 2).
        let rnd = if group["deterministic"] == true {
            B32::default()
        } else {
            B32::try_from(bytes(test, "rnd")?.as_slice())
                .map_err(|_| "rnd must be 32 bytes".to_string())?
        };
        let signature = SigningKey::<P>::decode(&encoded).sign_mu(&mu, &rnd);
        return Ok(json!({"tcId": tc_id, "signature": hex::encode(signature.encode().as_slice())}));
    }

    // A key or signature that does not decode cannot verify.
    let (Ok(pk), Ok(signature)) = (
        EncodedVerifyingKey::<P>::try_from(bytes(test, "pk")?.as_slice()),
        EncodedSignature::<P>::try_from(bytes(test, "signature")?.as_slice()),
    ) else {
        return Ok(refused);
    };
    let Some(signature) = Signature::<P>::decode(&signature) else {
        return Ok(refused);
    };
    let passed = VerifyingKey::<P>::decode(&pk).verify_mu(&mu, &signature);
    Ok(json!({"tcId": tc_id, "testPassed": passed}))
}

/// A key or signature that does not decode cannot verify."""

REPLACEMENTS = ((SUPPORTS_OLD, SUPPORTS_NEW),
                (DISPATCH_OLD, DISPATCH_NEW),
                ('/// A key or signature that does not decode cannot verify.', HELPER))


def inject(text: str) -> str:
    for old, new in REPLACEMENTS:
        if text.count(old) != 1:
            raise SystemExit(f'{DRIVER}: {text.count(old)} matches for '
                             f'{old.strip().splitlines()[0]!r}')
        text = text.replace(old, new)
    return text


if __name__ == '__main__':
    run(Experiment(
        instance='RustCrypto__signatures-877',
        repo='RustCrypto/signatures',
        image='pqc-bench/rustcrypto__signatures-877:v0',
        patch=BENCH / 'acvp/patches/RustCrypto__signatures-877/external-mu.patch',
        injections={DRIVER: inject},
    ))
