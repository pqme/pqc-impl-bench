---
instance_id: cloudflare__circl-512
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add FIPS 205 SLH-DSA to CIRCL

## Problem Statement

CIRCL does not yet expose the Stateless Hash-Based Digital Signature Algorithm standardized in FIPS 205. Applications need a pure-Go implementation of all twelve SHA-2/SHAKE parameter sets, covering both fast and small variants.

Add key generation, pure and prehash signing, verification, context handling, and key serialization through the SLH-DSA package and generic signature registry. Support both deterministic signing and caller-supplied randomness. Preserve the repository's distinction between ordinary tests and expensive full-corpus checks, and avoid unnecessary heap allocation.

Support reproducible SLH-DSA key generation, signing, and verification with explicit seed and randomization inputs, internal-message inputs, and standard key encodings.

## Requirements

- All twelve FIPS 205 parameter sets are supported under the following names and fixed-width encodings:

  | Parameter set | Public key | Private key | Signature |
  | --- | ---: | ---: | ---: |
  | `SLH-DSA-SHA2-128s` | 32 bytes | 64 bytes | 7,856 bytes |
  | `SLH-DSA-SHAKE-128s` | 32 bytes | 64 bytes | 7,856 bytes |
  | `SLH-DSA-SHA2-128f` | 32 bytes | 64 bytes | 17,088 bytes |
  | `SLH-DSA-SHAKE-128f` | 32 bytes | 64 bytes | 17,088 bytes |
  | `SLH-DSA-SHA2-192s` | 48 bytes | 96 bytes | 16,224 bytes |
  | `SLH-DSA-SHAKE-192s` | 48 bytes | 96 bytes | 16,224 bytes |
  | `SLH-DSA-SHA2-192f` | 48 bytes | 96 bytes | 35,664 bytes |
  | `SLH-DSA-SHAKE-192f` | 48 bytes | 96 bytes | 35,664 bytes |
  | `SLH-DSA-SHA2-256s` | 64 bytes | 128 bytes | 29,792 bytes |
  | `SLH-DSA-SHAKE-256s` | 64 bytes | 128 bytes | 29,792 bytes |
  | `SLH-DSA-SHA2-256f` | 64 bytes | 128 bytes | 49,856 bytes |
  | `SLH-DSA-SHAKE-256f` | 64 bytes | 128 bytes | 49,856 bytes |

- Key generation from explicit secret seed, secret PRF seed, and public seed produces the final FIPS 205 public/private key encodings.

- Signing with an imported key produces the FIPS 205 signature for the selected parameter set, message mode, context, and deterministic or supplied-randomness mode.

- Verification with an imported public key accepts valid signatures and rejects invalid signatures for pure and prehash messages and the declared internal/external interfaces.

- Contexts from zero through 255 bytes are accepted. External signatures include the supplied context; internal operations consume `M'` directly without adding the external context prefix.

- Randomized signing obtains per-signature randomness from a caller-provided reader, while deterministic signing remains available explicitly.

- Prehash signing supports the FIPS 205 SHA-2, SHA-3, and SHAKE choices, and contexts longer than 255 bytes are rejected.

- Public and private keys support binary and cryptobyte serialization, equality, and public-key recovery; private keys implement Go's `crypto.Signer` interface.

- All twelve parameter sets are registered with CIRCL's generic signature API, whose signing operation produces randomized pure signatures.

- The pure-signature schemes expose the assigned NIST object identifiers.

- For all twelve SHA-2/SHAKE SLH-DSA parameter sets, explicit `SK.seed`, `SK.prf`, and `PK.seed` inputs determine the FIPS 205 raw key encodings. Signing with supplied `opt_rand` must produce the standard signature. Deterministic signing uses `PK.seed` as `opt_rand`; randomized signing uses the supplied additional randomness.

- Preserve pure and supported prehash signing/verification with contexts of 0 to 255 bytes. Also expose signing and verification on already-encoded internal message bytes, without adding an external-message prefix. Accept valid signatures and reject invalid signatures across all twelve parameter sets. Expensive corpus execution may remain separate from ordinary unit tests, but these operations must remain available for that execution.

## Interface

### ID

Kind: type
Location: sign/slhdsa/params.go; sign/slhdsa/scheme.go

```go
type ID byte

const (
    SHA2_128s ID = iota + 1
    SHAKE_128s
    SHA2_128f
    SHAKE_128f
    SHA2_192s
    SHAKE_192s
    SHA2_192f
    SHAKE_192f
    SHA2_256s
    SHAKE_256s
    SHA2_256f
    SHAKE_256f
)
```

