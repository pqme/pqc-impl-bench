---
instance_id: cloudflare__circl-470
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add final FIPS 203 ML-KEM to CIRCL

## Problem Statement

CIRCL exposes the earlier Kyber schemes but not the final ML-KEM standard. Applications need ML-KEM-512, ML-KEM-768, and ML-KEM-1024 through the KEM registry without losing access to the existing Kyber schemes.

Add interoperable key generation, encapsulation, decapsulation, and fixed-width key serialization for all three parameter sets. Both random and deterministic operations must follow the existing KEM API conventions. This change adds the ML-KEM family alongside Kyber; it does not replace the legacy schemes or introduce protocol integrations.

Support reproducible ML-KEM key generation, encapsulation, and decapsulation with explicit seeds or randomness and standard key encodings.

## Requirements

- The implementation provides final FIPS 203 behavior for `ML-KEM-512`, `ML-KEM-768`, and `ML-KEM-1024`.

- All three parameter sets are discoverable through CIRCL's KEM registry under those exact names.

- Each parameter set exposes a 64-byte deterministic key-generation seed, a 32-byte deterministic encapsulation seed, and a 32-byte shared secret. Its fixed-width encodings are:

  | Parameter set | Encapsulation key | Decapsulation key | Ciphertext |
  | --- | ---: | ---: | ---: |
  | `ML-KEM-512` | 800 bytes | 1,632 bytes | 768 bytes |
  | `ML-KEM-768` | 1,184 bytes | 2,400 bytes | 1,088 bytes |
  | `ML-KEM-1024` | 1,568 bytes | 3,168 bytes | 1,568 bytes |

- For each parameter set, deterministic derivation from the 32-byte values `d` and `z` produces the final FIPS 203 key pair. Importing the corresponding encoded keys produces keys equal to the derived keys.

- Encapsulation with an imported encapsulation key and explicit 32-byte randomness `m` produces the final FIPS 203 ciphertext and shared secret.

- Decapsulation with an imported decapsulation key returns the FIPS 203 shared secret for a valid ciphertext and the standard's implicit-rejection secret for a modified ciphertext.

- Existing Kyber schemes remain available and retain their previous behavior.

- ML-KEM public-key import rejects encodings of the wrong length and encodings whose polynomial coefficients are not in the canonical range required by FIPS 203.

- The ML-KEM packages support random and deterministic key generation, random and deterministic encapsulation, decapsulation, fixed-width key serialization, key equality, and public-key recovery from a private key through CIRCL's existing KEM conventions.

- For each ML-KEM parameter set, explicit 32-byte `d` and `z` inputs determine the complete FIPS 203 encapsulation and expanded decapsulation keys. Explicit 32-byte `m` determines encapsulation ciphertext and shared secret. These inputs may be supplied through the declared deterministic operations or a caller-controlled randomness source.

- Decapsulation must work with supplied expanded keys and keys reconstructed from `d || z`. Preserve FIPS 203 implicit rejection for invalid ciphertexts, encapsulation-key length and modulus checks, and decapsulation-key length and embedded-public-key-hash checks. Valid encodings must remain accepted; failed key checks must be observable by the caller.

## Interface

### kem.Scheme

Kind: interface
Location: kem/mlkem/; kem/schemes/schemes.go

The following exact registry identifiers must be available for scheme lookup:

```text
ML-KEM-512
ML-KEM-768
ML-KEM-1024
```

Each resolved value must implement the existing `kem.Scheme` interface. It provides deterministic key derivation, public- and private-key import, deterministic encapsulation, and decapsulation operations. `DeriveKeyPair` takes the 64-byte seed `d || z`, `EncapsulateDeterministically` takes the 32-byte message `m`, and key `MarshalBinary` produces the FIPS 203 encodings.

### PrivateKey.Unpack / kem.ErrPrivKey

Kind: method_and_error
Location: kem/mlkem/mlkem512/kyber.go; kem/mlkem/mlkem768/kyber.go; kem/mlkem/mlkem1024/kyber.go; kem/kem.go; kem/kyber/templates/pkg.templ.go

For each ML-KEM parameter set:

```go
func (sk *PrivateKey) Unpack(buf []byte) error
```

An incorrect length returns `kem.ErrPrivKeySize`; an inconsistent embedded public-key hash returns `kem.ErrPrivKey`. A valid expanded key is accepted with a nil error. `Scheme().UnmarshalBinaryPrivateKey` propagates these failures. Preserve legacy Kyber behavior.
