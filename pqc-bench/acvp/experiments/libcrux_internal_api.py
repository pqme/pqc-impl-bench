#!/usr/bin/env python3
"""Diagnostic only: run cryspen__libcrux-608's message-input ML-DSA groups.

Applies the frozen gold patch, then acvp/patches/cryspen__libcrux-608/
internal-api.patch, which is cryspen/libcrux#619 — commit `e8025d2211d0`,
"Introduce feature-gated ACVP testing facilities" — applied unchanged. It gives
the three parameter-set modules public `sign_internal` / `verify_internal`
entry points behind libcrux's own `acvp` cargo feature. The registered Rust
driver crate is reused with the substitutions below; the only differences from
the scored driver are the internal-interface branch and the pre-hash
composition it makes possible. Never registered as a driver; see
internal_api.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from internal_api import BENCH, Experiment, run  # noqa: E402

CARGO = 'cryspen/libcrux/driver/Cargo.toml'
DRIVER = 'cryspen/libcrux/driver/src/main.rs'

# The patch leaves the internal interface behind libcrux's `acvp` feature, so
# the driver crate has to ask for it.
FEATURE_OLD = """libcrux-ml-dsa = { path = "/repo/libcrux-ml-dsa" }
"""
FEATURE_NEW = """libcrux-ml-dsa = { path = "/repo/libcrux-ml-dsa", features = ["acvp"] }
"""

IMPORTS_OLD = """use serde_json::{json, Value};
"""
IMPORTS_NEW = """use serde_json::{json, Value};
// EXPERIMENT ONLY: pre-hash digests come from the image's openssl binary.
use std::io::Write;
use std::process::{Command, Stdio};
"""

FIELDS_OLD = """    verify: fn(&[u8], &[u8], &[u8], &[u8]) -> bool,
}
"""
FIELDS_NEW = """    verify: fn(&[u8], &[u8], &[u8], &[u8]) -> bool,
    /// EXPERIMENT ONLY: the patched internal interface, which takes M' itself.
    sign_internal: fn(&[u8], &[u8], [u8; 32]) -> Result<Vec<u8>, String>,
    verify_internal: fn(&[u8], &[u8], &[u8]) -> bool,
}
"""

MACRO_OLD = """                .is_ok()
            },
        }
    };
}
"""
MACRO_NEW = """                .is_ok()
            },
            sign_internal: |sk, message, rnd| {
                let key = MLDSASigningKey(
                    sk.try_into()
                        .map_err(|_| "signing key has the wrong length".to_string())?,
                );
                $module::sign_internal(&key, message, rnd)
                    .map(|signature| signature.0.to_vec())
                    .map_err(|e| format!("internal signing failed: {e:?}"))
            },
            verify_internal: |pk, message, signature| {
                let (Ok(pk), Ok(signature)) = (pk.try_into(), signature.try_into()) else {
                    return false;
                };
                $module::verify_internal(
                    &MLDSAVerificationKey(pk),
                    message,
                    &MLDSASignature(signature),
                )
                .is_ok()
            },
        }
    };
}
"""

SUPPORTS_OLD = """    mode == "keygen" || (group["signatureInterface"] == "external" && group["preHash"] == "pure")
"""
SUPPORTS_NEW = """    // EXPERIMENT ONLY: every group but a ready-made message representative,
    // which the patched build still has no entry point for.
    mode == "keygen" || group["externalMu"] != true
"""

SIGN_OLD = """            let signature = (dsa.sign)(
                &bytes(test, "sk")?,
                &bytes(test, "message")?,
                &bytes(test, "context")?,
                rnd,
            )?;
"""
SIGN_NEW = """            let signature = match representative(group, test)? {
                Some(representative) => {
                    (dsa.sign_internal)(&bytes(test, "sk")?, &representative, rnd)?
                }
                None => (dsa.sign)(
                    &bytes(test, "sk")?,
                    &bytes(test, "message")?,
                    &bytes(test, "context")?,
                    rnd,
                )?,
            };
"""

VERIFY_OLD = """            let passed = (dsa.verify)(
                &bytes(test, "pk")?,
                &bytes(test, "message")?,
                &bytes(test, "context")?,
                &bytes(test, "signature")?,
            );
"""
VERIFY_NEW = """            let passed = match representative(group, test)? {
                Some(representative) => (dsa.verify_internal)(
                    &bytes(test, "pk")?,
                    &representative,
                    &bytes(test, "signature")?,
                ),
                None => (dsa.verify)(
                    &bytes(test, "pk")?,
                    &bytes(test, "message")?,
                    &bytes(test, "context")?,
                    &bytes(test, "signature")?,
                ),
            };
