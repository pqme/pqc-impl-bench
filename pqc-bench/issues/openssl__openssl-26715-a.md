---
instance_id: openssl__openssl-26715-a
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Integrate ML-DSA into OpenSSL

## Problem Statement

OpenSSL needs native final-standard ML-DSA support through its provider and EVP interfaces. Implement all three parameter sets with consistent key management, signing, verification, and encoded-key handling. Preserve the declared API contracts and integrate provider, command-line and TLS support. FIPS-provider availability does not imply FIPS certification. After running `./Configure`, run `make errors` before compiling to regenerate the error definitions from the checked-out sources.

## Requirements

- A normal build makes `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87` available from the default provider.

- ML-DSA key generation with an explicit seed produces the FIPS 204 public/private key encodings and retains the supplied seed.

- ML-DSA signing produces the complete FIPS 204 signature and correct signature length for the supplied key, message, and deterministic or explicit-randomness mode.

- ML-DSA verification returns the FIPS 204 acceptance or rejection result for the supplied key, message, and signature.

- All three ML-DSA parameter sets can generate distinct random keys, export and reconstruct raw key material, duplicate keys, and compare equivalent or incompatible keys correctly.

- All three ML-DSA parameter sets sign and verify both short and long messages with either supported message-encoding mode, with and without a valid context string. A 256-byte context is rejected.

- ML-DSA signature-size queries return the required output size, signing fails when the output buffer is one byte too short, and signing and verification succeed when the buffer is large enough.

- ML-DSA message signing through the digest API accepts a null digest and rejects an explicit digest algorithm for pure ML-DSA.

- ML-DSA key import rejects inconsistent public and private key material, public or private encodings with incorrect lengths, and key parameters supplied with an incompatible data type.

- ML-DSA supports the provider parameters for deterministic signing, message encoding, external randomness, supplied message representatives, seed retention, and seed-versus-expanded-key preferences.

- All three ML-DSA parameter sets are available in a FIPS-enabled provider build, with power-up known-answer tests, pairwise consistency tests and self-test reporting.

- ML-DSA keys support raw, seed-only, expanded private-key, PKCS #8, SubjectPublicKeyInfo, text, import, export, encoder and decoder flows.

- Command-line key-generation and public-key utility flows accept ML-DSA and its documented options.

- ML-DSA certificates and TLS signature-algorithm negotiation work with the registered IANA names.

- Temporary ML-DSA private material is cleared when no longer needed, and imported private keys with inconsistent embedded public-key data fail validation.

## Interface

### ML-DSA provider algorithms

Kind: provider_service
Location: providers/defltprov.c; providers/fips/fipsprov.c; util/perl/OpenSSL/paramnames.pm

Exact lookup names: `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`. Public/private key and signature lengths are respectively: ML-DSA-44: 1312/2560/2420 bytes; ML-DSA-65: 1952/4032/3309; ML-DSA-87: 2592/4896/4627. Expose the generated identifiers `OSSL_PKEY_PARAM_ML_DSA_SEED`, `OSSL_SIGNATURE_PARAM_DETERMINISTIC`, `OSSL_SIGNATURE_PARAM_MESSAGE_ENCODING`, `OSSL_SIGNATURE_PARAM_TEST_ENTROPY`, `OSSL_SIGNATURE_PARAM_CONTEXT_STRING`.

### ML-DSA seed size

Kind: macro
Location: include/crypto/ml_dsa.h

```c
#define ML_DSA_SEED_BYTES 32
```

This is the size in bytes of the input seed for ML-DSA key generation.

### EVP_PKEY_ML_DSA_44

Kind: macro
Location: include/openssl/evp.h

```c
#define EVP_PKEY_ML_DSA_44 NID_ML_DSA_44
```

This alias identifies the ML-DSA-44 parameter set when an interface takes an
integer key-type identifier.

### ossl_ml_dsa_key_*

Kind: function_family
Location: include/crypto/ml_dsa.h

The internal ML-DSA key declarations are:

```c
ML_DSA_KEY *ossl_ml_dsa_key_new(OSSL_LIB_CTX *libctx,
                                const char *propq, int evp_type);
int ossl_ml_dsa_key_pub_alloc(ML_DSA_KEY *key);
int ossl_ml_dsa_key_priv_alloc(ML_DSA_KEY *key);
void ossl_ml_dsa_key_free(ML_DSA_KEY *key);
ML_DSA_KEY *ossl_ml_dsa_key_dup(const ML_DSA_KEY *src, int selection);
```

### EVP_PKEY key generation

Kind: api_family
Location: include/openssl/evp.h; providers/implementations/keymgmt/

`EVP_PKEY_keygen_init` on a context from `EVP_PKEY_CTX_new_from_name(NULL, "<parameter set>", NULL)` accepts the octet string `"seed"`: the 32-byte seed. The generated key exports its raw public key as `"pub"` and expanded private key as `"priv"` through `EVP_PKEY_get_octet_string_param`.

### EVP_PKEY import

Kind: api_family
Location: include/openssl/evp.h; providers/implementations/keymgmt/

`EVP_PKEY_fromdata` accepts `"pub"` and `"priv"`. Reject inconsistent public/private material, wrong lengths and incompatible parameter types.

### EVP_PKEY signatures

Kind: api_family
Location: include/openssl/evp.h; providers/implementations/signature/ml_dsa_sig.c

`EVP_PKEY_sign_message_init` and `EVP_PKEY_verify_message_init` with the fetched `ML-DSA-44`, `ML-DSA-65`, or `ML-DSA-87` signature accept `"context-string"` (octet string); `"message-encoding"` (integer: `1` applies the FIPS 204 pure encoding `M' = 0 || |ctx| || ctx || M`, `0` treats the input as `M'`); `"mu"` (integer: `1` treats the input as the 64-byte message representative `mu`); and, for signing, `"test-entropy"` (the 32-byte `rnd`) or `"deterministic"` (integer: `1` uses an all-zero `rnd`).
