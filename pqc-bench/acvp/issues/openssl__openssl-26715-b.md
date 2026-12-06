---
instance_id: openssl__openssl-26715-b
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Integrate ML-KEM into OpenSSL

## Problem Statement

OpenSSL needs native final-standard ML-KEM support through its provider and EVP interfaces. Implement all three parameter sets with consistent key management, encapsulation, decapsulation, and encoded-key handling. Preserve the declared API contracts and integrate provider, command-line and TLS support. FIPS-provider availability does not imply FIPS certification. ML-DSA is already present at the starting commit; retain its existing behavior. After running `./Configure`, run `make errors` before compiling to regenerate the error definitions from the checked-out sources.

## Requirements

- A normal build makes `ML-KEM-512`, `ML-KEM-768`, `ML-KEM-1024` available from the default provider.

- For each ML-KEM parameter set, deterministic internal and EVP-level key generation consumes the supplied 64-byte seed, exposes the expected 32-byte public matrix seed, and does not consume additional private randomness.

- For each ML-KEM parameter set, deterministic encapsulation consumes the supplied 32-byte input, produces the FIPS 203 ciphertext and 32-byte shared secret, and consumes no additional public randomness.

- Decapsulating a valid ML-KEM ciphertext produces the same shared secret as encapsulation through both the internal and EVP interfaces.

- Decapsulating a same-length but invalid ML-KEM ciphertext succeeds through implicit rejection and produces a shared secret different from the valid ciphertext's secret.

- Decapsulating an ML-KEM ciphertext with an invalid length reports failure while returning a fresh 32-byte fallback secret supplied by the random source.

- The EVP interface supports ordinary ML-KEM-768 key generation, raw public-key transfer, encapsulation, and decapsulation, producing matching nonzero shared secrets without controlled test randomness.

- ML-KEM algorithm aliases without dashes resolve to the same implementations as the standard dashed names.

- All three ML-KEM parameter sets are available in a FIPS-enabled provider build, with power-up known-answer tests, pairwise consistency tests and self-test reporting.

- ML-KEM keys support raw, seed-only, expanded private-key, PKCS #8, SubjectPublicKeyInfo, text, import, export, encoder and decoder flows.

- Command-line key-generation and public-key utility flows accept ML-KEM and its documented options.

- ML-KEM and its introduced hybrid groups work in the supported TLS configurations.

- Temporary ML-KEM private material is cleared when no longer needed, and imported private keys with inconsistent embedded public-key data fail validation.

- For each ML-KEM parameter set, explicit 32-byte `d` and `z` inputs determine the complete FIPS 203 encapsulation and expanded decapsulation keys. Explicit 32-byte `m` determines encapsulation ciphertext and shared secret. These inputs may be supplied through the declared deterministic operations or a caller-controlled randomness source.

- Decapsulation must work with supplied expanded keys and keys reconstructed from `d || z`. Preserve FIPS 203 implicit rejection for invalid ciphertexts, encapsulation-key length and modulus checks, and decapsulation-key length and embedded-public-key-hash checks. Valid encodings must remain accepted; failed key checks must be observable by the caller.

## Interface

### ML-KEM provider algorithms

Kind: provider_service
Location: providers/defltprov.c; providers/fips/fipsprov.c; include/openssl/core_names.h.in; util/perl/OpenSSL/paramnames.pm

Exact lookup names: `ML-KEM-512`, `ML-KEM-768`, `ML-KEM-1024`. Public/private key, ciphertext and shared-secret lengths are respectively: ML-KEM-512: 800/1632/768/32 bytes; ML-KEM-768: 1184/2400/1088/32; ML-KEM-1024: 1568/3168/1568/32. Expose the generated identifiers `OSSL_PKEY_PARAM_ML_KEM_SEED`.

### ML-KEM constants

Kind: macro_family
Location: include/crypto/ml_kem.h

Provide these parameter-set aliases and byte-size constants:

