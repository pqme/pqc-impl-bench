---
instance_id: openjdk__jdk-21478
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 203 ML-KEM to the SunJCE provider

## Problem Statement

The JDK's key-encapsulation API has no built-in ML-KEM provider implementation. Java applications need portable FIPS 203 key generation and shared-secret establishment for ML-KEM-512, ML-KEM-768, and ML-KEM-1024.

Integrate the family with SunJCE's `KeyPairGenerator`, `KeyFactory`, and `KEM` services, including named parameters, encoded keys, and the standard's key validation and implicit-rejection behavior. Round 3 Kyber and protocol integrations such as TLS are outside this change.

Support reproducible ML-KEM key generation, encapsulation, and decapsulation with explicit seeds or randomness and standard key encodings.

## Requirements

- The SunJCE provider supplies ML-KEM key-pair generation, key conversion, encapsulation, and decapsulation for ML-KEM-512, ML-KEM-768, and ML-KEM-1024 through the `ML-KEM` algorithm family.

- For each parameter set, key generation using explicit 32-byte `d` followed by 32-byte `z` randomness produces the FIPS 203 raw encapsulation and decapsulation keys.

- The ML-KEM key factory exposes the raw key encodings through the declared `EncodedKeySpec` interface.

- Encapsulation using an imported raw encapsulation key and explicit 32-byte randomness `m` produces the FIPS 203 ciphertext and 32-byte shared secret.

- Decapsulation using an imported raw decapsulation key returns the FIPS 203 shared secret for valid ciphertexts and the standard implicit-rejection secret for modified ciphertexts.

- The family name and each parameter-set name are registered for `KeyPairGenerator`, `KeyFactory`, and `KEM` lookup, and the uninitialized family key-pair generator defaults to ML-KEM-768.

- Family-level services accept keys from every ML-KEM parameter set, while parameter-specific services reject keys from a different parameter set with the API-defined exception.

- Integer key-size initialization is rejected, while initialization with the three named parameter specifications is supported.

- Public and private keys are checked for the FIPS 203 length, coefficient, and private-key hash conditions before encapsulation or decapsulation begins.

- Public keys support X.509 encoding, private keys support PKCS #8 encoding, and the key factory can recreate and translate compatible encoded keys.

- Generated and reconstructed keys report the `ML-KEM` family algorithm and the correct named parameter set.

- Secret seeds and intermediate secret material are cleared when they are no longer needed.

- The provider produces deterministic results when supplied a deterministic secure-random source.

- For each ML-KEM parameter set, explicit 32-byte `d` and `z` inputs determine the complete FIPS 203 encapsulation and expanded decapsulation keys. Explicit 32-byte `m` determines encapsulation ciphertext and shared secret. These inputs may be supplied through the declared deterministic operations or a caller-controlled randomness source.

- Decapsulation must work with supplied expanded keys and keys reconstructed from `d || z`. Preserve FIPS 203 implicit rejection for invalid ciphertexts, encapsulation-key length and modulus checks, and decapsulation-key length and embedded-public-key-hash checks. Valid encodings must remain accepted; failed key checks must be observable by the caller.

## Interface

### ML-KEM

Kind: provider_service
Location: src/java.base/share/classes/com/sun/crypto/provider/SunJCE.java

The following exact standard algorithm names are registered with SunJCE for `KeyPairGenerator`, `KeyFactory`, and `KEM`:

```text
ML-KEM
ML-KEM-512
ML-KEM-768
ML-KEM-1024
```

### NamedParameterSpec

Kind: class
Location: src/java.base/share/classes/java/security/spec/NamedParameterSpec.java

The public named-parameter constants are:

```java
public static final NamedParameterSpec ML_KEM_512
        = new NamedParameterSpec("ML-KEM-512");
public static final NamedParameterSpec ML_KEM_768
        = new NamedParameterSpec("ML-KEM-768");
public static final NamedParameterSpec ML_KEM_1024
        = new NamedParameterSpec("ML-KEM-1024");
```

### Parameter-set encodings and identifiers

Kind: encoding_contract
Location: src/java.base/share/classes/com/sun/crypto/provider/

The parameter sets use these raw cryptographic sizes:

| Parameter set | Encapsulation key | Decapsulation key | Ciphertext | Shared secret |
| --- | ---: | ---: | ---: | ---: |
| ML-KEM-512 | 800 | 1632 | 768 | 32 |
| ML-KEM-768 | 1184 | 2400 | 1088 | 32 |
| ML-KEM-1024 | 1568 | 3168 | 1568 | 32 |

Their object identifiers are:

| Parameter set | OID |
| --- | --- |
| ML-KEM-512 | `2.16.840.1.101.3.4.4.1` |
| ML-KEM-768 | `2.16.840.1.101.3.4.4.2` |
| ML-KEM-1024 | `2.16.840.1.101.3.4.4.3` |

### Key generation and key factory

Kind: api_family
Location: src/java.base/share/classes/com/sun/crypto/provider/ML_KEM_Impls.java

Key generation for `"ML-KEM"`, initialized with `new NamedParameterSpec("ML-KEM-<n>")` and a `SecureRandom`, draws the 32-byte `d` and then the 32-byte `z` through `nextBytes`. Encapsulation draws the 32-byte `m` through `nextBytes` from the `SecureRandom` it is given.

Generated public and private keys use `"X.509"` and `"PKCS#8"` encodings, respectively, and report `"ML-KEM"` as their algorithm; their `NamedParameterSpec` identifies the parameter set. The key factory must expose the raw FIPS 203 encapsulation key or expanded decapsulation key through `getKeySpec(key, EncodedKeySpec.class)`, whose returned specification has format `"RAW"`. When supplying a RAW key for import, the parameter set must be identifiable from its parameters, its algorithm name, or the parameter-specific key factory. Encapsulation must raise `InvalidKeyException` for an encapsulation key that fails the FIPS 203 length or modulus check, and decapsulation likewise for a decapsulation key that fails the length or hash check.