Identifies each of the twelve FIPS 205 parameter sets. `ID` also provides:

```go
func (id ID) String() string
func (id ID) Scheme() sign.Scheme
```

`String` returns the parameter set's FIPS 205 name, such as `SLH-DSA-SHA2-128s`.
`Scheme` returns the generic `sign.Scheme` for that parameter set.

### IDByName / GenerateKey

Kind: function_family
Location: sign/slhdsa/params.go; sign/slhdsa/slhdsa.go

```go
func IDByName(name string) (ID, error)
func GenerateKey(random io.Reader, id ID) (PublicKey, PrivateKey, error)
```

Resolve a parameter-set name or generate its keys. Key generation reads `skSeed`, `skPrf`, and `pkSeed` from the reader in that order.

### Message / PreHash

Kind: type_family
Location: sign/slhdsa/message.go

```go
func NewMessage(msg []byte) *Message
func NewPreHashWithHash(h crypto.Hash) (*PreHash, error)
func NewPreHashWithXof(x xof.ID) (*PreHash, error)
func (ph *PreHash) Write(msg []byte) (int, error)
func (ph *PreHash) BuildMessage() (*Message, error)
```

Construct pure or prehashed messages. The prehash constructors and `BuildMessage` use FIPS 205 encodings for the requested SHA-2, SHA-3, or SHAKE function.

### SignDeterministic / SignRandomized / Verify

Kind: function_family
Location: sign/slhdsa/slhdsa.go

```go
func SignDeterministic(priv *PrivateKey, message *Message, context []byte) ([]byte, error)
func SignRandomized(priv *PrivateKey, random io.Reader, message *Message, context []byte) ([]byte, error)
func Verify(key *PublicKey, message *Message, signature, context []byte) bool
```

Sign or verify with the external message and context encoding. Randomized signing reads `additionalRandomness` from the supplied reader.

### slhSignInternal / slhVerifyInternal

Kind: function_family
Location: sign/slhdsa/internal.go

```go
func slhSignInternal(priv *PrivateKey, message, additionalRandomness []byte) ([]byte, error)
func slhVerifyInternal(pub *PublicKey, message, signature []byte) bool
```

These package-internal contracts consume the internal message directly, without adding the external interface/context prefix.

### PrivateKey / PublicKey

Kind: type_family
Location: sign/slhdsa/keys.go

```go
func (k PrivateKey) MarshalBinary() ([]byte, error)
func (k *PrivateKey) UnmarshalBinary(data []byte) error
func (k PrivateKey) PublicKey() PublicKey
func (k PublicKey) MarshalBinary() ([]byte, error)
func (k *PublicKey) UnmarshalBinary(data []byte) error
```

Both key structs expose an `ID` field of type `ID`. Whether this field is
named explicitly or embedded is an implementation choice. The following
package-local selectors must also be available:

| Selector | Type | Meaning |
| --- | --- | --- |
| `sk.publicKey` | `PublicKey` | The private key's corresponding public key. |
| `pk.seed` | `[]byte` | The FIPS 205 `PK.seed` value, containing `n` bytes. |

Other fields and the internal organization of the key types are implementation
choices.

Callers must be able to initialize keys with `PrivateKey{ID: id}` and
`PublicKey{ID: id}` before calling `UnmarshalBinary`, which uses that parameter
set to interpret the bytes. Export keys in FIPS 205 format and recover the public
key from a private key.

### Package-internal component contracts

Kind: type_and_function_family
Location: sign/slhdsa/

Provide the following package-local contracts for WOTS+, XMSS, FORS, and the
hypertree.
These names need not be exported outside `slhdsa`.

`params` exposes `name string` and the `uint32` fields `n`, `hPrime`, `d`, `a`,
`k`, and `m`, with their FIPS 205 parameter meanings. `ID.params()` returns the
selected parameter set. The `statePriv` value returned by `NewStatePriv` must
expose the `uint32` fields `n`, `hPrime`, `a`, and `k` for that parameter set.
It must also support `NewStack`, `forsPkFromSig`, `htVerify`, `wotsPkFromSig`,
and `xmssPkFromSig` with the argument and result types listed below, as well as
the methods declared below on `*statePriv`. These members may be provided
directly or through promoted members; no embedding hierarchy is required.
Internal storage and delegation are implementation choices.

The returned value exposes `F` and `H` hash objects: both have an `address` selector and a
`Final() []byte` method; `F` has `SetMessage([]byte)` and `H` has
`SetMsgs([]byte, []byte)`. These selectors may be direct or promoted members.
They implement the selected parameter set's FIPS 205 F and H functions using
the public seed and current address.

