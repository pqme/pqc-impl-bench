---
instance_id: vlang__v-26711
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA to V

## Problem Statement

V's cryptography library lacks a native standardized ML-DSA signature implementation. Applications need key generation, signing, verification, and key serialization for ML-DSA-44, ML-DSA-65, and ML-DSA-87.

Add the `x.crypto.mldsa` module with deterministic and randomized signing, pure and prehash modes, explicit contexts, and the declared message-representative operations. Provide the streaming SHAKE support it requires and retain license attribution. JWT or other application-protocol integration is not required by this module change.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- The `x.crypto.mldsa` module supports the ML-DSA-44, ML-DSA-65, and ML-DSA-87 parameter sets defined by FIPS 204.

- For each parameter set, a supplied 32-byte seed deterministically produces the final FIPS 204 public key and corresponding private key.

- Deterministic signing produces the FIPS 204 signature for the supplied key, message, and context, and verification accepts the matching signature.

- Verification returns false for a signature with a modified byte, for a different message, and for a different context, for each parameter set.

- A public key reconstructed from its raw bytes compares equal to the original and successfully verifies a signature created by the corresponding private key, for each parameter set.

- A private key reconstructed from its exported 32-byte seed compares equal to the original, for each parameter set.

- Prehash signing and verification support the SHA-2, SHA-3, and SHAKE choices declared in Interface; pure-mode verification rejects a prehash signature.

- Conversion into and out of the field's Montgomery representation preserves representative zero, ordinary, and boundary values; field addition, subtraction, and multiplication produce the expected modular results.

- Applying the forward and inverse number-theoretic transforms preserves a representative polynomial, and multiplication in the transform domain produces the expected polynomial product.

- Power-of-two decomposition recombines to the original representative field values.

- Random key generation and randomized signing obtain fresh cryptographic randomness, while deterministic signing remains available explicitly.

- Raw public keys and FIPS 204 semi-expanded private keys can be imported with their lengths and encodings validated; inconsistent semi-expanded private-key material is rejected.

- Pure and pre-hash signing reject context strings longer than 255 bytes.

- Signing terminates with an error instead of looping indefinitely if rejection sampling cannot converge.

- Public APIs report the standard seed, public-key, private-key, and signature sizes for each parameter set.

- The streaming SHAKE128 and SHAKE256 API agrees with the existing one-shot functions for incremental input and output, supports output spanning multiple blocks, can be reset and reused, rejects writes after output begins, and cannot be directly initialized in an invalid state.

- Third-party license attribution remains present.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### Kind / PreHash / SignerOpts

Kind: type_family
Location: vlib/x/crypto/mldsa/

The implementation is exposed through this exact module path:

```v
import x.crypto.mldsa
```

The parameter-set and signing-option types include these declarations:

```v
pub enum Kind {
    ml_dsa_44
    ml_dsa_65
    ml_dsa_87
}

pub enum PreHash {
    none
    sha2_224
    sha2_256
    sha2_384
    sha2_512
    sha2_512_224
    sha2_512_256
    sha3_224
    sha3_256
    sha3_384
    sha3_512
    shake_128
    shake_256
}

@[params]
pub struct SignerOpts {
pub:
    context       string
    deterministic bool
    prehash       PreHash
}
```

### PrivateKey / PublicKey

Kind: method_family
Location: vlib/x/crypto/mldsa/

Key construction, serialization, signing and verification expose these public methods:

```v
pub fn PrivateKey.from_seed(seed []u8, kind Kind) !PrivateKey
pub fn PublicKey.from_bytes(raw []u8, kind Kind) !PublicKey
pub fn (sk &PrivateKey) public_key() &PublicKey
pub fn (sk &PrivateKey) seed() []u8
pub fn (sk &PrivateKey) equal(other &PrivateKey) bool
pub fn (sk &PrivateKey) sign(msg []u8, opts SignerOpts) ![]u8
pub fn (pk &PublicKey) bytes() []u8
pub fn (pk &PublicKey) equal(other &PublicKey) bool
pub fn (pk &PublicKey) verify(msg []u8, sig []u8, opts SignerOpts) !bool
```

### Key encodings and precomputed message representatives