```c
#define EVP_PKEY_ML_KEM_512 NID_ML_KEM_512
#define EVP_PKEY_ML_KEM_768 NID_ML_KEM_768
#define EVP_PKEY_ML_KEM_1024 NID_ML_KEM_1024
#define ML_KEM_RANDOM_BYTES 32
#define ML_KEM_SEED_BYTES (ML_KEM_RANDOM_BYTES * 2)
#define ML_KEM_SHARED_SECRET_BYTES 32
```

The aliases identify the corresponding ML-KEM parameter sets. The seed size is
64 bytes for `d || z`, with each component occupying 32 bytes; the shared secret
is 32 bytes for every parameter set.

### ML-KEM public size constants

Kind: macro_family
Location: include/openssl/ml_kem.h

Provide this public header, `<openssl/ml_kem.h>`, with these constants:

```c
#define OSSL_ML_KEM_SHARED_SECRET_BYTES    32
#define OSSL_ML_KEM_512_BITS               512
#define OSSL_ML_KEM_512_SECURITY_BITS      128
#define OSSL_ML_KEM_512_CIPHERTEXT_BYTES   768
#define OSSL_ML_KEM_512_PUBLIC_KEY_BYTES   800
#define OSSL_ML_KEM_768_BITS               768
#define OSSL_ML_KEM_768_SECURITY_BITS      192
#define OSSL_ML_KEM_768_CIPHERTEXT_BYTES   1088
#define OSSL_ML_KEM_768_PUBLIC_KEY_BYTES   1184
#define OSSL_ML_KEM_1024_BITS              1024
#define OSSL_ML_KEM_1024_SECURITY_BITS     256
#define OSSL_ML_KEM_1024_CIPHERTEXT_BYTES  1568
#define OSSL_ML_KEM_1024_PUBLIC_KEY_BYTES  1568
```

Applications can include this header without internal headers to size ML-KEM
buffers.

### ossl_ml_kem_*

Kind: function_family
Location: include/crypto/ml_kem.h

The internal ML-KEM declarations are:

```c
const ML_KEM_VINFO *ossl_ml_kem_get_vinfo(int evp_type);
ML_KEM_KEY *ossl_ml_kem_key_new(OSSL_LIB_CTX *libctx,
                                const char *properties, int evp_type);
void ossl_ml_kem_key_free(ML_KEM_KEY *key);
int ossl_ml_kem_parse_public_key(const uint8_t *in, size_t len,
                                 ML_KEM_KEY *key);
int ossl_ml_kem_genkey(uint8_t *pubenc, size_t publen, ML_KEM_KEY *key);
int ossl_ml_kem_encap_rand(uint8_t *ctext, size_t clen,
                           uint8_t *shared_secret, size_t slen,
                           const ML_KEM_KEY *key);
int ossl_ml_kem_decap(uint8_t *shared_secret, size_t slen,
                      const uint8_t *ctext, size_t clen,
                      const ML_KEM_KEY *key);
```

`ML_KEM_VINFO` must expose the `algorithm_name`, `pubkey_bytes`, `ctext_bytes`, and `vector_bytes` metadata, and `ossl_ml_kem_key_vinfo(key)` must return a key's parameter-set metadata.

### EVP_PKEY key generation

Kind: api_family
Location: providers/implementations/keymgmt/

`EVP_PKEY_keygen_init` on a context from `EVP_PKEY_CTX_new_from_name(NULL, "<parameter set>", NULL)` accepts the octet string `"seed"`: the 64-byte `d || z`. The generated key exports its raw public key as `"pub"` and expanded private key as `"priv"` through `EVP_PKEY_get_octet_string_param`.

### EVP_PKEY import

Kind: api_family
Location: providers/implementations/keymgmt/

`EVP_PKEY_fromdata` accepts `"pub"`, `"priv"`, or `"seed"`. Public-key import rejects invalid FIPS 203 modulus encodings; expanded private-key import rejects an inconsistent embedded public-key hash.

### EVP_PKEY encapsulation

Kind: api_family
Location: providers/implementations/kem/ml_kem_kem.c

`EVP_PKEY_encapsulate_init` accepts the octet string `"ikme"`: the 32-byte `m` used instead of fresh randomness.
