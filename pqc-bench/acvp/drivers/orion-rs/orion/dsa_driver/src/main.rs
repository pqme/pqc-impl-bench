//! ACVP driver for orion's ML-DSA (FIPS 204).
//!
//! Usage: orion-ml-dsa-acvp <keygen|siggen|sigver> <prompt.json>
//!
//! Prints the ACVP response on stdout; a harness problem exits non-zero.
//!
//! Scope. orion exposes the external interface with a context string, the
//! pre-hash variants, and `sign`/`verify` over a precomputed `mu`. It exposes
//! no internal interface taking message bytes, so ACVP's
//! `externalMu = false` internal groups are scoped out in orion.toml. Pre-hash
//! groups are scoped out too, for a different reason: orion implements nine of
//! the twelve hash choices ACVP draws from, and `hashAlg` varies per *case*
//! rather than per group, which the harness's group-level scope cannot express.
//! See findings/orion-rs__orion-654.md for the counts.
//!
//! Failure mapping. NIST's keygen and siggen inputs are valid by construction.
//! An implementation refusal produces empty keys or an empty signature, so the
//! affected case fails without collapsing the whole vector set to ERROR.
//! For sigver, every parse or verification failure is `testPassed: false`,
//! which is the answer ACVP wants for a rejected signature. Only an unusable prompt, an unknown
//! parameter set or malformed hex exits non-zero.

use orion::hazardous::dsa::{mldsa44, mldsa65, mldsa87};
// `private()` / `public()` on a KeyPair come from this trait.
use orion::KP;
use serde_json::{json, Value};

/// FIPS 204 fixes the deterministic variant's `rnd` to 32 zero bytes.
const RND_SIZE: usize = 32;
const SEED_SIZE: usize = 32;
/// FIPS 204 Algorithm 7's message representative is 64 bytes.
const MU_SIZE: usize = 64;

/// One parameter set's entry points, as plain functions over byte slices.
struct Dsa {
    /// seed -> (pk, sk); None when the implementation refuses the seed.
    keygen: fn(&[u8; SEED_SIZE]) -> Option<(Vec<u8>, Vec<u8>)>,
    /// (sk, message, context, rnd) -> signature; None when the key or the
    /// operation was refused.
    sign: fn(&[u8], &[u8], &[u8], &[u8; RND_SIZE]) -> Option<Vec<u8>>,
    /// (sk, mu, rnd) -> signature
    sign_mu: fn(&[u8], &[u8], &[u8; RND_SIZE]) -> Option<Vec<u8>>,
    /// (pk, message, context, signature) -> accepted
    verify: fn(&[u8], &[u8], &[u8], &[u8]) -> bool,
    /// (pk, mu, signature) -> accepted
    verify_mu: fn(&[u8], &[u8], &[u8]) -> bool,
}

macro_rules! dsa {
    ($module:ident) => {
        Dsa {
            keygen: |seed| {
                let pair = $module::KeyPair::new($module::Seed::from(*seed)).ok()?;
                Some((
                    pair.public().as_ref().to_vec(),
                    pair.private().unprotected_as_ref().to_vec(),
                ))
            },
            sign: |sk, message, context, rnd| {
                let sk = $module::SigningKey::try_from(sk).ok()?;
                let rnd = $module::ExplicitRandom::from(*rnd);
                let signature = sk.sign_with_rnd(message, context, &rnd).ok()?;
                Some(signature.as_ref().to_vec())
            },
            sign_mu: |sk, mu, rnd| {
                let sk = $module::SigningKey::try_from(sk).ok()?;
                let rnd = $module::ExplicitRandom::from(*rnd);
                let signature = sk.sign_external_mu_with_rnd(mu, &rnd).ok()?;
                Some(signature.as_ref().to_vec())
            },
            verify: |pk, message, context, signature| {
                // A rejected key or a wrong-length signature is a rejected
                // case, which is exactly what ACVP asks us to report.
                let Ok(pk) = $module::VerifyingKey::try_from(pk) else {
                    return false;
                };
                let Ok(signature) = $module::Signature::try_from(signature) else {
                    return false;
                };
                pk.verify(message, context, &signature).is_ok()
            },
            verify_mu: |pk, mu, signature| {
                let Ok(pk) = $module::VerifyingKey::try_from(pk) else {
                    return false;
                };
                let Ok(signature) = $module::Signature::try_from(signature) else {
                    return false;
                };
                pk.verify_external_mu(mu, &signature).is_ok()
            },
        }
    };
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: orion-ml-dsa-acvp <keygen|siggen|sigver> <prompt.json>");
        std::process::exit(1);
    }
    match run(&args[1], &args[2]) {
        Ok(response) => println!("{response}"),
        Err(error) => {
            eprintln!("ACVP driver: {error}");
            std::process::exit(1);
        }
    }
}

fn run(mode: &str, prompt_path: &str) -> Result<Value, String> {
    if !matches!(mode, "keygen" | "siggen" | "sigver") {
        return Err(format!("unknown mode {mode}"));
    }
    let text = std::fs::read_to_string(prompt_path).map_err(|e| format!("read prompt: {e}"))?;
    let prompt: Value = serde_json::from_str(&text).map_err(|e| format!("decode prompt: {e}"))?;

    let mut groups = Vec::new();
    for group in list(&prompt, "testGroups")? {
        let dsa = dsa_for(field(group, "parameterSet")?)?;
        let mut tests = Vec::new();
        for test in list(group, "tests")? {
            let result = answer(mode, &dsa, group, test)
                .map_err(|e| format!("tgId {} tcId {}: {e}", group["tgId"], test["tcId"]))?;
            tests.push(result);
        }
        groups.push(json!({"tgId": group["tgId"], "tests": tests}));
    }
    Ok(json!({"vsId": prompt["vsId"], "testGroups": groups}))
}