Kind: api_family
Location: vlib/x/crypto/mldsa/

Key import and export, and signing or verifying a precomputed message representative, use these public declarations:

```v
pub fn PrivateKey.from_bytes(raw []u8, kind Kind) !PrivateKey
pub fn (sk &PrivateKey) bytes() []u8
pub fn (sk &PrivateKey) sign_mu(mu []u8, rnd []u8) ![]u8
pub fn (pk &PublicKey) tr() []u8
pub fn (pk &PublicKey) verify_mu(mu []u8, sig []u8) !bool
pub fn compute_mu(tr []u8, msg []u8, context string) [64]u8
pub fn compute_mu_prehash(tr []u8, msg []u8, context string, ph PreHash) [64]u8
```

`PrivateKey.from_seed` is FIPS 204 `ML-DSA.KeyGen_internal` on the 32-byte seed. `PublicKey.bytes` returns the `pkEncode` encoding, `PrivateKey.bytes` returns the `skEncode` semi-expanded encoding, and `PrivateKey.from_bytes` imports that encoding. `PublicKey.tr` returns the 64-byte `tr = H(pk, 64)`. `compute_mu` returns `mu = H(tr || 0x00 || |ctx| || ctx || msg, 64)`, and `compute_mu_prehash` returns `mu = H(tr || 0x01 || |ctx| || ctx || OID || PH(msg), 64)` for the selected hash. `sign_mu` runs `ML-DSA.Sign_internal` on a 64-byte `mu` with the supplied 32-byte `rnd`; an all-zero `rnd` gives the deterministic variant. `verify_mu` runs `ML-DSA.Verify_internal` on a 64-byte `mu`.

### Internal arithmetic interfaces

Kind: type_and_function_family
Location: vlib/x/crypto/mldsa/

Provide the following module-local declarations. They need not be public outside
`x.crypto.mldsa`:

```v
const q = u32(8380417)
const n = 256
const d = 13

type FieldElement = u32
type RingElement = [256]u32
type NttElement = [256]u32

fn field_to_montgomery(a u32) !FieldElement
fn field_from_montgomery(a FieldElement) u32
fn field_add(a FieldElement, b FieldElement) FieldElement
fn field_sub(a FieldElement, b FieldElement) FieldElement
fn field_montgomery_mul(a FieldElement, b FieldElement) FieldElement
fn ntt(f_ RingElement) NttElement
fn inverse_ntt(f_ NttElement) RingElement
fn ntt_mul(a NttElement, b NttElement) NttElement
fn power2_round(r FieldElement) (u16, FieldElement)
```

`FieldElement` holds a field element modulo `q` in the module's internal
representation. `field_to_montgomery` converts an ordinary residue in `[0, q)` to
that representation and may return an error; `field_from_montgomery` converts back
and returns the ordinary residue in `[0, q)`. Addition, subtraction, and
multiplication take and return that representation and implement the
corresponding field operation modulo `q`.
The helper names are compatibility names; they do not require a particular
reduction algorithm or numeric representation. Any consistent representation
meeting these conversion and arithmetic contracts is acceptable.

`RingElement` contains 256 coefficients as `FieldElement` values.
`ntt` and `inverse_ntt` perform the FIPS 204 forward and inverse transforms,
preserving that representation; `NttElement` contains the transform-domain
coefficients. `ntt_mul` multiplies two transform-domain elements so that applying
`inverse_ntt` yields their polynomial product modulo `X^256 + 1` and `q`.

`power2_round` performs FIPS 204 Power2Round with `d = 13`. It returns the high
part as an ordinary `u16` and the low part as a `FieldElement`; the parts
recombine to the input modulo `q`.

### Encoded sizes

Kind: encoding_contract
Location: vlib/x/crypto/mldsa/

The standard encoded sizes are:

| Parameter set | Seed | Public key | Semi-expanded private key | Signature |
| --- | ---: | ---: | ---: | ---: |
| ML-DSA-44 | 32 | 1312 | 2560 | 2420 |
| ML-DSA-65 | 32 | 1952 | 4032 | 3309 |
| ML-DSA-87 | 32 | 2592 | 4896 | 4627 |
