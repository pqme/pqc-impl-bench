//! ACVP driver for orion's ML-KEM (FIPS 203).
//!
//! Usage: orion-ml-kem-acvp encapdecap <prompt.json>
//!
//! Prints the ACVP response on stdout; any error exits non-zero. Key generation
//! is not driven: orion's `DecapsulationKey` exposes no bytes to report.

use orion::hazardous::kem::{mlkem1024, mlkem512, mlkem768};
use serde_json::{json, Value};

/// One parameter set's entry points, as plain functions over byte slices.
struct Kem {
    /// (ek, m) -> (c, K)
    encapsulate: fn(&[u8], &[u8]) -> Result<(Vec<u8>, Vec<u8>), String>,
    /// (dk, c) -> K
    decapsulate: fn(&[u8], &[u8]) -> Result<Vec<u8>, String>,
    /// (d || z, c) -> K
    decapsulate_from_seed: fn(&[u8], &[u8]) -> Result<Vec<u8>, String>,
    /// FIPS 203 section 7.2 check, performed by `EncapsulationKey::from_slice`.
    encapsulation_key_ok: fn(&[u8]) -> bool,
    /// FIPS 203 section 7.3 check, performed by `DecapsulationKey::unchecked_from_slice`.
    decapsulation_key_ok: fn(&[u8]) -> bool,
}

macro_rules! kem {
    ($module:ident) => {
        Kem {
            encapsulate: |ek, m| {
                let ek = $module::EncapsulationKey::from_slice(ek)
                    .map_err(|_| "encapsulation key rejected".to_string())?;
                let (k, c) = ek
                    .encap_deterministic(m)
                    .map_err(|_| "encapsulation failed".to_string())?;
                Ok((c.as_ref().to_vec(), k.unprotected_as_bytes().to_vec()))
            },
            decapsulate: |dk, c| {
                let dk = $module::DecapsulationKey::unchecked_from_slice(dk)
                    .map_err(|_| "decapsulation key rejected".to_string())?;
                let c = $module::Ciphertext::from_slice(c)
                    .map_err(|_| "ciphertext has the wrong length".to_string())?;
                let k = dk.decap(&c).map_err(|_| "decapsulation failed".to_string())?;
                Ok(k.unprotected_as_bytes().to_vec())
            },
            decapsulate_from_seed: |seed, c| {
                let seed = $module::Seed::from_slice(seed)
                    .map_err(|_| "seed has the wrong length".to_string())?;
                let pair = $module::KeyPair::try_from(&seed)
                    .map_err(|_| "key generation failed".to_string())?;
                let c = $module::Ciphertext::from_slice(c)
                    .map_err(|_| "ciphertext has the wrong length".to_string())?;
                let k = pair
                    .private()
                    .decap(&c)
                    .map_err(|_| "decapsulation failed".to_string())?;
                Ok(k.unprotected_as_bytes().to_vec())
            },
            encapsulation_key_ok: |ek| $module::EncapsulationKey::from_slice(ek).is_ok(),
            decapsulation_key_ok: |dk| $module::DecapsulationKey::unchecked_from_slice(dk).is_ok(),
        }
    };
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: orion-ml-kem-acvp encapdecap <prompt.json>");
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
    if mode != "encapdecap" {
        return Err(format!("unknown mode {mode}"));
    }
    let text = std::fs::read_to_string(prompt_path).map_err(|e| format!("read prompt: {e}"))?;
    let prompt: Value = serde_json::from_str(&text).map_err(|e| format!("decode prompt: {e}"))?;

    let mut groups = Vec::new();
    for group in list(&prompt, "testGroups")? {
        let kem = kem_for(field(group, "parameterSet")?)?;
        let mut tests = Vec::new();
        for test in list(group, "tests")? {
            let result = answer(&kem, group, test)
                .map_err(|e| format!("tgId {} tcId {}: {e}", group["tgId"], test["tcId"]))?;
            tests.push(result);
        }
        groups.push(json!({"tgId": group["tgId"], "tests": tests}));
    }
    Ok(json!({"vsId": prompt["vsId"], "testGroups": groups}))
}

fn kem_for(parameter_set: &str) -> Result<Kem, String> {
    match parameter_set {
        "ML-KEM-512" => Ok(kem!(mlkem512)),
        "ML-KEM-768" => Ok(kem!(mlkem768)),
        "ML-KEM-1024" => Ok(kem!(mlkem1024)),
        other => Err(format!("unknown parameterSet {other}")),
    }
}

fn answer(kem: &Kem, group: &Value, test: &Value) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    match field(group, "function")? {
        "encapsulation" => {
            let (c, k) = (kem.encapsulate)(&bytes(test, "ek")?, &bytes(test, "m")?)?;
            Ok(json!({"tcId": tc_id, "c": hex::encode(c), "k": hex::encode(k)}))
        }
        "decapsulation" => {
            let c = bytes(test, "c")?;
            let k = if group["keyFormat"] == "seed" {
                let mut seed = bytes(test, "d")?;
                seed.extend(bytes(test, "z")?);
                (kem.decapsulate_from_seed)(&seed, &c)?
            } else {
                (kem.decapsulate)(&bytes(test, "dk")?, &c)?
            };
            Ok(json!({"tcId": tc_id, "k": hex::encode(k)}))
        }
        "encapsulationKeyCheck" => Ok(json!({
            "tcId": tc_id,
            "testPassed": (kem.encapsulation_key_ok)(&bytes(test, "ek")?),
        })),
        "decapsulationKeyCheck" => Ok(json!({
            "tcId": tc_id,
            "testPassed": (kem.decapsulation_key_ok)(&bytes(test, "dk")?),
        })),
        other => Err(format!("unknown function {other}")),
    }
}

fn list<'a>(value: &'a Value, name: &str) -> Result<&'a Vec<Value>, String> {
    value[name].as_array().ok_or_else(|| format!("missing {name}"))
}

fn field<'a>(value: &'a Value, name: &str) -> Result<&'a str, String> {
    value[name].as_str().ok_or_else(|| format!("missing {name}"))
}

fn bytes(value: &Value, name: &str) -> Result<Vec<u8>, String> {
    hex::decode(field(value, name)?).map_err(|e| format!("decode {name}: {e}"))
}
