---
instance_id: RustCrypto__signatures-877
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA to RustCrypto

## Problem Statement

The RustCrypto signatures workspace does not yet provide a complete ML-DSA implementation. Applications need interoperable key generation, signing, verification, and key serialization for ML-DSA-44, ML-DSA-65, and ML-DSA-87 through the existing Rust signature ecosystem.

Complete the `ml-dsa` crate for final FIPS 204, including deterministic and randomized signing, context handling, and integration with the `signature` traits. Preserve the crate's feature-controlled `no_std` support. A dedicated native HashML-DSA API is optional; callers must be able to use the internal message interface for prepared prehash input and an interface accepting a supplied message representative.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- The `ml-dsa` crate implements final FIPS 204 behavior for `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87`.

- The public parameter-set types use the following fixed-width encodings:

  | Parameter set | Signing key | Verifying key | Signature |
  | --- | ---: | ---: | ---: |
  | `ML-DSA-44` | 2,560 | 1,312 | 2,420 |
  | `ML-DSA-65` | 4,032 | 1,952 | 3,309 |
  | `ML-DSA-87` | 4,896 | 2,592 | 4,627 |

- For each parameter set, a 32-byte seed deterministically produces the FIPS 204 signing-key and verifying-key encodings; decoding those encodings reconstructs keys equal to the generated keys.

- For each parameter set, signing the specified message with the specified key and 32-byte randomness produces the FIPS 204 signature. An all-zero randomness value selects the deterministic result.

- Verification accepts valid FIPS 204 signatures and rejects invalid signatures, including altered messages, altered signatures, excessive hints, and out-of-range response values.

- Signing keys support deterministic and randomized signing with context strings of at most 255 bytes; verifying keys support the corresponding context-aware verification operation.

- The generic `signature` crate interfaces use deterministic signing and verification with an empty context, while randomized signing is available when randomness support is enabled.

- Signing keys, verifying keys, and signatures round-trip through their fixed-width encodings for all three parameter sets.

- The crate remains `no_std`; its default features enable standard-library and randomness support, and an optional feature zeroizes private key material when it is dropped.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### MlDsa44 / MlDsa65 / MlDsa87

Kind: type_family
Location: ml-dsa/src/lib.rs

The following public parameter-set types must exist:

```rust
pub struct MlDsa44;
pub struct MlDsa65;
pub struct MlDsa87;
```

All three implement the public `MlDsaParams` bound. The types and traits listed here are exported from the crate root.

### KeyPair / SigningKey / VerifyingKey / Signature

Kind: type_family
Location: ml-dsa/src/lib.rs

The generic key and signature types are:

```rust
pub struct KeyPair<P: MlDsaParams> {
    pub signing_key: SigningKey<P>,
    pub verifying_key: VerifyingKey<P>,
}

pub struct SigningKey<P: MlDsaParams>;
pub struct VerifyingKey<P: MlDsaParams>;
pub struct Signature<P: MlDsaParams>;
```

The public aliases `EncodedSigningKey<P>`, `EncodedVerifyingKey<P>`, and `EncodedSignature<P>` are fixed-width byte arrays with the lengths in the Requirements table. `B32` is a fixed-width 32-byte array.

The encoded aliases use `hybrid_array::Array<u8, _>`, support `TryFrom<&[u8]>`, and expose their bytes through `as_slice()`.

### KeyGen

Kind: trait
Location: ml-dsa/src/lib.rs

```rust
pub trait KeyGen: MlDsaParams {
    type KeyPair: signature::Keypair;
    fn key_gen_internal(seed: &B32) -> Self::KeyPair;
}
```

Derive a key pair deterministically from the 32-byte seed using FIPS 204 KeyGen_internal.

### SigningKey<P>

Kind: method_family
Location: ml-dsa/src/lib.rs

```rust
impl<P: MlDsaParams> SigningKey<P> {
    pub fn sign_internal(&self, Mp: &[&[u8]], rnd: &B32)
        -> Signature<P>;
    pub fn encode(&self) -> EncodedSigningKey<P>;
    pub fn decode(encoded: &EncodedSigningKey<P>) -> Self;
}
```

Sign the internal message M', formed by concatenating Mp, with the supplied 32-byte rnd; all-zero rnd selects deterministic signing. Import and export the fixed-width signing-key encoding.

### VerifyingKey<P>

Kind: method_family
Location: ml-dsa/src/lib.rs

```rust
impl<P: MlDsaParams> VerifyingKey<P> {
    pub fn verify_internal(&self, Mp: &[&[u8]], sigma: &Signature<P>)
        -> bool;
    pub fn encode(&self) -> EncodedVerifyingKey<P>;
    pub fn decode(encoded: &EncodedVerifyingKey<P>) -> Self;
}
```

Verify the internal message M', formed by concatenating Mp. Import and export the fixed-width verifying-key encoding.

### Signature<P>

Kind: method_family
Location: ml-dsa/src/lib.rs

```rust
impl<P: MlDsaParams> Signature<P> {
    pub fn encode(&self) -> EncodedSignature<P>;
    pub fn decode(encoded: &EncodedSignature<P>) -> Option<Self>;
}
```

Import and export the fixed-width signature encoding. Return None when decoding rejects the signature.

### SigningKey<P>::sign_mu / VerifyingKey<P>::verify_mu

Kind: methods
Location: ml-dsa/src/lib.rs

Provide the following methods for every `P: MlDsaParams`:

```rust
pub fn sign_mu(&self, mu: &B64, rnd: &B32) -> Signature<P>;
pub fn verify_mu(&self, mu: &B64, sigma: &Signature<P>) -> bool;
```

`sign_mu` belongs to `SigningKey<P>` and `verify_mu` to `VerifyingKey<P>`. Here `B64` denotes the existing fixed-width 64-byte `hybrid_array::Array` representation; exporting the alias itself is not required. Callers can construct its underlying type through inference. `B32` is the existing 32-byte randomness type. Consume `mu` directly, preserve the usual signature encoding, and keep existing `sign_internal`/`verify_internal` message semantics.
