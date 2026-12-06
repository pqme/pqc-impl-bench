---
instance_id: cloudflare__circl-480
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add final FIPS 204 ML-DSA to CIRCL

## Problem Statement

CIRCL provides the earlier Dilithium submission but lacks the finalized ML-DSA schemes. Add ML-DSA-44, ML-DSA-65, and ML-DSA-87 with interoperable key generation, signing, verification, and key encodings. Applications must be able to select them through the generic signature API or their parameter-set packages.

Support deterministic and randomized pure-message signing and contexts up to 255 bytes. Keep Dilithium2/3/5 available through the generic API while removing the obsolete mode API and AES variants. A native HashML-DSA API and an entry point accepting precomputed `mu` are outside this change; the declared internal signing and verification operations consume message bytes.

## Requirements

- Final FIPS 204 key generation, signing, and verification are provided for `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87`.

- The three parameter sets use a 32-byte key-generation seed and the following fixed-width encodings:

  | Parameter set | Public key | Private key | Signature |
  | --- | ---: | ---: | ---: |
  | `ML-DSA-44` | 1,312 bytes | 2,560 bytes | 2,420 bytes |
  | `ML-DSA-65` | 1,952 bytes | 4,032 bytes | 3,309 bytes |
  | `ML-DSA-87` | 2,592 bytes | 4,896 bytes | 4,627 bytes |

- A supplied 32-byte seed deterministically produces the final FIPS 204 public and private keys for each parameter set; imported key encodings compare equal to the generated keys.

- Pure-message signing uses an all-zero 32-byte randomness value in deterministic mode and the caller-supplied randomness in controlled randomized mode, producing the FIPS 204 signature for the key, message, and context.

- Internal signing accepts the encoded internal message `M'` and a 32-byte randomness value. It derives `mu` internally; it does not interpret the input as a precomputed `mu`.

- Pure-message and internal message-input verification accept valid signatures and reject invalid signatures for all three parameter sets.

- Each ML-DSA package supports public verification as well as deterministic and randomized signing, including context strings no longer than 255 bytes.

- Public and private keys support fixed-width serialization, deserialization, equality, and recovery of the public key from a private key.

- `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87` are registered with CIRCL's generic signature API. Generic signing is deterministic, while randomized signing remains available through the parameter-set package APIs.

- Existing `Dilithium2`, `Dilithium3`, and `Dilithium5` schemes remain available through the generic signature API, while the old mode API and the Dilithium AES variants are removed.

## Interface

### ML-DSA parameter-set packages

Kind: package_family
Location: sign/mldsa/mldsa44/dilithium.go; sign/mldsa/mldsa65/dilithium.go; sign/mldsa/mldsa87/dilithium.go

The implementation must provide these packages and exact scheme entry points. The same shape applies to `mldsa44`, `mldsa65`, and `mldsa87`:

```go
package mldsa44
func Scheme() sign.Scheme
func Verify(pk *PublicKey, msg, ctx, sig []byte) bool
```

Each scheme is also registered in `sign/schemes` under `ML-DSA-44`, `ML-DSA-65`, and `ML-DSA-87`; its `DeriveKey` takes the 32-byte key-generation seed, and key `MarshalBinary` produces the FIPS 204 encodings.

### Shared Dilithium package compatibility

Kind: package
Location: sign/internal/dilithium/

Provide package `dilithium` at `sign/internal/dilithium`, usable by the
ML-DSA and retained Dilithium parameter-set packages. Preserve the shared
polynomial and parameter API of the base repository's
`sign/dilithium/internal/common` package at this location: the `Poly` type and
its arithmetic and packing method signatures, and the `N`, `Q`, and `SeedSize`
constants. Preserve compatibility with the parameter-set operations that
accept or return this `Poly` type. Any delegation must respect Go's `internal`
import visibility rules; `sign/internal/dilithium` cannot import
`sign/mldsa/internal/common`. The implementation beyond the required package
interfaces remains unrestricted.

