---
instance_id: open-quantum-safe__liboqs-2175
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 205 SLH-DSA to liboqs

## Problem Statement

liboqs offers pre-standard SPHINCS+ but not standardized SLH-DSA. Applications need to select the FIPS 205 schemes through the normal signature registry with their own names, key/signature sizes, and build switches.

Add all twelve pure SLH-DSA parameter sets and the supported prehash combinations, including context-aware signing and verification through the library's signature API and build configuration. Keep the pre-standard SPHINCS+ algorithms registered and unchanged.

Support reproducible SLH-DSA key generation, signing, and verification with explicit seed and randomization inputs, internal-message inputs, and standard key encodings.

## Requirements

- The twelve pure parameter sets are registered: SHA-2 and SHAKE at the 128-, 192- and 256-bit security levels, each in the small and fast variants.

- The pre-hash parameter sets defined by the standard are registered as well: for each of the twelve pure sets, a variant for every approved message-digest function.

- Each registered parameter set reports the key and signature lengths the standard specifies for it, and advertises whether it supports signing with a context string.

- Each registered parameter set declares EUF-CMA security but not SUF-CMA: `euf_cma` is true and `suf_cma` is false.

- Each registered parameter set generates usable key pairs, signs and verifies messages with contexts of 0 to 255 bytes, rejects a signing request whose context string is longer than 255 bytes, and rejects signatures after the message is modified.

- The new family is selectable through the library's build configuration both as a whole and as individual parameter sets, and appears in the library's algorithm identifier list and dispatch table.

- The pre-existing SPHINCS+ algorithms remain registered and unchanged.

- For all twelve SHA-2/SHAKE SLH-DSA parameter sets, explicit `SK.seed`, `SK.prf`, and `PK.seed` inputs determine the FIPS 205 raw key encodings. Signing with supplied `opt_rand` must produce the standard signature. Deterministic signing uses `PK.seed` as `opt_rand`; randomized signing uses the supplied additional randomness.

- Preserve pure and supported prehash signing/verification with contexts of 0 to 255 bytes. Also expose signing and verification on already-encoded internal message bytes, without adding an external-message prefix. Accept valid signatures and reject invalid signatures across all twelve parameter sets. Expensive corpus execution may remain separate from ordinary unit tests, but these operations must remain available for that execution.

## Interface

### OQS_SIG SLH-DSA API

Kind: api_family
Location: src/sig/slh_dsa/sig_slh_dsa.h; src/sig/sig.h

Each parameter set is exposed under its own identifier, following the library's existing signature naming, for example:

```c
#define OQS_SIG_alg_slh_dsa_pure_shake_128s "SLH_DSA_PURE_SHAKE_128S"
#define OQS_SIG_alg_slh_dsa_pure_sha2_128s  "SLH_DSA_PURE_SHA2_128S"
#define OQS_SIG_alg_slh_dsa_sha2_256_prehash_shake_192f \
        "SLH_DSA_SHA2_256_PREHASH_SHAKE_192F"
#define OQS_SIG_alg_slh_dsa_shake_128_prehash_sha2_128s \
        "SLH_DSA_SHAKE_128_PREHASH_SHA2_128S"
```

with the usual per-algorithm entry points and length constants:

```c
OQS_SIG *OQS_SIG_slh_dsa_pure_shake_128s_new(void);
OQS_API OQS_STATUS OQS_SIG_slh_dsa_pure_shake_128s_keypair(
    uint8_t *public_key, uint8_t *secret_key);
OQS_API OQS_STATUS OQS_SIG_slh_dsa_pure_shake_128s_sign(
    uint8_t *signature, size_t *signature_len,
    const uint8_t *message, size_t message_len, const uint8_t *secret_key);
OQS_API OQS_STATUS OQS_SIG_slh_dsa_pure_shake_128s_verify(
    const uint8_t *message, size_t message_len,
    const uint8_t *signature, size_t signature_len, const uint8_t *public_key);
OQS_API OQS_STATUS OQS_SIG_slh_dsa_pure_shake_128s_sign_with_ctx_str(...);
OQS_API OQS_STATUS OQS_SIG_slh_dsa_pure_shake_128s_verify_with_ctx_str(...);

#define OQS_SIG_slh_dsa_pure_shake_128s_length_public_key 32
#define OQS_SIG_slh_dsa_pure_shake_128s_length_secret_key 64
#define OQS_SIG_slh_dsa_pure_shake_128s_length_signature  7856
```

Build selection follows the library's existing convention, so the family or a single parameter set can be requested:

```
-DOQS_MINIMAL_BUILD=SIG_slh_dsa
-DOQS_MINIMAL_BUILD=SIG_slh_dsa_pure_shake_128s
```

Pure identifiers are `SLH_DSA_PURE_<SET>` and pre-hash identifiers are `SLH_DSA_<HASH>_PREHASH_<SET>`. `<SET>` is the FIPS 205 parameter-set suffix upper-cased with `-` replaced by `_` (so `SHA2-128s` becomes `SHA2_128S`). `<HASH>` is exactly one of `SHA2_224`, `SHA2_256`, `SHA2_384`, `SHA2_512`, `SHA2_512_224`, `SHA2_512_256`, `SHA3_224`, `SHA3_256`, `SHA3_384`, `SHA3_512`, `SHAKE_128` and `SHAKE_256`; the SHAKE digests are written `SHAKE_128` and `SHAKE_256`, not `SHAKE128` and `SHAKE256`. The lower-case macro names follow the same tokens. Keys and signatures use the FIPS 205 byte encodings. Key generation draws `SK.seed || SK.prf || PK.seed` through `OQS_randombytes`, and each signing call draws its per-signature randomness through `OQS_randombytes` and uses the first `n` bytes as `opt_rand`.

### slh_sign_internal / slh_verify_internal

Kind: functions
Location: src/sig/slh_dsa/slh_dsa_c/slh_dsa.h

The native SLH-DSA implementation must remain callable through its existing internal C interface when linked with the library:

```c
size_t slh_pk_sz(const slh_param_t *prm);
size_t slh_sk_sz(const slh_param_t *prm);
size_t slh_sig_sz(const slh_param_t *prm);
size_t slh_sign_internal(uint8_t *sig, const uint8_t *m, size_t m_sz,
    const uint8_t *sk, const uint8_t *addrnd, const slh_param_t *prm);
int slh_verify_internal(const uint8_t *m, size_t m_sz, const uint8_t *sig,
    size_t sig_sz, const uint8_t *pk, const slh_param_t *prm);
```

The header provides `slh_param_t` and the twelve `slh_dsa_sha2_128s`-style parameter objects (SHA-2/SHAKE, 128/192/256, s/f). `m` is the already-encoded internal message, with no further prefix added. Callers provide valid key/buffer sizes and at least the parameter set's `n` bytes of `addrnd`; signing returns the signature length and verification returns 1 for acceptance or 0 for rejection. Public external pure/prehash operations remain on `OQS_SIG`. No new public algorithm registration is needed for these internal operations.