"""

HELPERS = """/// EXPERIMENT ONLY: M' for the groups the patched internal interface reaches,
/// or None for a group that stays on the external entry points.
///
/// An internal group hands over M' as its `message`. A HashML-DSA group hands
/// over the pre-hash input instead, and FIPS 204 Algorithm 4 line 23 fixes
/// what M' then is: the domain separator 1, the context length and context,
/// the OID of the hash function, and PH(message).
fn representative(group: &Value, test: &Value) -> Result<Option<Vec<u8>>, String> {
    if group["signatureInterface"] == "internal" {
        return Ok(Some(bytes(test, "message")?));
    }
    if group["preHash"] != "preHash" {
        return Ok(None);
    }
    let context = bytes(test, "context")?;
    if context.len() > 255 {
        return Err(format!("context is {} bytes; at most 255", context.len()));
    }
    let (arc, digest) = pre_hash(field(test, "hashAlg")?, &bytes(test, "message")?)?;
    let mut representative = vec![1, context.len() as u8];
    representative.extend_from_slice(&context);
    // DER encoding of the OID 2.16.840.1.101.3.4.2.<arc>, as FIPS 204 lists it.
    representative.extend_from_slice(&[
        0x06, 0x09, 0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, arc,
    ]);
    representative.extend_from_slice(&digest);
    Ok(Some(representative))
}

/// The OID arc and the digest FIPS 204 Section 5.4 assigns to one hash function.
///
/// Digests come from the image's `openssl` binary rather than from the
/// implementation under test, so one wrong hash cannot be hidden by the same
/// code being wrong on both sides. libcrux's own pre-hash is not involved: it
/// covers SHAKE-128 alone, and at this commit with a 256-byte digest where
/// FIPS 204 asks for 32.
fn pre_hash(hash_alg: &str, message: &[u8]) -> Result<(u8, Vec<u8>), String> {
    let (arc, name, xof_len) = match hash_alg {
        "SHA2-256" => (0x01, "sha256", None),
        "SHA2-384" => (0x02, "sha384", None),
        "SHA2-512" => (0x03, "sha512", None),
        "SHA2-224" => (0x04, "sha224", None),
        "SHA2-512/224" => (0x05, "sha512-224", None),
        "SHA2-512/256" => (0x06, "sha512-256", None),
        "SHA3-224" => (0x07, "sha3-224", None),
        "SHA3-256" => (0x08, "sha3-256", None),
        "SHA3-384" => (0x09, "sha3-384", None),
        "SHA3-512" => (0x0a, "sha3-512", None),
        "SHAKE-128" => (0x0b, "shake128", Some(32)),
        "SHAKE-256" => (0x0c, "shake256", Some(64)),
        other => return Err(format!("unknown hashAlg {other}")),
    };
    Ok((arc, openssl_digest(name, xof_len, message)?))
}

fn openssl_digest(name: &str, xof_len: Option<usize>, message: &[u8]) -> Result<Vec<u8>, String> {
    let mut command = Command::new("openssl");
    command.arg("dgst").arg(format!("-{name}"));
    if let Some(length) = xof_len {
        command.arg("-xoflen").arg(length.to_string());
    }
    let mut child = command
        .arg("-r")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("spawn openssl: {e}"))?;
    child
        .stdin
        .take()
        .ok_or("openssl stdin was not piped")?
        .write_all(message)
        .map_err(|e| format!("write to openssl: {e}"))?;
    let output = child
        .wait_with_output()
        .map_err(|e| format!("wait for openssl: {e}"))?;
    if !output.status.success() {
        return Err(format!("openssl dgst -{name} exited {}", output.status));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    let digest = text
        .split_whitespace()
        .next()
        .ok_or_else(|| format!("openssl dgst -{name} printed nothing"))?;
    hex::decode(digest).map_err(|e| format!("decode {name} digest: {e}"))
}

fn list<'a>(value: &'a Value, name: &str)"""

DRIVER_REPLACEMENTS = (
    (IMPORTS_OLD, IMPORTS_NEW),
    (FIELDS_OLD, FIELDS_NEW),
    (MACRO_OLD, MACRO_NEW),
    (SUPPORTS_OLD, SUPPORTS_NEW),
    (SIGN_OLD, SIGN_NEW),
    (VERIFY_OLD, VERIFY_NEW),
    ("fn list<'a>(value: &'a Value, name: &str)", HELPERS),
)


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
        instance='cryspen__libcrux-608',
        repo='cryspen/libcrux',
        image='pqc-bench/cryspen__libcrux-608:v0',
        patch=BENCH / 'acvp/patches/cryspen__libcrux-608/internal-api.patch',
        injections={
            CARGO: _apply(CARGO, ((FEATURE_OLD, FEATURE_NEW),)),
            DRIVER: _apply(DRIVER, DRIVER_REPLACEMENTS),
        },
    ))