Provide `address`, `stackNode`, `statePriv`, `forsSignature`,
`hyperTreeSignature`, `wotsSignature`, and `xmssSignature` types. Their storage
layout is unspecified. `forsPrivateKey`, `forsPublicKey`,
`wotsPublicKey`, and `xmssPublicKey` are byte-slice types. `cursor` is a named
`[]byte` type used to bind signature components to caller-supplied buffers.
The `fromBytes` methods initialize a signature view from the cursor, advancing
it past that component. Signing writes into the supplied signature storage;
node-generation methods write the result into the supplied output slice.

`addrType` aliases `uint32`. Expose `addressWotsHash` and `addressTree` with the
FIPS 205 address-type values 0 and 2, and `ErrTree` as an `error` for an invalid
tree height or node index. Address setters select the indicated address fields;
`SetTypeAndClear` sets the type and clears the type-specific fields. `Set` copies
an address's value. `NewStack` provides temporary node storage for the requested
height; its internal layout is not part of this contract.

Required callable signatures (function bodies omitted). Receiver notation
specifies the methods available on that type; methods may be declared directly
or promoted from another type. A separate public-operation state type is not
required:

```go
func (id ID) params() *params
func (p *params) NewStatePriv(skSeed, pkSeed []byte) (s statePriv)
func (p *params) NewStack(z uint32) stackNode
func (p *params) NewAddress() (a address)
func (a *address) Set(x address)
func (a *address) SetKeyPairAddress(i uint32)
func (a *address) SetTreeHeight(i uint32)
func (a *address) SetTreeIndex(i uint32)
func (a *address) SetLayerAddress(l addrType)
func (a *address) SetTypeAndClear(t uint32)
func (p *params) forsMsgSize() uint32
func (p *params) forsSigSize() uint32
func (fs *forsSignature) fromBytes(p *params, c *cursor)
func (s *statePriv) forsSkGen(addr address, idx uint32) forsPrivateKey
func (s *statePriv) forsNodeIter(
	stack stackNode, root []byte, i, z uint32, addr address,
)
func (s *statePriv) forsSign(sig forsSignature, digest []byte, addr address)
func (s *statePriv) forsPkFromSig(
	sig forsSignature, digest []byte, addr address,
) (pk forsPublicKey)
func (p *params) hyperTreeSigSize() uint32
func (hts *hyperTreeSignature) fromBytes(p *params, c *cursor)
func (s *statePriv) htSign(
	sig hyperTreeSignature, msg []byte, idxTree [3]uint32, idxLeaf uint32,
)
func (s *statePriv) htVerify(
	msg, root []byte, idxTree [3]uint32, idxLeaf uint32, sig hyperTreeSignature,
) bool
func (p *params) wotsSigSize() uint32
func (ws *wotsSignature) fromBytes(p *params, c *cursor)
func (s *statePriv) wotsPkGen(addr address) wotsPublicKey
func (s *statePriv) wotsSign(sig wotsSignature, msg []byte, addr address)
func (s *statePriv) wotsPkFromSig(
	sig wotsSignature, msg []byte, addr address,
) wotsPublicKey
func (p *params) xmssPkSize() uint32
func (p *params) xmssSigSize() uint32
func (xs *xmssSignature) fromBytes(p *params, c *cursor)
func (s *statePriv) xmssNodeIter(
	stack stackNode, root []byte, i, z uint32, addr address,
)
func (s *statePriv) xmssSign(
	stack stackNode, sig xmssSignature, msg []byte, idx uint32, addr address,
)
func (s *statePriv) xmssPkFromSig(
	out xmssPublicKey, msg []byte, sig xmssSignature, idx uint32, addr address,
)
func slhKeyGenInternal(
	p *params, skSeed, skPrf, pkSeed []byte,
) (pub PublicKey, priv PrivateKey)
```

The component methods implement their corresponding FIPS 205 operations for
the active parameter set. `forsSkGen` derives a FORS secret element;
`forsSign`/`forsPkFromSig`, `wotsSign`/`wotsPkFromSig`, and
`xmssSign`/`xmssPkFromSig` produce signatures and recover the corresponding
public values. `htSign` and `htVerify` sign and verify through the hypertree.
The size methods return byte lengths. `NewStatePriv` takes `SK.seed` first and
`PK.seed` second. `slhKeyGenInternal` takes `SK.seed`, `SK.prf`, then `PK.seed`,
and returns the public key first and private key second. The iterative node
methods take a node index and height and produce that subtree's root.

The method names `forsNodeRec` and `xmssNodeRec` are reserved in package
`slhdsa`; do not declare methods with those names.
