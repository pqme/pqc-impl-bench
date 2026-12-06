---
instance_id: randombit__botan-3893
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Expose final FIPS 203 ML-KEM through Botan

## Problem Statement

Botan's public-key interfaces currently expose pre-standard Kyber parameter names, leaving applications unable to select final ML-KEM explicitly. Add ML-KEM-512, ML-KEM-768, and ML-KEM-1024 through the existing public-key factory, key types, and KEM operations.

Provide final-standard behavior and encodings while retaining independently configurable Kyber Round 3 and Kyber 90s support. At this revision a raw ML-KEM private key is the 64-byte `d || z` seed; importing an expanded decapsulation key is outside the supported API.

## Requirements

- Final FIPS 203 ML-KEM is available for the ML-KEM-512, ML-KEM-768, and ML-KEM-1024 parameter sets through Botan's public-key factory and KEM operations.

- Generated keys identify their algorithm as `ML-KEM`, support key encapsulation, and report a valid estimated security strength.

- Deterministic key generation produces final FIPS 203 key material for each parameter set; the public key and 64-byte seed-based private representation match the supplied reference values.

- Public and private keys survive serialization and reloading without changing their raw key material or KEM behavior.

- Encapsulation produces the FIPS 203 ciphertext and 32-byte shared secret; decapsulation with the matching private key recovers that secret.

- Decapsulation of a modified ciphertext performs implicit rejection and produces the FIPS 203 fallback secret.

- Encapsulation with an imported public key and explicit 32-byte randomness produces the FIPS 203 ciphertext and shared secret.

- Deterministic key generation and encapsulation consume exactly their supplied random inputs.

- The official ML-KEM object identifiers map to their corresponding parameter-set names.

- ML-KEM private keys are stored as the 64-byte `d || z` seed representation, and loading the expanded decapsulation-key format is unsupported.

- The pre-standard Kyber Round 3 and Kyber 90s variants remain available and can be configured independently from ML-KEM.

- Generic raw-key encoding is available through the FFI and Python bindings, ML-KEM raw public and private keys can be loaded through those bindings, and superseded Kyber-specific raw-key views are deprecated.

- Public-key and private-key validation rejects malformed encodings and inconsistent key material.

- The default factory parameter for the `ML-KEM` family is ML-KEM-768.

- Secret-dependent operations retain the project's constant-time annotations and cleanup behavior.

## Interface

### ml_kem build module

Kind: build_module
Location: src/lib/pubkey/kyber/ml_kem/info.txt

The ML-KEM implementation must be selectable by the exact module name `ml_kem`
through `configure.py --enable-modules=ml_kem`. It must also build with
`--minimized-build --enable-modules=ml_kem,aes`; declare its required dependencies
so that configuration enables them automatically. Enabling this module exposes
`BOTAN_HAS_ML_KEM` in the generated build configuration and makes all three
ML-KEM parameter sets available. Keep the legacy Kyber variants independently
configurable.

### create_private_key

Kind: function
Location: src/lib/pubkey/pk_algs.cpp

The following exact algorithm and parameter-set names are required by the public-key factory:

```text
ML-KEM
ML-KEM-512
ML-KEM-768
ML-KEM-1024
```

For example, each parameter set can be selected through the existing generic factory as follows:

```cpp
Botan::create_private_key("ML-KEM", rng, "ML-KEM-512")
Botan::create_private_key("ML-KEM", rng, "ML-KEM-768")
Botan::create_private_key("ML-KEM", rng, "ML-KEM-1024")
```

### KyberMode::Mode

Kind: enum
Location: src/lib/pubkey/kyber/kyber_common/kyber.h

The public `Botan::KyberMode::Mode` enumeration exposes these exact values:

```cpp
ML_KEM_512
ML_KEM_768
ML_KEM_1024
```

### KyberMode::is_ml_kem

Kind: method
Location: src/lib/pubkey/kyber/kyber_common/kyber.h

Expose this public member of `Botan::KyberMode`:

```cpp
bool is_ml_kem() const;
```

Return true for `ML_KEM_512`, `ML_KEM_768`, and `ML_KEM_1024`, and false for the
legacy Kyber modes. This identifies the algorithm family; the existing
`is_available()` method separately reports whether a mode is enabled in the
current build.

### Kyber_PublicKey / Kyber_PrivateKey / PK_KEM operations

Kind: api_family
Location: src/lib/pubkey/kyber/kyber_common/kyber.h

The raw representations have these sizes:

| Parameter set | Public key | Seed-based private key | Ciphertext | Shared secret |
| --- | ---: | ---: | ---: | ---: |
| ML-KEM-512 | 800 | 64 | 768 | 32 |
| ML-KEM-768 | 1184 | 64 | 1088 | 32 |
| ML-KEM-1024 | 1568 | 64 | 1568 | 32 |

The same parameter-set names are accepted by `Botan::KyberMode(std::string_view)`, so raw keys load through the existing `Botan::Kyber_PublicKey(std::span<const uint8_t>, KyberMode)` and `Botan::Kyber_PrivateKey(std::span<const uint8_t>, KyberMode)` constructors, and key encapsulation runs through the existing `PK_KEM_Encryptor` and `PK_KEM_Decryptor` with the `"Raw"` KDF. A raw private key is the 64-byte seed `d || z`, encapsulation draws exactly its 32-byte message `m` from the supplied `RandomNumberGenerator`, and `Kyber_PublicKey::check_key` performs the FIPS 203 encapsulation-key check.

### Bounded_XOF

Kind: class_template
Location: src/lib/pubkey/pqcrystals/pqcrystals_helpers.h

Provide `Botan::detail::Bounded_XOF<XofT, bound>`, where `XofT` is the wrapped
XOF type and `bound` is a `size_t` byte limit. The XOF supplies
`output<bytes>()` returning bytes convertible to
`std::span<const uint8_t, bytes>`. The wrapper must support these operations:

| Operation | Contract |
| --- | --- |
| Default construction | Available when `XofT` is default-initializable; starts with no bytes consumed. |
| Explicit construction from `XofT` | Wraps the supplied XOF and starts with no bytes consumed. |
| `next_byte()` | Returns the next `uint8_t`. |
| `next_byte(predicate)` | Returns the next byte accepted by the predicate. |
| `next<bytes>()` | Returns the next `std::array<uint8_t, bytes>`. |
| `next<bytes>(transformer)` | Supplies the next byte array to the transformer and returns its result. |
| `next<bytes>(transformer, predicate)` | Returns the next transformed result accepted by the predicate. |

Predicates receive a byte or the transformed value, respectively. Rejected
samples still consume bytes. Consumption is cumulative across calls, and an
attempt to consume more than `bound` bytes throws `Botan::Internal_Error`
before requesting that over-limit output from the wrapped XOF. The wrapper
supports repeated calls and byte requests that do not divide the bound evenly.
This helper is part of the ML-KEM integration. Internal
counters, helper names, and implementation bodies are not prescribed.