fn dsa_for(parameter_set: &str) -> Result<Dsa, String> {
    match parameter_set {
        "ML-DSA-44" => Ok(dsa!(mldsa44)),
        "ML-DSA-65" => Ok(dsa!(mldsa65)),
        "ML-DSA-87" => Ok(dsa!(mldsa87)),
        other => Err(format!("unknown parameterSet {other}")),
    }
}

fn answer(mode: &str, dsa: &Dsa, group: &Value, test: &Value) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    match mode {
        "keygen" => {
            let seed = fixed::<SEED_SIZE>(test, "seed")?;
            // A valid seed refused by the implementation is a failed case.
            // Keep emitting results for the remaining cases and parameter sets.
            let (pk, sk) = (dsa.keygen)(&seed).unwrap_or_default();
            Ok(json!({"tcId": tc_id, "pk": hex::encode(pk), "sk": hex::encode(sk)}))
        }
        "siggen" => {
            let rnd = signing_randomness(group, test)?;
            let sk = bytes(test, "sk")?;
            let signature = if group.get("externalMu") == Some(&Value::Bool(true)) {
                let mu = bytes(test, "mu")?;
                if mu.len() != MU_SIZE {
                    return Err(format!("mu is {} bytes, expected {MU_SIZE}", mu.len()));
                }
                (dsa.sign_mu)(&sk, &mu, &rnd)
            } else {
                let message = optional_bytes(test, "message")?;
                let context = optional_bytes(test, "context")?;
                (dsa.sign)(&sk, &message, &context, &rnd)
            };
            // No signature means the implementation refused NIST's own input.
            // Report that as an unanswered case rather than a harness error.
            Ok(json!({
                "tcId": tc_id,
                "signature": signature.map(hex::encode).unwrap_or_default(),
            }))
        }
        _ => {
            let pk = bytes(test, "pk")?;
            let signature = optional_bytes(test, "signature")?;
            let accepted = if group.get("externalMu") == Some(&Value::Bool(true)) {
                let mu = bytes(test, "mu")?;
                (dsa.verify_mu)(&pk, &mu, &signature)
            } else {
                let message = optional_bytes(test, "message")?;
                let context = optional_bytes(test, "context")?;
                (dsa.verify)(&pk, &message, &context, &signature)
            };
            Ok(json!({"tcId": tc_id, "testPassed": accepted}))
        }
    }
}

/// The `rnd` this case signs with: all zeroes for the deterministic groups,
/// which is how FIPS 204 defines that variant, otherwise the vector's own.
fn signing_randomness(group: &Value, test: &Value) -> Result<[u8; RND_SIZE], String> {
    if group.get("deterministic") == Some(&Value::Bool(true)) {
        return Ok([0u8; RND_SIZE]);
    }
    fixed::<RND_SIZE>(test, "rnd")
}

fn field<'a>(value: &'a Value, key: &str) -> Result<&'a str, String> {
    value[key]
        .as_str()
        .ok_or_else(|| format!("missing string field {key}"))
}

fn list<'a>(value: &'a Value, key: &str) -> Result<&'a Vec<Value>, String> {
    value[key]
        .as_array()
        .ok_or_else(|| format!("missing array field {key}"))
}

fn bytes(test: &Value, key: &str) -> Result<Vec<u8>, String> {
    hex::decode(field(test, key)?).map_err(|e| format!("{key} is not hex: {e}"))
}

/// ACVP omits an empty message or context rather than sending "".
fn optional_bytes(test: &Value, key: &str) -> Result<Vec<u8>, String> {
    match test.get(key) {
        None | Some(Value::Null) => Ok(Vec::new()),
        Some(_) => bytes(test, key),
    }
}

fn fixed<const N: usize>(test: &Value, key: &str) -> Result<[u8; N], String> {
    let raw = bytes(test, key)?;
    raw.try_into()
        .map_err(|_| format!("{key} is not {N} bytes"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keygen_refusal_is_a_case_result_and_does_not_stop_later_answers() {
        let mut dsa = dsa!(mldsa44);
        dsa.keygen = |seed| {
            if seed[0] == 0 {
                None
            } else {
                Some((vec![1], vec![2]))
            }
        };
        let group = json!({"parameterSet": "ML-DSA-44"});
        let refused = json!({"tcId": 1, "seed": hex::encode([0u8; SEED_SIZE])});
        let accepted = json!({"tcId": 2, "seed": hex::encode([1u8; SEED_SIZE])});
        assert_eq!(
            answer("keygen", &dsa, &group, &refused).unwrap(),
            json!({"tcId": 1, "pk": "", "sk": ""})
        );
        assert_eq!(
            answer("keygen", &dsa, &group, &accepted).unwrap(),
            json!({"tcId": 2, "pk": "01", "sk": "02"})
        );
    }

    #[test]
    fn malformed_seed_remains_a_harness_error() {
        let mut dsa = dsa!(mldsa44);
        dsa.keygen = |_| panic!("malformed input must not reach the implementation");
        for seed in ["zz", "00"] {
            let test = json!({"tcId": 1, "seed": seed});
            assert!(answer("keygen", &dsa, &json!({}), &test).is_err());
        }
    }
}
