---
instance_id: open-quantum-safe__liboqs-1919
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Replace draft ML-DSA with final FIPS 204 in liboqs

## Problem Statement

liboqs currently exposes draft ML-DSA implementations under both the `ML-DSA-*-ipd` names and the final-looking `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87` names. Applications selecting a standardized name therefore receive behavior from the initial public draft.

Make the `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87` registrations use final FIPS 204 implementations, remove the `-ipd` registrations, and preserve the separate Dilithium algorithms. Provide context-aware pure ML-DSA through the existing public signature API and retain the declared internal entry points needed by callers. Add supplied-`mu` signing and verification alongside the internal message operations. A dedicated native HashML-DSA API is optional because callers can prepare prehash input for the internal message operations.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- The final names `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87` select their corresponding final-standard parameter sets and entry points, rather than aliasing the draft registrations.

- Key generation, signing, and verification produce final FIPS 204 results, rather than initial-public-draft results, for the supplied seed, message, key, context, and signing randomness.

- Key generation derives the key pair from the standard's 32-byte seed, taken
  from the library's random-byte source so a caller can supply a fixed stream
  and obtain the expected key pair.

- Signing supports both the deterministic and the randomised (hedged) variants
  the standard defines. The per-signature randomness is drawn from the
  library's random-byte source, so a caller supplying a fixed stream obtains
  the expected signature; the deterministic variant is the one the standard
  specifies for an all-zero value.

- Signing and verification accept a caller-supplied context string, as the
  standard's external interface requires, and each parameter set advertises
  that it supports one.

- Each parameter set reports the public-key, secret-key and signature lengths
  the standard defines for it, along with its claimed security level.

- The build configuration can enable the family as a whole or each parameter
  set individually, and the optimised AVX2 backend stays selectable where the
  platform supports it.

- The three `ML-DSA-*-ipd` registrations are removed: from the algorithm
  identifier list, from the dispatch table, from the build configuration, and
  from the count of registered signature schemes.

- The pre-standard Dilithium algorithms remain registered and behave as before.

- The library's public header stays self-consistent: the number of advertised
  algorithms matches the identifiers actually registered.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### OQS_SIG ML-DSA API

Kind: api_family
Location: src/sig/ml_dsa/sig_ml_dsa.h; src/sig/sig.h

Each parameter set is exposed under its own identifier, following the library's
existing signature naming:

```c
#define OQS_SIG_alg_ml_dsa_44 "ML-DSA-44"
#define OQS_SIG_alg_ml_dsa_65 "ML-DSA-65"
#define OQS_SIG_alg_ml_dsa_87 "ML-DSA-87"
```

with per-parameter-set length constants and entry points, guarded by that
parameter set's build switch:

```c
#if defined(OQS_ENABLE_SIG_ml_dsa_44)
#define OQS_SIG_ml_dsa_44_length_public_key 1312
#define OQS_SIG_ml_dsa_44_length_secret_key 2560
#define OQS_SIG_ml_dsa_44_length_signature  2420
OQS_SIG *OQS_SIG_ml_dsa_44_new(void);
OQS_API OQS_STATUS OQS_SIG_ml_dsa_44_keypair(uint8_t *public_key, uint8_t *secret_key);
OQS_API OQS_STATUS OQS_SIG_ml_dsa_44_sign(uint8_t *signature, size_t *signature_len,
        const uint8_t *message, size_t message_len, const uint8_t *secret_key);
OQS_API OQS_STATUS OQS_SIG_ml_dsa_44_verify(const uint8_t *message, size_t message_len,
        const uint8_t *signature, size_t signature_len, const uint8_t *public_key);
OQS_API OQS_STATUS OQS_SIG_ml_dsa_44_sign_with_ctx_str(uint8_t *signature, size_t *signature_len,
        const uint8_t *message, size_t message_len, const uint8_t *ctx_str, size_t ctx_str_len,
        const uint8_t *secret_key);
OQS_API OQS_STATUS OQS_SIG_ml_dsa_44_verify_with_ctx_str(const uint8_t *message, size_t message_len,
        const uint8_t *signature, size_t signature_len, const uint8_t *ctx_str, size_t ctx_str_len,
        const uint8_t *public_key);
#endif
```

The lengths for the other two parameter sets are 1952 / 4032 / 3309 for
ML-DSA-65 and 2592 / 4896 / 4627 for ML-DSA-87, in the same order. The claimed
security levels are 2, 3 and 5.

Each `OQS_SIG_ml_dsa_*_new()` returns a populated handle: `method_name` set to
the identifier above, `alg_version` naming the upstream source, the claimed
security level, whether EUF-CMA and context strings are supported, the three
lengths, and the `keypair`, `sign`, `verify`, `sign_with_ctx_str` and
`verify_with_ctx_str` function pointers.

Applications use the library's ordinary public
interface — `OQS_SIG_new(name)` with one of the identifiers above, then the
handle's `keypair`, and `OQS_SIG_sign_with_ctx_str` /
`OQS_SIG_verify_with_ctx_str` for the external interface — and can supply deterministic seeds by installing a caller-provided random-byte source through the
library's existing custom random-byte hook. No new symbol is
needed for that: key generation must consume its 32-byte seed from that
source, and signing its 32 bytes of per-signature randomness.

### pqcrystals_ml_dsa_*_ref_*_internal

Kind: function_family
Location: src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-44_ref/sign.h; src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-65_ref/sign.h; src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-87_ref/sign.h

Expose the upstream reference implementation's internal entry points, below
the `OQS_SIG` layer, for direct linkage. They must exist with exactly these
names and signatures:

```c
int pqcrystals_ml_dsa_44_ref_signature_internal(uint8_t *sig, size_t *siglen,
        const uint8_t *m, size_t mlen,
        const uint8_t *pre, size_t prelen,
        const uint8_t rnd[32], const uint8_t *sk);
int pqcrystals_ml_dsa_44_ref_verify_internal(const uint8_t *sig, size_t siglen,
        const uint8_t *m, size_t mlen,
        const uint8_t *pre, size_t prelen,
        const uint8_t *pk);
```

and likewise `pqcrystals_ml_dsa_65_ref_*` and `pqcrystals_ml_dsa_87_ref_*` —
six symbols in all. They take the message bytes together with a prefix
and derive the message representative themselves — `mu = H(tr ‖ pre ‖ m)` —
rather than receiving it ready-made; `pre` is the context-string encoding the
caller has already assembled, empty for the internal interface.

### pqcrystals_ml_dsa_*_ref_*_extmu

Kind: functions
Location: src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-44_ref/sign.h; src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-65_ref/sign.h; src/sig/ml_dsa/pqcrystals-dilithium-standard_ml-dsa-87_ref/sign.h

Expose the following namespaced reference-implementation symbols, replacing `44` with `65` and `87` for the other parameter sets:

```c
int pqcrystals_ml_dsa_44_ref_signature_extmu(
    uint8_t *sig, size_t *siglen, const uint8_t mu[64],
    const uint8_t rnd[32], const uint8_t *sk);
int pqcrystals_ml_dsa_44_ref_verify_extmu(
    const uint8_t *sig, size_t siglen, const uint8_t mu[64],
    const uint8_t *pk);
```

Signing returns zero on success and sets `siglen`; verification returns zero for a valid signature and nonzero otherwise. Use the native key and signature encodings. Callers supply correctly sized buffers, including 64 bytes for `mu` and 32 for `rnd`; C array parameters do not carry runtime lengths. Existing public and internal message-based functions retain their behavior. A new public `OQS_SIG` algorithm identifier is not required.
