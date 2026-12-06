---
instance_id: openjdk__jdk-21364
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 204 ML-DSA to the SUN provider

## Problem Statement

The JDK's digital-signature API has no built-in ML-DSA implementation. Java applications need interoperable key generation, key conversion, signing, and verification for ML-DSA-44, ML-DSA-65, and ML-DSA-87.

Integrate ML-DSA with the SUN provider's `KeyPairGenerator`, `KeyFactory`, and `Signature` services. Preserve the declared internal methods for message-input signing and verification. Add supplied-`mu` overloads to the internal API. Internal message operations must also accept caller-prepared context and prehash encodings. The JCA Signature interface remains pure ML-DSA with an empty context; native HashML-DSA, JCA context extensions, Round 3 Dilithium, and protocol integration are outside this change.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- The SUN provider supplies ML-DSA key-pair generation, key conversion, signing, and verification for ML-DSA-44, ML-DSA-65, and ML-DSA-87 through the `ML-DSA` algorithm family.

- For each parameter set, key generation using an explicit 32-byte seed produces the FIPS 204 raw public and private keys.

- The ML-DSA key factory exposes the raw key encodings through the declared `EncodedKeySpec` interface.

- Signing with a supplied raw private key, internal message, and 32-byte randomness produces the complete FIPS 204 signature; zero randomness selects the deterministic result.

- Verification accepts valid signatures and rejects invalid ones, including altered messages or signatures, excessive hint data, and out-of-range response values.

- At this revision, the `ML-DSA` `Signature` services sign and verify the bytes passed to `update` directly as the FIPS 204 internal message `M'`: they do not prepend the `0 ‖ len(ctx) ‖ ctx` domain separator of external pure ML-DSA.

- The family name and each parameter-set name are registered for `KeyPairGenerator`, `KeyFactory`, and `Signature` lookup, and the uninitialized family key-pair generator defaults to ML-DSA-65.

- Family-level services accept keys from every ML-DSA parameter set, while parameter-specific signature services reject keys from a different parameter set with the API-defined exception.

- Integer key-size initialization is rejected, while initialization with the three named parameter specifications is supported.

- Public keys, private keys, and signatures are validated against the lengths and encoding constraints defined by FIPS 204, and malformed signatures are rejected without being accepted as valid.

- Public keys support X.509 encoding, private keys support PKCS #8 encoding, and the key factory can recreate and translate compatible encoded keys.

- Generated and reconstructed keys report the `ML-DSA` family algorithm and the correct named parameter set.

- Secret seeds and intermediate secret material are cleared when they are no longer needed.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### ML-DSA

Kind: provider_service
Location: src/java.base/share/classes/sun/security/provider/SunEntries.java

The following exact standard algorithm names are registered with SUN for `KeyPairGenerator`, `KeyFactory`, and `Signature`:

```text
ML-DSA
ML-DSA-44
ML-DSA-65
ML-DSA-87
```

### NamedParameterSpec

Kind: class
Location: src/java.base/share/classes/java/security/spec/NamedParameterSpec.java

The public named-parameter constants are:

```java
public static final NamedParameterSpec ML_DSA_44
        = new NamedParameterSpec("ML-DSA-44");
public static final NamedParameterSpec ML_DSA_65
        = new NamedParameterSpec("ML-DSA-65");
public static final NamedParameterSpec ML_DSA_87
        = new NamedParameterSpec("ML-DSA-87");
```

### Parameter-set encodings and identifiers

Kind: encoding_contract
Location: src/java.base/share/classes/sun/security/provider/

The parameter sets use these raw cryptographic sizes:

| Parameter set | Public key | Private key | Signature |
| --- | ---: | ---: | ---: |
| ML-DSA-44 | 1312 | 2560 | 2420 |
| ML-DSA-65 | 1952 | 4032 | 3309 |
| ML-DSA-87 | 2592 | 4896 | 4627 |

Their object identifiers are:

| Parameter set | OID |
| --- | --- |
| ML-DSA-44 | `2.16.840.1.101.3.4.3.17` |
| ML-DSA-65 | `2.16.840.1.101.3.4.3.18` |
| ML-DSA-87 | `2.16.840.1.101.3.4.3.19` |

### Key generation and key factory

Kind: api_family
Location: src/java.base/share/classes/sun/security/provider/ML_DSA_Impls.java

Key generation for `"ML-DSA"`, initialized with `new NamedParameterSpec("ML-DSA-<n>")` and a `SecureRandom`, draws the 32-byte key-generation seed through `nextBytes`. Generated public and private keys use `"X.509"` and `"PKCS#8"` encodings, respectively, and report `"ML-DSA"` as their algorithm; their `NamedParameterSpec` identifies the parameter set. The key factory must expose the raw FIPS 204 public or private key through `getKeySpec(key, EncodedKeySpec.class)`, whose returned specification has format `"RAW"`.

### ML_DSA

Kind: class
Location: src/java.base/share/classes/sun/security/provider/ML_DSA.java

The signing primitives are exposed by the public class `sun.security.provider.ML_DSA`:

```java
public ML_DSA(int security_level);   // 2 = ML-DSA-44, 3 = ML-DSA-65, 5 = ML-DSA-87
public ML_DSA_Signature signInternal(byte[] message, byte[] rnd, byte[] skBytes);
public boolean verifyInternal(byte[] pkBytes, byte[] message, byte[] sigBytes)
        throws SignatureException;
public byte[] sigEncode(ML_DSA_Signature sig);
```

`signInternal` is FIPS 204 `ML-DSA.Sign_internal`: `message` is `M'`, `rnd` is the 32-byte randomness (all zeros for the deterministic variant), and `skBytes` is the encoded private key. `verifyInternal` is `ML-DSA.Verify_internal` on `M'` and throws `SignatureException` for a signature that does not decode. The JCA `Signature` forms `M' = 0 || 0 || M`, an empty context, and calls these methods.

### ML_DSA supplied-mu overloads

Kind: methods
Location: src/java.base/share/classes/sun/security/provider/ML_DSA.java

Expose these overloads alongside the existing message-input methods:

```java
public ML_DSA_Signature signInternal(boolean externalMu, byte[] message,
        byte[] rnd, byte[] skBytes);
public boolean verifyInternal(boolean externalMu, byte[] pkBytes,
        byte[] message, byte[] sigBytes) throws SignatureException;
```

When `externalMu` is true, `message` is exactly the supplied 64-byte `mu`; invalid lengths raise `IllegalArgumentException`. When false, it is the existing internal message `M'`. The old overloads retain the false-mode behavior. Signing consumes the supplied 32-byte `rnd`; `sigEncode` returns the standard signature encoding. These remain internal provider APIs, not new JCA algorithm names.
