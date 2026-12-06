#!/usr/bin/env python3
"""Diagnostic full Orion ML-DSA coverage through a byte-oriented internal API.

Use native pre-hash APIs for the nine supported hashes. For the three absent
hash choices, prepare FIPS 204 M' and use the existing public internal API.
The conformance task declares the byte API; the correctness task remains unchanged.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from full_scope import BENCH, Experiment, run
from libcrux_internal_api import _apply, HELPERS
DRIVER='orion-rs/orion/dsa_driver/src/main.rs'

FIELDS='''    sign_internal: fn(&[u8], &[u8], &[u8; 32]) -> Option<Vec<u8>>,
    verify_internal: fn(&[u8], &[u8], &[u8]) -> bool,
    sign_prehash: fn(&[u8], &[u8], &[u8], &[u8; 32], &PreHash) -> Option<Vec<u8>>,
    verify_prehash: fn(&[u8], &[u8], &[u8], &[u8], &PreHash) -> bool,
'''
NATIVE='''            sign_internal: |sk, message, rnd| {
                Some(raw::$module::sign_internal(sk, message, rnd).ok()?.to_vec())
            },
            verify_internal: |pk, message, signature| {
                raw::$module::verify_internal(pk, message, signature).is_ok()
            },
            sign_prehash: |sk, message, context, rnd, ph| {
                let sk = $module::SigningKey::try_from(sk).ok()?;
                let rnd = $module::ExplicitRandom::from(*rnd);
                Some(sk.sign_prehash_with_rnd(message, context, ph, &rnd).ok()?.as_ref().to_vec())
            },
            verify_prehash: |pk, message, context, signature, ph| {
                let Ok(pk) = $module::VerifyingKey::try_from(pk) else { return false; };
                let Ok(signature) = $module::Signature::try_from(signature) else { return false; };
                pk.verify_prehash(message, context, &signature, ph).is_ok()
            },
'''
SIGN='''                if group["signatureInterface"] == "internal" {
                    (dsa.sign_internal)(&sk, &message, &rnd)
                } else if group["preHash"] == "preHash" {
                    match native_pre_hash(field(test, "hashAlg")?) {
                        Some(ph) => (dsa.sign_prehash)(&sk, &message, &context, &rnd, &ph),
                        None => (dsa.sign_internal)(&sk, &representative(group, test)?.ok_or("missing M'")?, &rnd),
                    }
                } else {
                    (dsa.sign)(&sk, &message, &context, &rnd)
                }'''
VERIFY='''                if group["signatureInterface"] == "internal" {
                    (dsa.verify_internal)(&pk, &message, &signature)
                } else if group["preHash"] == "preHash" {
                    match native_pre_hash(field(test, "hashAlg")?) {
                        Some(ph) => (dsa.verify_prehash)(&pk, &message, &context, &signature, &ph),
                        None => (dsa.verify_internal)(&pk, &representative(group, test)?.ok_or("missing M'")?, &signature),
                    }
                } else {
                    (dsa.verify)(&pk, &message, &context, &signature)
                }'''
PREHASH='''
fn native_pre_hash(name: &str) -> Option<PreHash> {
    match name {
        "SHA2-256" => Some(PreHash::SHA256), "SHA2-384" => Some(PreHash::SHA384),
        "SHA2-512" => Some(PreHash::SHA512), "SHA3-224" => Some(PreHash::SHA3_224),
        "SHA3-256" => Some(PreHash::SHA3_256), "SHA3-384" => Some(PreHash::SHA3_384),
        "SHA3-512" => Some(PreHash::SHA3_512), "SHAKE-128" => Some(PreHash::SHAKE128),
        "SHAKE-256" => Some(PreHash::SHAKE256), _ => None,
    }
}
'''

def inject(text):
    replacements=[
        ('use orion::KP;', 'use orion::KP;\nuse orion::hazardous::dsa::ml_dsa_internal as raw;\nuse orion::hazardous::dsa::mldsa44::PreHash;\nuse std::io::Write;\nuse std::process::{Command, Stdio};'),
        ('    verify_mu: fn(&[u8], &[u8], &[u8]) -> bool,','    verify_mu: fn(&[u8], &[u8], &[u8]) -> bool,\n'+FIELDS),
        ('        Dsa {','        Dsa {\n'+NATIVE),
        ('                if mu.len() != MU_SIZE {\n                    return Err(format!("mu is {} bytes, expected {MU_SIZE}", mu.len()));\n                }\n',''),
        ('                (dsa.sign)(&sk, &message, &context, &rnd)',SIGN),
        ('                (dsa.verify)(&pk, &message, &context, &signature)',VERIFY),
    ]
    # Exclude the registered driver's unit-test module from this diagnostic binary.
    text=text.split('#[cfg(test)]')[0]
    text=_apply(DRIVER,replacements)(text)
    helpers=HELPERS.split("fn list<'a>")[0]
    return text+'\n'+PREHASH+'\n'+helpers

WRAPPER='orion-rs/orion/ml_dsa_acvp.sh'

def cache_wrapper(text):
    return _apply(WRAPPER, tuple(reversed((
        ('cd /repo', 'if [ -f /tmp/acvp-orion-full-built ]; then\n    exec /tmp/acvp-dsa-driver/target/release/orion-ml-dsa-acvp "$mode" "$prompt"\nfi\ncd /repo'),
        ('/tmp/acvp-dsa-driver/target/release/orion-ml-dsa-acvp "$mode" "$prompt"', 'touch /tmp/acvp-orion-full-built\n/tmp/acvp-dsa-driver/target/release/orion-ml-dsa-acvp "$mode" "$prompt"'),
    ))))(text)

def experiment():
    return Experiment(instance='orion-rs__orion-654',repo='orion-rs/orion',family='ML-DSA',injections={DRIVER:inject,WRAPPER:cache_wrapper},patches=(BENCH/'acvp/patches/orion-rs__orion-654/internal-api.patch',))

if __name__=='__main__':run(experiment())
