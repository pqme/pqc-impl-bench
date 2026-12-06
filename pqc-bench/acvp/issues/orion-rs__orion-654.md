---
instance_id: orion-rs__orion-654
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA signatures to Orion

## Problem Statement

Orion needs standardized digital signatures for applications using its cryptography APIs. Add ML-DSA-44, ML-DSA-65, and ML-DSA-87 to the hazardous DSA API and expose ML-DSA-65 through the high-level `orion::signer` API.

Support deterministic and hedged signing, caller-supplied contexts, HashML-DSA with the declared hash choices, and signing or verifying a precomputed 64-byte message representative. Preserve encoding validation and secret-handling behavior. Classical signature implementations and hybrid post-quantum/classical combiners are outside this change.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- ML-DSA-44, ML-DSA-65 and ML-DSA-87 are available through Orion's hazardous
  DSA API, each as its own parameter-set module.

- For each parameter set, a 32-byte seed deterministically produces the complete FIPS 204 signing and verifying key encodings.

- Signing with an explicitly supplied 32-byte `rnd` produces the FIPS 204 signature for the key, message, and context. All-zero `rnd` selects deterministic signing; hedged signing obtains fresh randomness.

- Signing and verification support caller-supplied contexts and return the FIPS 204 result for the key, message, and context.

- HashML-DSA signing and verification use the explicitly selected hash choice from Interface; the hash is not inferred from the message.

- Signing and verification are also available over a precomputed 64-byte message
  representative `mu`, the standard's `ML-DSA.Sign_internal` /
  `ML-DSA.Verify_internal` entry taken with the representative already computed.

- Each parameter set reports the signing-key, verifying-key and signature sizes
  the standard defines for it.

- A high-level `orion::signer` API offers signature creation and verification
  using ML-DSA-65.

- Verifying-key, signing-key and signature import rejects an encoding of the
  wrong length, and signature verification rejects a signature whose hint
  encoding is malformed rather than panicking.

- Signing and verification handle the supplied C2SP/Wycheproof positive and negative cases, including seeded and unseeded signing inputs.

- Secret seeds, signing keys, explicit signing randomness and temporary secret
  material are cleared when no longer needed, and secret comparisons do not
  introduce data-dependent equality behaviour.

- The family works under the supported feature and platform configurations including `no_std`.

- `secure_rand_bytes` propagates a randomness failure as an error rather than
  panicking, so the hedged signing path has no panicking dependency.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### mldsa44 / mldsa65 / mldsa87

Kind: module_family
Location: src/hazardous/dsa/ml_dsa/

The following exact public module paths are required:

```rust
orion::hazardous::dsa::mldsa44
orion::hazardous::dsa::mldsa65
orion::hazardous::dsa::mldsa87
```

Each module exposes parameter-set-specific versions of these public types, and
the shared seed, randomness and pre-hash types:

```rust
Seed              // = Secret<MlDsaSeed>,            32 bytes
ExplicitRandom    // = Secret<MlDsaExplicitRandom>,  32 bytes
SigningKey
VerifyingKey
Signature
KeyPair
PreHash
```

### KeyPair / SigningKey / VerifyingKey

Kind: method_family
Location: src/hazardous/dsa/ml_dsa/

Key construction, signing and verification have these signatures in each parameter-set module:

```rust
impl From<[u8; SEED_SIZE]> for Seed;
impl From<[u8; RAND_SIZE]> for ExplicitRandom;

impl ExplicitRandom {
    /// FIPS 204's deterministic `rnd`, which is all zero bytes.
    pub fn deterministic() -> Self;
}

impl KeyPair {
    pub fn new(seed: Seed) -> Result<Self, UnknownCryptoError>;
    pub fn seed(&self) -> &Seed;
}

impl KP<..> for KeyPair {
    fn private(&self) -> &SigningKey;
    fn public(&self) -> &VerifyingKey;
}

impl SigningKey {
    pub fn sign_with_rnd(
        &self,
        m: &[u8],
        ctx: &[u8],
        rnd: &ExplicitRandom,
    ) -> Result<Signature, UnknownCryptoError>;
    pub fn sign_deterministic(&self, m: &[u8], ctx: &[u8]) -> Result<Signature, UnknownCryptoError>;
    pub fn sign_prehash_with_rnd(
        &self,
        m: &[u8],
        ctx: &[u8],
        ph: &PreHash,
        rnd: &ExplicitRandom,
    ) -> Result<Signature, UnknownCryptoError>;
    /// Same pre-hash operation with rnd fixed to 32 zero bytes.
    pub fn sign_prehash_deterministic(
        &self,
        m: &[u8],
        ctx: &[u8],
        ph: &PreHash,
    ) -> Result<Signature, UnknownCryptoError>;
    /// `mu` is `H(BytesToBits(tr) || M', 64)`, FIPS 204 Algorithm 7.
    pub fn sign_external_mu_with_rnd(
        &self,
        mu: &[u8],
        rnd: &ExplicitRandom,
    ) -> Result<Signature, UnknownCryptoError>;
}

