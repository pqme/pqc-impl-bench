---
instance_id: orion-rs__orion-431
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 203 ML-KEM to Orion

## Problem Statement

Orion needs final-standard ML-KEM support in its hazardous KEM API. Applications must be able to generate keys, encapsulate, and decapsulate using ML-KEM-512, ML-KEM-768, and ML-KEM-1024 with interoperable encodings.

Provide deterministic operations for callers with explicit seeds/randomness, random operations under the supported features, input validation, and implicit rejection of modified ciphertexts. Preserve `no_std` support and the existing secret-handling conventions. Expose the expanded private-key encoding through a byte accessor so callers can serialize and compare generated keys.

Support reproducible ML-KEM key generation, encapsulation, and decapsulation with explicit seeds or randomness and standard key encodings.

## Requirements

- ML-KEM-512, ML-KEM-768, and ML-KEM-1024 are available through Orion's hazardous KEM API.

- For each parameter set, the 64-byte seed `d || z` deterministically produces the FIPS 203 encapsulation and decapsulation keys.

- Encapsulation with an imported encapsulation key and explicit 32-byte randomness `m` produces the FIPS 203 ciphertext and 32-byte shared secret.

- A ciphertext produced by encapsulation decapsulates with the matching private key to the same shared secret.

- Decapsulation of a valid ciphertext with its corresponding private key returns the FIPS 203 shared secret.

- Decapsulation of a modified ciphertext performs implicit rejection and returns the FIPS 203 fallback shared secret.

- Randomized key generation and encapsulation use a cryptographically secure random source, while deterministic construction remains available for `no_std` and controlled testing.

- Validated key-pair construction confirms that a supplied seed and decapsulation key belong together, while direct decapsulation-key import remains clearly identified as providing only the FIPS 203 decapsulation-key checks.

- Encapsulation-key import rejects non-canonical encodings, including the supplied C2SP CCTV malformed-key corpus for all three parameter sets.

- Inputs with incorrect seed, key, ciphertext, shared-secret, or encapsulation-randomness lengths are rejected.

- Converting a decapsulation key to its corresponding encapsulation key preserves the expected public key, and ordinary encapsulation/decapsulation round trips produce equal shared secrets.

- Secret seeds, decapsulation keys, shared secrets, and temporary secret material are cleared when they are no longer needed, and secret comparisons do not introduce data-dependent equality behavior.

- For each ML-KEM parameter set, explicit 32-byte `d` and `z` inputs determine the complete FIPS 203 encapsulation and expanded decapsulation keys. Explicit 32-byte `m` determines encapsulation ciphertext and shared secret. These inputs may be supplied through the declared deterministic operations or a caller-controlled randomness source.

- Decapsulation must work with supplied expanded keys and keys reconstructed from `d || z`. Preserve FIPS 203 implicit rejection for invalid ciphertexts, encapsulation-key length and modulus checks, and decapsulation-key length and embedded-public-key-hash checks. Valid encodings must remain accepted; failed key checks must be observable by the caller.

## Interface

### mlkem512 / mlkem768 / mlkem1024

Kind: module_family
Location: src/hazardous/kem/ml_kem/

The following exact public module paths are required:

```rust
orion::hazardous::kem::mlkem512
orion::hazardous::kem::mlkem768
orion::hazardous::kem::mlkem1024
```

Each module exposes parameter-set-specific versions of these public types:

```rust
Seed
KeyPair
EncapsulationKey
DecapsulationKey
Ciphertext
SharedSecret
MlKem512 | MlKem768 | MlKem1024
```

### KeyPair / EncapsulationKey / DecapsulationKey

Kind: method_family
Location: src/hazardous/kem/ml_kem/

Key construction and KEM operations have these signatures in each parameter-set module:

```rust
impl Seed {
    pub fn from_slice(slice: &[u8]) -> Result<Self, UnknownCryptoError>;
}

impl TryFrom<&Seed> for KeyPair;

impl KeyPair {
    pub fn public(&self) -> &EncapsulationKey;
    pub fn private(&self) -> &DecapsulationKey;
}

impl EncapsulationKey {
    pub fn from_slice(slice: &[u8]) -> Result<Self, UnknownCryptoError>;
    pub fn encap_deterministic(
        &self,
        m: &[u8],
    ) -> Result<(SharedSecret, Ciphertext), UnknownCryptoError>;
}

impl DecapsulationKey {
    pub fn unchecked_from_slice(slice: &[u8]) -> Result<Self, UnknownCryptoError>;
    pub fn decap(&self, c: &Ciphertext) -> Result<SharedSecret, UnknownCryptoError>;
}

impl Ciphertext {
    pub fn from_slice(slice: &[u8]) -> Result<Self, UnknownCryptoError>;
}
```

### DecapsulationKey byte-slice equality

Kind: trait_implementation
Location: src/hazardous/kem/ml_kem/

In each of `mlkem512`, `mlkem768`, and `mlkem1024`, `DecapsulationKey`
implements `PartialEq<&[u8]>` in addition to key-to-key equality. Its equality
method has this signature:

```rust
fn eq(&self, other: &&[u8]) -> bool
```

Comparison with a byte slice checks the complete expanded FIPS 203
decapsulation-key encoding. Equal encodings compare equal; different contents
or lengths compare unequal. For equal-length inputs, comparison must be
constant-time with respect to the secret bytes. This contract also permits
comparing the reference returned by `KeyPair::private()` with a referenced
byte slice.

### Encoded sizes and byte access

Kind: encoding_contract
Location: src/hazardous/kem/ml_kem/

The parameter marker types expose `EK_SIZE`, `DK_SIZE`, `CIPHERTEXT_SIZE`, and `SHARED_SECRET_SIZE` with the values below. The seed column is the accepted seed length in bytes, not an additional exposed constant:

| Parameter set | Encapsulation key | Decapsulation key | Ciphertext | Shared secret | Seed |
| --- | ---: | ---: | ---: | ---: | ---: |
| ML-KEM-512 | 800 | 1632 | 768 | 32 | 64 |
| ML-KEM-768 | 1184 | 2400 | 1088 | 32 | 64 |
| ML-KEM-1024 | 1568 | 3168 | 1568 | 32 | 64 |

`Seed` holds `d || z`, and `KeyPair::try_from(&seed)` derives the complete key pair deterministically from `d` and `z`. `EncapsulationKey::from_slice` rejects an encapsulation key that fails the FIPS 203 section 7.2 input check, and `DecapsulationKey::unchecked_from_slice` rejects a decapsulation key that fails the section 7.3 input check. `encap_deterministic(m)` encapsulates deterministically using the supplied 32-byte `m` rather than drawing randomness, and `decap(c)` decapsulates, performing implicit rejection for a modified ciphertext. `SharedSecret` exposes its 32 bytes through `unprotected_as_bytes()`, and `EncapsulationKey` and `Ciphertext` expose their encodings through `AsRef<[u8]>`.

### DecapsulationKey::unprotected_as_bytes

Kind: method
Location: src/hazardous/kem/ml_kem/mlkem512.rs; src/hazardous/kem/ml_kem/mlkem768.rs; src/hazardous/kem/ml_kem/mlkem1024.rs

Each public parameter-set `DecapsulationKey` exposes:

```rust
pub fn unprotected_as_bytes(&self) -> &[u8];
```

Return a borrowed view of the complete expanded FIPS 203 decapsulation-key encoding (1632, 2400, or 3168 bytes), including for a key generated from `d || z`. The view is sensitive private-key material. It must agree with the encoding accepted by `unchecked_from_slice` and must not change key state or decapsulation behavior.
