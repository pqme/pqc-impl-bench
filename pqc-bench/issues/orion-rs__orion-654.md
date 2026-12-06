---
instance_id: orion-rs__orion-654
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA signatures to Orion

## Problem Statement

Orion needs standardized digital signatures for applications using its cryptography APIs. Add ML-DSA-44, ML-DSA-65, and ML-DSA-87 to the hazardous DSA API and expose ML-DSA-65 through the high-level `orion::signer` API.

Support deterministic and hedged signing, caller-supplied contexts, HashML-DSA with the declared hash choices, and signing or verifying a precomputed 64-byte message representative. Preserve encoding validation and secret-handling behavior. Classical signature implementations and hybrid post-quantum/classical combiners are outside this change.

## Requirements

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