impl VerifyingKey {
    pub fn verify(&self, m: &[u8], ctx: &[u8], sig: &Signature) -> Result<(), UnknownCryptoError>;
    pub fn verify_prehash(
        &self,
        m: &[u8],
        ctx: &[u8],
        sig: &Signature,
        ph: &PreHash,
    ) -> Result<(), UnknownCryptoError>;
    pub fn verify_external_mu(&self, mu: &[u8], sig: &Signature) -> Result<(), UnknownCryptoError>;
}

impl TryFrom<&SigningKey> for VerifyingKey;
```

`SigningKey`, `VerifyingKey` and `Signature` are importable from bytes through
`TryFrom<&[u8]>`, which rejects an encoding of the wrong length. `SigningKey`
and `Seed` expose their bytes through `unprotected_as_ref()`; `VerifyingKey` and
`Signature` expose their encodings through `AsRef<[u8]>`.

`KeyPair::new(seed)` derives the complete key pair deterministically from the 32-byte seed.
`sign_with_rnd(m, ctx, rnd)` is `ML-DSA.Sign(sk, M, ctx)` with the per-signature
randomness supplied rather than drawn, and `sign_external_mu_with_rnd(mu, rnd)`
is `ML-DSA.Sign_internal` entered with the message representative already
computed — it accepts exactly 64 bytes and rejects any other length.
`verify_external_mu` is the matching verification entry.
`sign_prehash_deterministic(m, ctx, ph)` must be equivalent to
`sign_prehash_with_rnd(m, ctx, ph, &ExplicitRandom::deterministic())`.
Provide this convenience method alongside the explicitly randomized signing method.

### PreHash

Kind: enum
Location: src/hazardous/dsa/ml_dsa/internal/prehash.rs

`PreHash` selects the pre-hash function for HashML-DSA. It has these nine
variants, and no others:

```rust
PreHash::SHA256  | PreHash::SHA384   | PreHash::SHA512
PreHash::SHA3_224 | PreHash::SHA3_256 | PreHash::SHA3_384 | PreHash::SHA3_512
PreHash::SHAKE128 | PreHash::SHAKE256
```

### Encoding sizes

Kind: constant_family
Location: src/hazardous/dsa/ml_dsa/

Each parameter-set module exposes `SIGNING_KEY_SIZE`, `VERIFYING_KEY_SIZE` and
`SIGNATURE_SIZE` with the values below, alongside the shared `SEED_SIZE` and
`RAND_SIZE`, both 32:

| Parameter set | Signing key | Verifying key | Signature |
| --- | ---: | ---: | ---: |
| ML-DSA-44 | 2560 | 1312 | 2420 |
| ML-DSA-65 | 4032 | 1952 | 3309 |
| ML-DSA-87 | 4896 | 2592 | 4627 |

### signer

Kind: module
Location: src/high_level/signer.rs

The high-level API is `orion::signer`, built on ML-DSA-65.

### orion::hazardous::dsa::ml_dsa_internal

Kind: module
Location: src/hazardous/dsa/mod.rs

Expose the public module `orion::hazardous::dsa::ml_dsa_internal` with three
submodules: `mldsa44`, `mldsa65`, and `mldsa87`. Each provides these byte-oriented
operations using `orion::errors::UnknownCryptoError`:

```rust
pub fn sign_internal(
    sk: &[u8], mprime: &[u8], rnd: &[u8; 32],
) -> Result<[u8; SIGNATURE_SIZE], UnknownCryptoError>;
pub fn verify_internal(
    pk: &[u8], mprime: &[u8], signature: &[u8],
) -> Result<(), UnknownCryptoError>;
```

`SIGNATURE_SIZE` in these signatures denotes the fixed array length for the
submodule: 2420 for `mldsa44`, 3309 for `mldsa65`, and 4627 for `mldsa87`.
No exported constant with that name is required. Keys and signatures use the
standard FIPS 204 encodings. `mprime` is the complete internal message: consume
it unchanged, without adding context or prehash encoding. Signing uses the
supplied 32-byte randomness. Malformed keys or signatures and invalid
signatures return an error; successful verification returns `Ok(())`.

This API permits callers to prepare prehash input when a native `PreHash`
variant is unavailable. Preserve the native prehash and supplied-message-
representative APIs. Internal key types, generic parameters, and storage layout
are implementation choices; no high-level signing behavior changes are required.