### PrivateKey.unsafeSignInternal

Kind: method
Location: sign/mldsa/mldsa44/dilithium.go; sign/mldsa/mldsa65/dilithium.go; sign/mldsa/mldsa87/dilithium.go

Each parameter-set private key provides this package-internal method:

```go
func (sk *PrivateKey) unsafeSignInternal(msg []byte, rnd [32]byte) []byte
```

The method consumes the FIPS 204 internal message. For an external pure signature, the caller supplies `0 || len(ctx) || ctx || message`; for an internal message case, it supplies the internal message directly. The `rnd` argument is zero for deterministic signing and is the supplied 32-byte `rnd` for randomized signing.

### Internal sampling and signing compatibility

Kind: function_family
Location: sign/mldsa/mldsa44/internal/; sign/mldsa/mldsa65/internal/; sign/mldsa/mldsa87/internal/

Each parameter-set internal package exposes these signatures, where `dilithium`
refers to the shared package at `sign/internal/dilithium`:

```go
func PolyDeriveUniformBall(p *dilithium.Poly, seed []byte)
func PolyDeriveUniformBallX4(ps [4]*dilithium.Poly, seed []byte)
func SignTo(sk *PrivateKey, msg func(io.Writer), rnd [32]byte, sig []byte)
```

The sampling functions accept the parameter set's challenge seed as a slice:
32 bytes for ML-DSA-44, 48 for ML-DSA-65, and 64 for ML-DSA-87. They produce
the corresponding challenge polynomial. The four-output form produces the same
result as the single-output form for each non-nil output; nil entries are
ignored. No particular optimization strategy is required.

For `SignTo`, `msg` writes the internal message bytes to the supplied writer,
`rnd` supplies the 32-byte signing randomness, and `sig` is the caller's
signature output buffer, at least `SignatureSize` bytes long. An all-zero
`rnd` selects deterministic signing. The callback supplies message bytes,
not a precomputed message representative.

### internal.Verify

Kind: function
Location: sign/mldsa/mldsa44/internal/dilithium.go; sign/mldsa/mldsa65/internal/dilithium.go; sign/mldsa/mldsa87/internal/dilithium.go

Internal verification uses each parameter set's internal package:

```go
package internal
func Verify(pk *PublicKey, msg func(io.Writer), signature []byte) bool
```

The public parameter-set types must support conversions to the corresponding internal types used by CIRCL's generated packages:

```go
type PublicKey internal.PublicKey
type PrivateKey internal.PrivateKey
```

These lowercase and internal-package identifiers provide package-internal compatibility. A native HashML-DSA API and an entry point taking precomputed `mu` are outside the requested interface.

### Retained parameter-set internal API

Kind: package_family
Location: sign/mldsa/mldsa44/internal/; sign/mldsa/mldsa65/internal/; sign/mldsa/mldsa87/internal/

Each `sign/mldsa/mldsaNN/internal` package keeps the package-level functions,
methods, types, constants, and variables of the base repository's
corresponding `sign/dilithium/modeN/internal` package, with the same names and
signatures, including unexported helpers. ML-DSA-44 corresponds to `mode2`,
ML-DSA-65 to `mode3`, and ML-DSA-87 to `mode5`, and `Poly` refers to the shared
`sign/internal/dilithium` type. The following differences apply:

- The entries above replace the base forms of `PolyDeriveUniformBall`,
  `PolyDeriveUniformBallX4`, `SignTo`, and `Verify`.
- The AES variant is removed: there is no `UseAES`, and `DeriveX4Available`
  reports only whether four-way Keccak is available.
- `PublicKeySize`, `PrivateKeySize`, and `SignatureSize` take their FIPS 204
  values for the parameter set.
- Each package also exports the byte length of the challenge seed c̃:

```go
const CTildeSize = 32 // ML-DSA-44; 48 for ML-DSA-65; 64 for ML-DSA-87
```
