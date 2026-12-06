//! ACVP driver for RustCrypto's ml-dsa crate (FIPS 204).
//!
//! Usage: ml-dsa-acvp keygen|siggen|sigver <prompt.json>
//!
//! Prints the ACVP response on stdout; any error exits non-zero. Signature
//! groups go through `sign_internal` / `verify_internal` on FIPS 204's M':
//! internal groups supply M' directly, external pure groups build
//! M' = 0 || |ctx| || ctx || M, and pre-hash groups build FIPS 204 Algorithm
//! 4's M' = 1 || |ctx| || ctx || OID || PH(M) here, because the crate exposes
//! no HashML-DSA entry point. Only the input differs; the signing primitive is
//! the same one the other groups use. Precomputed-mu groups are not answered:
//! no entry point accepts a ready-made message representative.

use sha2::Digest;
use sha3::digest::{ExtendableOutput, XofReader};
use ml_dsa::{
    EncodedSignature, EncodedSigningKey, EncodedVerifyingKey, KeyGen, MlDsa44, MlDsa65, MlDsa87,
    MlDsaParams, Signature, SigningKey, VerifyingKey, B32,
};
use serde_json::{json, Value};

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 3 {
        eprintln!("usage: ml-dsa-acvp keygen|siggen|sigver <prompt.json>");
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
        if !supported(mode, group) {
            continue;
        }
        let parameter_set = field(group, "parameterSet")?;
        let mut tests = Vec::new();
        for test in list(group, "tests")? {
            let result = match parameter_set {
                "ML-DSA-44" => answer::<MlDsa44>(mode, group, test),
                "ML-DSA-65" => answer::<MlDsa65>(mode, group, test),
                "ML-DSA-87" => answer::<MlDsa87>(mode, group, test),
                other => Err(format!("unknown parameterSet {other}")),
            }
            .map_err(|e| format!("tgId {} tcId {}: {e}", group["tgId"], test["tcId"]))?;
            tests.push(result);
        }
        groups.push(json!({"tgId": group["tgId"], "tests": tests}));
    }
    Ok(json!({"vsId": prompt["vsId"], "testGroups": groups}))
}

fn supported(mode: &str, group: &Value) -> bool {
    mode == "keygen" || group["externalMu"] != true
}

/// PH(M) and the final arc of the hash function's OID (FIPS 204 Algorithm 4).
/// The SHAKE output lengths are fixed by the standard at 256 and 512 bits.
fn pre_hash(hash_alg: &str, message: &[u8]) -> Result<(Vec<u8>, u8), String> {
    fn xof<X: ExtendableOutput + Default>(message: &[u8], len: usize) -> Vec<u8> {
        let mut hasher = X::default();
        hasher.update(message);
        let mut out = vec![0u8; len];
        hasher.finalize_xof().read(&mut out);
        out
    }
    Ok(match hash_alg {
        "SHA2-256" => (sha2::Sha256::digest(message).to_vec(), 1),
        "SHA2-384" => (sha2::Sha384::digest(message).to_vec(), 2),
        "SHA2-512" => (sha2::Sha512::digest(message).to_vec(), 3),
        "SHA2-224" => (sha2::Sha224::digest(message).to_vec(), 4),
        "SHA2-512/224" => (sha2::Sha512_224::digest(message).to_vec(), 5),
        "SHA2-512/256" => (sha2::Sha512_256::digest(message).to_vec(), 6),
        "SHA3-224" => (sha3::Sha3_224::digest(message).to_vec(), 7),
        "SHA3-256" => (sha3::Sha3_256::digest(message).to_vec(), 8),
        "SHA3-384" => (sha3::Sha3_384::digest(message).to_vec(), 9),
        "SHA3-512" => (sha3::Sha3_512::digest(message).to_vec(), 10),
        "SHAKE-128" => (xof::<sha3::Shake128>(message, 32), 11),
        "SHAKE-256" => (xof::<sha3::Shake256>(message, 64), 12),
        other => return Err(format!("unsupported hashAlg {other}")),
    })
}

fn answer<P: MlDsaParams>(mode: &str, group: &Value, test: &Value) -> Result<Value, String> {
    let tc_id = &test["tcId"];
    if mode == "keygen" {
        let seed = B32::try_from(bytes(test, "seed")?.as_slice())
            .map_err(|_| "seed must be 32 bytes".to_string())?;
        let pair = P::key_gen_internal(&seed);
        return Ok(json!({
            "tcId": tc_id,
            "pk": hex::encode(pair.verifying_key.encode().as_slice()),
            "sk": hex::encode(pair.signing_key.encode().as_slice()),
        }));
    }

    let internal = group["signatureInterface"] == "internal";
    let message = bytes(test, "message")?;
    let context = if internal { Vec::new() } else { bytes(test, "context")? };
    let context_length =
        u8::try_from(context.len()).map_err(|_| "context longer than 255 bytes".to_string())?;
    let pre_hashed: Vec<u8>;
    let header = [0u8, context_length];
    let message_parts: Vec<&[u8]> = if internal {
        vec![&message]
    } else if group["preHash"] == "preHash" {
        let hash_alg = test["hashAlg"].as_str().ok_or("missing hashAlg")?;
        let (digest, oid) = pre_hash(hash_alg, &message)?;
        // DER object identifier 2.16.840.1.101.3.4.2.<oid>.
        let mut buffer = vec![1u8, context_length];
        buffer.extend_from_slice(&context);
        buffer.extend_from_slice(&[0x06, 0x09, 0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02]);
        buffer.push(oid);
        buffer.extend_from_slice(&digest);
        pre_hashed = buffer;
        vec![&pre_hashed]
    } else {
        vec![&header, &context, &message]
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
        let signature = SigningKey::<P>::decode(&encoded).sign_internal(&message_parts, &rnd);
        return Ok(json!({"tcId": tc_id, "signature": hex::encode(signature.encode().as_slice())}));
    }

    let passed = verify::<P>(&bytes(test, "pk")?, &message_parts, &bytes(test, "signature")?);
    Ok(json!({"tcId": tc_id, "testPassed": passed}))
}

/// A key or signature that does not decode cannot verify.
fn verify<P: MlDsaParams>(pk: &[u8], message_parts: &[&[u8]], signature: &[u8]) -> bool {
    let (Ok(pk), Ok(signature)) = (
        EncodedVerifyingKey::<P>::try_from(pk),
        EncodedSignature::<P>::try_from(signature),
    ) else {
        return false;
    };
    let Some(signature) = Signature::<P>::decode(&signature) else {
        return false;
    };
    VerifyingKey::<P>::decode(&pk).verify_internal(message_parts, &signature)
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
