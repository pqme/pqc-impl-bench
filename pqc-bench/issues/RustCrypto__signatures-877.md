---
instance_id: RustCrypto__signatures-877
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA to RustCrypto

## Problem Statement

The RustCrypto signatures workspace does not yet provide a complete ML-DSA implementation. Applications need interoperable key generation, signing, verification, and key serialization for ML-DSA-44, ML-DSA-65, and ML-DSA-87 through the existing Rust signature ecosystem.

Complete the `ml-dsa` crate for final FIPS 204, including deterministic and randomized signing, context handling, and integration with the `signature` traits. Preserve the crate's feature-controlled `no_std` support. Native HashML-DSA and an API accepting a precomputed message representative are not required by this change.

## Requirements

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
