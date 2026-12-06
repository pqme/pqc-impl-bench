---
instance_id: Xor-el__CryptoLib4Pascal-115
description_source: reconstructed
task_variant: pr-and-acvp
model_visible_sections: [Problem Statement, Requirements, Interface]
model_visible_enforcement: inference-loader
---

# Add standardized post-quantum algorithms to CryptoLib4Pascal

## Problem Statement

CryptoLib4Pascal needs native support for the finalized ML-KEM, ML-DSA, and SLH-DSA standards, with keys usable through its existing generators, signers, PKCS factories, and X.509 facilities. Add these algorithm families and their parameter identifiers without introducing a new third-party dependency.

Support ML-DSA integration, including SHA-512 HashML-DSA, seeded and encoded keys, deterministic and hedged signing, and explicit context handling. The surrounding change also includes ML-KEM and SLH-DSA key/parameter integration, streaming XOF support, and X.509 alternative-signature support. Retain raw-message signing and verification, and also accept a caller-supplied ML-DSA message representative through explicit key methods.

Support reproducible ML-DSA key generation, signing, and verification with explicit randomness, internal-message inputs, supplied message representatives, and standard key encodings.

## Requirements

- ML-DSA signing accepts a private key supplied either as its expanded encoding or as a 32-byte key-generation seed. For a seed, derive the key using the declared deterministic key-generation API and then sign. Both forms support deterministic and randomized signing across the declared message-input, prehash, and supplied-`mu` modes. A separate seed-import API is not required.

- A 32-byte seed deterministically produces the FIPS 204 public and private key for each ML-DSA parameter set. Raw key bytes use the lengths defined by the parameter objects in Interface, rather than a PKCS container encoding.

- Signing with an explicitly supplied 32-byte randomness value produces the FIPS 204 signature for the given key and message. The constructor's deterministic flag selects an all-zero randomness value.

- Verification accepts valid signatures and rejects invalid signatures, including wrong-length encodings, without reading past the input.

- **Context strings.** ML-DSA's external interface prefixes the message with a
  domain separator and the context. A caller must be able to sign and verify
  with an explicit context, with an explicitly empty context, and with no
  context at all. Supplying no context means the empty context: the signer
  produces the same external-interface signature as with an explicitly empty
  context, including the FIPS 204 domain-separator prefix. An absent context
  never selects the internal interface, which the key classes expose as
  `SignRaw` / `VerifyRaw`. The same holds for the HashML-DSA and SLH-DSA
  signers.

- The SHA-512 HashML-DSA parameter sets are selectable by their names and object identifiers. Signing and verification apply the standard prehash encoding and preserve the supplied context.

- **The internal interface.** Signing and verification must also be reachable
  with the message representative computed from the message by the
  implementation and no context encoding applied — the operation FIPS 204 calls
  `ML-DSA.Sign_internal` / `Verify_internal`.

- **Key import, export and PKCS wiring.** A key must survive a round trip
  through `PrivateKeyInfo` / `SubjectPublicKeyInfo` and come back byte-identical,
  and a private key must be constructible from its seed alone, from its full
  encoding, or from both.

- Sign-then-verify succeeds across freshly generated keys and messages from empty through 2,048 bytes.

- Register the algorithms where the library's generic lookups can find them, so
  a caller can ask for a key-pair generator or a signer by name or by object
  identifier rather than constructing concrete classes.

- Build under Free Pascal through the `.lpk` package and FPCUnit console project, with the package unit list and project files including the implementation.

- Add no new third-party dependency. The library already depends on
  HashLib4Pascal and SimpleBaseLib4Pascal; the SHA-3/SHAKE primitives ML-DSA
  needs come from the former, extended here for unbounded squeezing.

- For all three ML-DSA parameter sets, preserve exact FIPS 204 seeded key generation and signing with caller-supplied 32-byte `rnd`, including all-zero `rnd` for deterministic signing. Return standard raw key and signature encodings, accept valid signatures, and reject invalid signatures.

- Support signing and verification of already-encoded internal message bytes `M'` without adding another external-message prefix. This permits pure input with contexts of 0 to 255 bytes and prehash input prepared by the caller according to FIPS 204, including its hash identifier and digest. The prehash input may use SHA2-224, SHA2-256, SHA2-384, SHA2-512, SHA2-512/224, SHA2-512/256, SHA3-224, SHA3-256, SHA3-384, SHA3-512, SHAKE-128, or SHAKE-256; dedicated native hash selectors beyond those already required are optional.

- Also support signing and verification using a supplied 64-byte message representative `mu`, without deriving another representative from it or adding a message/context prefix. Preserve the existing message-input behavior. Fixed-width APIs enforce input sizes through their types or caller preconditions; dynamically sized supplied-`mu` interfaces must reject representatives whose length is not 64 bytes.

## Interface

### ML-DSA parameters

Kind: api_group
Location: CryptoLib/src/Crypto/Parameters/ClpMlDsaParameters.pas; CryptoLib/src/Interfaces/Crypto/Parameters/ClpIMlDsaParameters.pas

`ClpMlDsaParameters` / `ClpIMlDsaParameters`:

```pascal
type
  IMlDsaParameterSet = interface(IInterface)
    function GetName: String;
    function GetPrivateKeyLength: Int32;
    function GetPublicKeyLength: Int32;
    function GetSeedLength: Int32;
    property Name: String read GetName;
    property PrivateKeyLength: Int32 read GetPrivateKeyLength;
    property PublicKeyLength: Int32 read GetPublicKeyLength;
    property SeedLength: Int32 read GetSeedLength;
  end;

  IMlDsaParameters = interface(IInterface)
    function GetName: String;
    function GetParameterSet: IMlDsaParameterSet;
    function GetOid: IDerObjectIdentifier;
    function GetPreHashOid: IDerObjectIdentifier;
    function GetIsPreHash: Boolean;
    property Name: String read GetName;
    property ParameterSet: IMlDsaParameterSet read GetParameterSet;
    property Oid: IDerObjectIdentifier read GetOid;
    property PreHashOid: IDerObjectIdentifier read GetPreHashOid;
    property IsPreHash: Boolean read GetIsPreHash;
  end;
```

`TMlDsaParameterSet` exposes the three bare parameter sets as class properties
`MlDsa44`, `MlDsa65`, `MlDsa87`, plus
`class function FromName(const AName: String): IMlDsaParameterSet`.

`TMlDsaParameters` exposes six named parameter objects as class properties —
`MlDsa44`, `MlDsa65`, `MlDsa87` and the pre-hash `MlDsa44WithSha512`,
`MlDsa65WithSha512`, `MlDsa87WithSha512` — together with
`GetByName`, `GetByOid`, `ByName` and `ByOid`. The registered names are exactly
`'ML-DSA-44'`, `'ML-DSA-65'`, `'ML-DSA-87'`, `'ML-DSA-44-WITH-SHA512'`,
`'ML-DSA-65-WITH-SHA512'` and `'ML-DSA-87-WITH-SHA512'`.

### ML-DSA key types

Kind: type_family
Location: CryptoLib/src/Crypto/Parameters/ClpMlDsaParameters.pas; CryptoLib/src/Interfaces/Crypto/Parameters/ClpIMlDsaParameters.pas

```pascal
type
  IMlDsaKeyParameters = interface(IAsymmetricKeyParameter)
    function GetParameters: IMlDsaParameters;
    property Parameters: IMlDsaParameters read GetParameters;
  end;

  IMlDsaPublicKeyParameters = interface(IMlDsaKeyParameters)
    function GetEncoded(): TCryptoLibByteArray;
  end;

  TMlDsaPrivateKeyFormat = (SeedOnly, EncodingOnly, SeedAndEncoding);

  IMlDsaPrivateKeyParameters = interface(IMlDsaKeyParameters)
    function GetEncoded(): TCryptoLibByteArray;
    function GetSeed(): TCryptoLibByteArray;
    function GetPublicKey(): IMlDsaPublicKeyParameters;
    function GetPublicKeyEncoded(): TCryptoLibByteArray;
    function GetPreferredFormat: TMlDsaPrivateKeyFormat;
    function WithPreferredFormat(AFormat: TMlDsaPrivateKeyFormat): IMlDsaPrivateKeyParameters;
  end;

  IMlDsaKeyGenerationParameters = interface(IKeyGenerationParameters)
    function GetParameters: IMlDsaParameters;
    property Parameters: IMlDsaParameters read GetParameters;
  end;
```

`TMlDsaKeyGenerationParameters` derives from `TKeyGenerationParameters` and
implements `IMlDsaKeyGenerationParameters`, so its instances can be used as
either interface.

### TMlDsaPublicKeyParameters.FromEncoding / TMlDsaPrivateKeyParameters.FromEncoding / FromSeed

Kind: method_family
Location: CryptoLib/src/Crypto/Parameters/ClpMlDsaParameters.pas

`TMlDsaPublicKeyParameters` exposes this public static class function:

```pascal
class function FromEncoding(const AParameters: IMlDsaParameters;
  const AEncoding: TCryptoLibByteArray): IMlDsaPublicKeyParameters; static;
```

`TMlDsaPrivateKeyParameters` exposes these public static class functions:

```pascal
class function FromEncoding(const AParameters: IMlDsaParameters;
  const AEncoding: TCryptoLibByteArray): IMlDsaPrivateKeyParameters; static;
class function FromSeed(const AParameters: IMlDsaParameters;
  const ASeed: TCryptoLibByteArray): IMlDsaPrivateKeyParameters; overload; static;
class function FromSeed(const AParameters: IMlDsaParameters;
  const ASeed: TCryptoLibByteArray;
  APreferredFormat: TMlDsaPrivateKeyFormat): IMlDsaPrivateKeyParameters; overload; static;
```

The parameter set is the first argument and the encoded key or seed is the
second. `FromEncoding` imports the standard's public-key or expanded private-key
bytes. `FromSeed` derives the private key from its 32-byte seed; its two-argument
form selects `TMlDsaPrivateKeyFormat.SeedOnly`. The returned interfaces are backed
by the corresponding concrete key classes, so callers can use their `SignRaw`
or `VerifyRaw` methods after a class cast.

### TMlDsaPrivateKeyParameters.SignRaw / TMlDsaPublicKeyParameters.VerifyRaw

Kind: method_family
Location: CryptoLib/src/Crypto/Parameters/ClpMlDsaParameters.pas

The two concrete key classes additionally expose the internal interface, which
takes the message itself and applies no context encoding:

```pascal
function TMlDsaPrivateKeyParameters.SignRaw(const ARnd, AMsg: TCryptoLibByteArray;
  AMsgOff, AMsgLen: Int32): TCryptoLibByteArray;
function TMlDsaPublicKeyParameters.VerifyRaw(const AMsg: TCryptoLibByteArray;
  AMsgOff, AMsgLen: Int32; const ASignature: TCryptoLibByteArray): Boolean;
```

`SignRaw` takes the 32 bytes of randomness first, so passing 32 zero bytes is
the deterministic internal signature.

### TMlDsaKeyPairGenerator

Kind: class
Location: CryptoLib/src/Crypto/Generators/ClpMlDsaGenerators.pas

`TMlDsaKeyPairGenerator.Create`, initialised with
`TMlDsaKeyGenerationParameters.Create(ARandom, AParameters)` — overloaded to
accept an `IMlDsaParameters` or a bare OID — then `GenerateKeyPair()`. The
generator must also be reachable as
`TGeneratorUtilities.GetKeyPairGenerator('ML-DSA')`.

Key generation draws the seed from the supplied `ISecureRandom`, so a fixed
random source makes it reproduce a vector exactly.

### TMlDsaSigner / THashMlDsaSigner

Kind: class_family
Location: CryptoLib/src/Crypto/Signers/ClpMlDsaSigner.pas; CryptoLib/src/Crypto/Signers/ClpHashMlDsaSigner.pas

```pascal
constructor TMlDsaSigner.Create(const AParameters: IMlDsaParameters; ADeterministic: Boolean);
constructor THashMlDsaSigner.Create(const AParameters: IMlDsaParameters; ADeterministic: Boolean);
```

Both implement `ISigner` — `Init(AForSigning, AParameters)`, `Update`,
`BlockUpdate(AInput, AInOff, AInLen)`, `GenerateSignature()`,
`VerifySignature(ASignature)`, `Reset`, `GetMaxSignatureSize`,
`GetAlgorithmName` — and `TMlDsaSigner` also implements `IMlDsaSigner`,
`THashMlDsaSigner` also `IHashMlDsaSigner`. `GetMaxSignatureSize` returns the
standard's signature length: 2420, 3309 and 4627 bytes for ML-DSA-44/65/87.

A signer must also be reachable as `TSignerUtilities.GetSigner(AOid)` and
`TSignerUtilities.GetSigner(AOid, ADeterministic)`, and initialisable through
`TSignerUtilities.InitSigner`.

Randomness and context reach the signer through cipher parameters:

```pascal
TParametersWithRandom.Create(AKey, ARandom)
TParameterUtilities.WithContext(const ACp: ICipherParameters;
  const AContext: TCryptoLibByteArray; AWrapEmptyContext: Boolean = False)
```

The third argument affects only the parameter object. An empty Pascal byte
array is `nil`, so with `AWrapEmptyContext = True` an empty context is still
wrapped in a `TParametersWithContext`; with `False`, the key parameters are
returned unwrapped. Signers treat both cases as the empty context.

### TNistObjectIdentifiers

Kind: class
Location: CryptoLib/src/Asn1/Nist/ClpNistObjectIdentifiers.pas

`TNistObjectIdentifiers` must expose `IdMlDsa44`, `IdMlDsa65`, `IdMlDsa87`,
`IdHashMlDsa44WithSha512`, `IdHashMlDsa65WithSha512` and
`IdHashMlDsa87WithSha512`.

### ML-DSA PKCS factories

Kind: api_group
Location: CryptoLib/src/Factories/

`TPrivateKeyInfoFactory.CreatePrivateKeyInfo`,
`TSubjectPublicKeyInfoFactory.CreateSubjectPublicKeyInfo`,
`TPrivateKeyFactory.CreateKey` and `TPublicKeyFactory.CreateKey` must all
handle ML-DSA keys, and a key must survive the round trip unchanged.

The `PrivateKeyInfo.privateKey` OCTET STRING contains a DER value whose form
is selected by `TMlDsaPrivateKeyFormat`:

| Format | DER value inside `privateKey` |
| --- | --- |
| `SeedOnly` | A context-specific `[0] IMPLICIT OCTET STRING` containing the 32-byte seed. |
| `EncodingOnly` | An `OCTET STRING` containing the expanded private-key encoding. |
| `SeedAndEncoding` | A `SEQUENCE` of two `OCTET STRING` values: the seed first, then the expanded private-key encoding. |

Keys returned by `TMlDsaKeyPairGenerator.GenerateKeyPair()` retain their seed
and default to `SeedAndEncoding`. The two-argument
`TMlDsaPrivateKeyParameters.FromSeed(AParameters, ASeed)` defaults to
`SeedOnly`; its three-argument overload uses the requested format.
`FromEncoding` defaults to `EncodingOnly`. `WithPreferredFormat` changes the
export preference without changing the key material; a seed-containing format
requires an available seed. Export honors that preference, and import accepts
the three DER forms above. If both seed and expanded encoding are supplied,
they must describe the same key.


### SignRawExternalMu / VerifyRawExternalMu

Kind: methods
Location: CryptoLib/src/Crypto/Parameters/ClpMlDsaParameters.pas

Expose these methods on the concrete key classes:

```pascal
// TMlDsaPrivateKeyParameters
function SignRawExternalMu(const ARnd, AMu: TCryptoLibByteArray): TCryptoLibByteArray;
// TMlDsaPublicKeyParameters
function VerifyRawExternalMu(const AMu, ASig: TCryptoLibByteArray): Boolean;
```

`AMu` is exactly 64 bytes; `ARnd` supplies the 32-byte signing randomness. Signing with an invalid `AMu` length raises an argument exception; verification returns false. In particular, an empty array must not select ordinary message hashing. The result uses the parameter set's standard signature encoding. Existing `SignRaw` and `VerifyRaw` keep their message-input behavior.

### ML-KEM and SLH-DSA unit names

Kind: module_family
Location: CryptoLib/src/

The ML-KEM and SLH-DSA integration provides these exact importable units and the
contracts below.

| Unit | Repository-relative location | Required types |
| --- | --- | --- |
| `ClpMlKemParameters` | `CryptoLib/src/Crypto/Parameters/ClpMlKemParameters.pas` | `TMlKemParameters`, `TMlKemPublicKeyParameters`, `TMlKemPrivateKeyParameters`, `TMlKemKeyGenerationParameters` |
| `ClpIMlKemParameters` | `CryptoLib/src/Interfaces/Crypto/Parameters/ClpIMlKemParameters.pas` | `IMlKemParameterSet`, `IMlKemParameters`, `IMlKemKeyParameters`, `IMlKemPublicKeyParameters`, `IMlKemPrivateKeyParameters`, `IMlKemKeyGenerationParameters`, `TMlKemPrivateKeyFormat` |
| `ClpMlKemGenerators` | `CryptoLib/src/Crypto/Generators/ClpMlKemGenerators.pas` | `TMlKemKeyPairGenerator` |
| `ClpMlKemEncapsulator` | `CryptoLib/src/Crypto/Kems/ClpMlKemEncapsulator.pas` | `TMlKemEncapsulator` |
| `ClpMlKemDecapsulator` | `CryptoLib/src/Crypto/Kems/ClpMlKemDecapsulator.pas` | `TMlKemDecapsulator` |
| `ClpIKemEncapsulator` | `CryptoLib/src/Interfaces/Crypto/Kems/ClpIKemEncapsulator.pas` | `IKemEncapsulator` |
| `ClpIKemDecapsulator` | `CryptoLib/src/Interfaces/Crypto/Kems/ClpIKemDecapsulator.pas` | `IKemDecapsulator` |
| `ClpIMlKemEngine` | `CryptoLib/src/Interfaces/Crypto/Kems/MlKem/ClpIMlKemEngine.pas` | `IMlKemEngine` |
| `ClpKemUtilities` | `CryptoLib/src/Crypto/Kems/ClpKemUtilities.pas` | `TKemUtilities` |
| `ClpSlhDsaParameters` | `CryptoLib/src/Crypto/Parameters/ClpSlhDsaParameters.pas` | `TSlhDsaParameters`, `TSlhDsaPublicKeyParameters`, `TSlhDsaPrivateKeyParameters`, `TSlhDsaKeyGenerationParameters` |
| `ClpISlhDsaParameters` | `CryptoLib/src/Interfaces/Crypto/Parameters/ClpISlhDsaParameters.pas` | `ISlhDsaParameterSet`, `ISlhDsaParameters`, `ISlhDsaKeyParameters`, `ISlhDsaPublicKeyParameters`, `ISlhDsaPrivateKeyParameters`, `ISlhDsaKeyGenerationParameters` |
| `ClpSlhDsaGenerators` | `CryptoLib/src/Crypto/Generators/ClpSlhDsaGenerators.pas` | `TSlhDsaKeyPairGenerator` |
| `ClpSlhDsaSigner` | `CryptoLib/src/Crypto/Signers/ClpSlhDsaSigner.pas` | `TSlhDsaSigner` |
| `ClpHashSlhDsaSigner` | `CryptoLib/src/Crypto/Signers/ClpHashSlhDsaSigner.pas` | `THashSlhDsaSigner` |

### ML-KEM parameter and key interfaces

Kind: interface_family
Location: CryptoLib/src/Interfaces/Crypto/Parameters/ClpIMlKemParameters.pas

Expose the following interfaces and enumeration. Interface identifiers may use
project-appropriate unique GUIDs; their literal values are not prescribed.

```pascal
type
  IMlKemParameterSet = interface(IInterface)
    function GetName: String;
    function GetEncapsulationLength: Int32;
    function GetSecretLength: Int32;
    function GetEngine: IMlKemEngine;
    property Name: String read GetName;
    property EncapsulationLength: Int32 read GetEncapsulationLength;
    property SecretLength: Int32 read GetSecretLength;
    property Engine: IMlKemEngine read GetEngine;
  end;

  IMlKemParameters = interface(IInterface)
    function GetName: String;
    function GetParameterSet: IMlKemParameterSet;
    function GetOid: IDerObjectIdentifier;
    property Name: String read GetName;
    property ParameterSet: IMlKemParameterSet read GetParameterSet;
    property Oid: IDerObjectIdentifier read GetOid;
  end;

  IMlKemKeyParameters = interface(IAsymmetricKeyParameter)
    function GetParameters: IMlKemParameters;
    property Parameters: IMlKemParameters read GetParameters;
  end;

  IMlKemPublicKeyParameters = interface(IMlKemKeyParameters)
    function GetEncoded(): TCryptoLibByteArray;
    function GetEncoding: TCryptoLibByteArray;
    property Encoding: TCryptoLibByteArray read GetEncoding;
  end;

  TMlKemPrivateKeyFormat = (
    SeedOnly,
    EncodingOnly,
    SeedAndEncoding);

  IMlKemPrivateKeyParameters = interface(IMlKemKeyParameters)
    function GetEncoded(): TCryptoLibByteArray;
    function GetSeed(): TCryptoLibByteArray;
    function GetPublicKey(): IMlKemPublicKeyParameters;
    function GetPublicKeyEncoded(): TCryptoLibByteArray;
    function GetPreferredFormat: TMlKemPrivateKeyFormat;
    function WithPreferredFormat(AFormat: TMlKemPrivateKeyFormat): IMlKemPrivateKeyParameters;
    function GetEncoding: TCryptoLibByteArray;
    property Encoding: TCryptoLibByteArray read GetEncoding;
    property PreferredFormat: TMlKemPrivateKeyFormat read GetPreferredFormat;
  end;

  IMlKemKeyGenerationParameters = interface(IKeyGenerationParameters)
    function GetParameters: IMlKemParameters;
    property Parameters: IMlKemParameters read GetParameters;
  end;
```

`TMlKemParameters.MlKem512`, `.MlKem768`, and `.MlKem1024` return the corresponding
`IMlKemParameters`. Its static `GetByName(const AName: String): IMlKemParameters`
accepts `ML-KEM-512`, `ML-KEM-768`, and `ML-KEM-1024`. `Name`, `Oid`, and
`ParameterSet` identify the standard algorithm, and the engine and length
properties describe that parameter set.

`TMlKemPublicKeyParameters` implements `IMlKemPublicKeyParameters` and exposes:

```pascal
class function FromEncoding(const AParameters: IMlKemParameters;
  const AEncoding: TCryptoLibByteArray): IMlKemPublicKeyParameters; static;
```

`TMlKemPrivateKeyParameters` implements `IMlKemPrivateKeyParameters` and exposes:

```pascal
class function FromEncoding(const AParameters: IMlKemParameters;
  const AEncoding: TCryptoLibByteArray): IMlKemPrivateKeyParameters; static;
```

`GetEncoded` and `Encoding` expose the standard key bytes. Private keys generated
from randomness retain their seed. `WithPreferredFormat` preserves key material
while selecting `SeedOnly`, `EncodingOnly`, or `SeedAndEncoding` for private-key
serialization. Requesting the current preferred format returns the same key
interface. Selecting a seed-containing format for a key without a seed is invalid. Public-key and private-key factories must accept the corresponding key
interfaces and support SPKI/PKCS round trips.

### ML-KEM generators and KEM operations

Kind: class_and_interface_family
Location: CryptoLib/src/Crypto/Generators/ClpMlKemGenerators.pas; CryptoLib/src/Crypto/Parameters/ClpMlKemParameters.pas; CryptoLib/src/Interfaces/Crypto/Kems/ClpIKemEncapsulator.pas; CryptoLib/src/Interfaces/Crypto/Kems/ClpIKemDecapsulator.pas; CryptoLib/src/Interfaces/Crypto/Kems/MlKem/ClpIMlKemEngine.pas

`TMlKemKeyPairGenerator.Create` constructs an object implementing
`IAsymmetricCipherKeyPairGenerator`, with `Init(const AParameters:
IKeyGenerationParameters)` and `GenerateKeyPair(): IAsymmetricCipherKeyPair`.
`TMlKemKeyGenerationParameters` implements `IKeyGenerationParameters` and
`IMlKemKeyGenerationParameters`, with the constructor:

```pascal
constructor Create(const ARandom: ISecureRandom;
  const AParameters: IMlKemParameters);
```

The returned pair's `Public` and `Private` values support the ML-KEM key interfaces.
The KEM interfaces expose these declarations:

```pascal
type
  IKemEncapsulator = interface(IInterface)

    procedure Init(const AParameters: ICipherParameters);

    function GetEncapsulationLength: Int32;
    function GetSecretLength: Int32;

    procedure Encapsulate(const AEncBuf: TCryptoLibByteArray; AEncOff, AEncLen: Int32;
      const ASecBuf: TCryptoLibByteArray; ASecOff, ASecLen: Int32);

    property EncapsulationLength: Int32 read GetEncapsulationLength;
    property SecretLength: Int32 read GetSecretLength;

  end;

type
  IKemDecapsulator = interface(IInterface)

    procedure Init(const AParameters: ICipherParameters);

    function GetEncapsulationLength: Int32;
    function GetSecretLength: Int32;

    procedure Decapsulate(const AEncBuf: TCryptoLibByteArray; AEncOff, AEncLen: Int32;
      const ASecBuf: TCryptoLibByteArray; ASecOff, ASecLen: Int32);

    property EncapsulationLength: Int32 read GetEncapsulationLength;
    property SecretLength: Int32 read GetSecretLength;

  end;
```

`TMlKemEncapsulator` and `TMlKemDecapsulator` implement the matching interfaces;
each constructor is `Create(const AParameters: IMlKemParameters)`. `Init` accepts
the corresponding public or private key, with `TParametersWithRandom` supplying
explicit randomness for encapsulation. Operations use the supplied buffer
slices, offsets, and lengths; encapsulation writes ciphertext and secret,
and decapsulation writes the recovered or implicit-rejection secret.

The `IMlKemEngine` returned by `ParameterSet.Engine` exposes this deterministic
encapsulation operation, with the key first and the random input second:

```pascal
procedure KemEncrypt(const AEncapKey, ARandBytes: TCryptoLibByteArray;
  const AEncBuf: TCryptoLibByteArray; AEncOff: Int32;
  const ASecBuf: TCryptoLibByteArray; ASecOff: Int32);
```

It implements FIPS 203 encapsulation with the supplied 32-byte random input and
writes ciphertext and shared secret into the indicated output-buffer offsets.

### TKemUtilities and ML-KEM identifiers

Kind: method_family
Location: CryptoLib/src/Crypto/Kems/ClpKemUtilities.pas; CryptoLib/src/Asn1/Nist/ClpNistObjectIdentifiers.pas

`TKemUtilities` provides the following public static class methods:

```pascal
class function GetDecapsulator(const AOid: IDerObjectIdentifier): IKemDecapsulator; overload; static;
    class function GetDecapsulator(const AName: String): IKemDecapsulator; overload; static;
    class function GetEncapsulator(const AOid: IDerObjectIdentifier): IKemEncapsulator; overload; static;
    class function GetEncapsulator(const AName: String): IKemEncapsulator; overload; static;
    class function TryGetDecapsulator(const AOid: IDerObjectIdentifier;
      out ADecapsulator: IKemDecapsulator): Boolean; overload; static;
    class function TryGetDecapsulator(const AName: String;
      out ADecapsulator: IKemDecapsulator): Boolean; overload; static;
    class function TryGetEncapsulator(const AOid: IDerObjectIdentifier;
      out AEncapsulator: IKemEncapsulator): Boolean; overload; static;
    class function TryGetEncapsulator(const AName: String;
      out AEncapsulator: IKemEncapsulator): Boolean; overload; static;
```

The name overloads accept the three `ML-KEM-*` names; the OID overloads accept
the corresponding NIST identifiers. `Get*` returns the requested KEM adapter or
raises for an unknown algorithm; `TryGet*` reports lookup success through its
Boolean return and supplies the adapter through the `out` parameter.
`TNistObjectIdentifiers` exposes `IdAlgMlKem512`, `IdAlgMlKem768`, and
`IdAlgMlKem1024` as the corresponding `IDerObjectIdentifier` values.

### SLH-DSA parameter and key interfaces

Kind: interface_family
Location: CryptoLib/src/Interfaces/Crypto/Parameters/ClpISlhDsaParameters.pas

Expose the following interfaces, with project-appropriate unique interface GUIDs:

```pascal
type
  ISlhDsaParameterSet = interface(IInterface)
    function GetName: String;
    function GetPrivateKeyLength: Int32;
    function GetPublicKeyLength: Int32;
    function GetN: Int32;
    property Name: String read GetName;
    property PrivateKeyLength: Int32 read GetPrivateKeyLength;
    property PublicKeyLength: Int32 read GetPublicKeyLength;
    property N: Int32 read GetN;
  end;

  ISlhDsaParameters = interface(IInterface)
    function GetName: String;
    function GetParameterSet: ISlhDsaParameterSet;
    function GetOid: IDerObjectIdentifier;
    function GetPreHashOid: IDerObjectIdentifier;
    function GetIsPreHash: Boolean;
    property Name: String read GetName;
    property ParameterSet: ISlhDsaParameterSet read GetParameterSet;
    property Oid: IDerObjectIdentifier read GetOid;
    property PreHashOid: IDerObjectIdentifier read GetPreHashOid;
    property IsPreHash: Boolean read GetIsPreHash;
  end;

  ISlhDsaKeyParameters = interface(IAsymmetricKeyParameter)
    function GetParameters: ISlhDsaParameters;
    property Parameters: ISlhDsaParameters read GetParameters;
  end;

  ISlhDsaPublicKeyParameters = interface(ISlhDsaKeyParameters)
    function GetEncoded: TCryptoLibByteArray;
  end;

  ISlhDsaPrivateKeyParameters = interface(ISlhDsaKeyParameters)
    function GetEncoded: TCryptoLibByteArray;
    function GetPublicKey: ISlhDsaPublicKeyParameters;
    function GetPublicKeyEncoded: TCryptoLibByteArray;
  end;

  ISlhDsaKeyGenerationParameters = interface(IKeyGenerationParameters)
    function GetParameters: ISlhDsaParameters;
    property Parameters: ISlhDsaParameters read GetParameters;
  end;
```

Keep `CryptoLib/src/Interfaces/Crypto/Signers/SlhDsa/ClpISlhDsaEngine.pas`
available for project-file references. Its internal types and methods are
implementation choices; no parameter-set engine getter is required by this
contract. Callers use the key and signer interfaces below.

### SLH-DSA parameter identifiers and factories

Kind: class_family
Location: CryptoLib/src/Crypto/Parameters/ClpSlhDsaParameters.pas

`TSlhDsaParameters` exposes these exact class-property names, each returning an
`ISlhDsaParameters`:

```text
SlhDsaSha2_128s
SlhDsaShake_128s
SlhDsaSha2_128f
SlhDsaShake_128f
SlhDsaSha2_192s
SlhDsaShake_192s
SlhDsaSha2_192f
SlhDsaShake_192f
SlhDsaSha2_256s
SlhDsaShake_256s
SlhDsaSha2_256f
SlhDsaShake_256f
SlhDsaSha2_128sWithSha256
SlhDsaShake_128sWithShake128
SlhDsaSha2_128fWithSha256
SlhDsaShake_128fWithShake128
SlhDsaSha2_192sWithSha512
SlhDsaShake_192sWithShake256
SlhDsaSha2_192fWithSha512
SlhDsaShake_192fWithShake256
SlhDsaSha2_256sWithSha512
SlhDsaShake_256sWithShake256
SlhDsaSha2_256fWithSha512
SlhDsaShake_256fWithShake256
```

Each name selects the FIPS 205 parameter set and, when present, its prehash.
The static `GetByName(const AName: String): ISlhDsaParameters` accepts the
canonical names such as `SLH-DSA-SHA2-128F` and
`SLH-DSA-SHA2-128F-WITH-SHA256`, with case-insensitive lookup. Returned `Name`
values use uppercase names. Prehash suffixes are `WITH-SHA256` for SHA2 at 128,
`WITH-SHA512` for SHA2 at 192/256, `WITH-SHAKE128` for SHAKE at 128, and
`WITH-SHAKE256` for SHAKE at 192/256; the same pattern applies to both `S` and `F`.
`GetIsPreHash`/`IsPreHash` distinguishes pure from prehash signing, and `Oid`
and `PreHashOid` identify the algorithm and selected digest.

The concrete key classes implement their respective key interfaces and provide
these public static class factories (parameter set first, encoding second):

```pascal
class function TSlhDsaPublicKeyParameters.FromEncoding(
  const AParameters: ISlhDsaParameters;
  const AEncoding: TCryptoLibByteArray): ISlhDsaPublicKeyParameters;
class function TSlhDsaPrivateKeyParameters.FromEncoding(
  const AParameters: ISlhDsaParameters;
  const AEncoding: TCryptoLibByteArray): ISlhDsaPrivateKeyParameters;
```

Factory results support a cast to the corresponding concrete class, which
provides these raw operations without external context/prehash encoding:

```pascal
function TSlhDsaPrivateKeyParameters.SignRaw(const AOptRand: TCryptoLibByteArray;
  const AMsg: TCryptoLibByteArray; AMsgOff, AMsgLen: Int32): TCryptoLibByteArray;
function TSlhDsaPublicKeyParameters.VerifyRaw(const AMsg: TCryptoLibByteArray;
  AMsgOff, AMsgLen: Int32; const ASignature: TCryptoLibByteArray): Boolean;
```

Raw encodings and raw operations follow FIPS 205. `SignRaw` receives optional
randomization first and the selected message slice second.

### X.509 certificate generation with an alternative signature

Kind: method_family
Location: CryptoLib/src/Interfaces/X509/ClpIX509Generators.pas; CryptoLib/src/X509/ClpX509Generators.pas

`IX509V3CertificateGenerator` and its implementation
`TX509V3CertificateGenerator` expose both overloads:

```pascal
function Generate(const ASignatureFactory: ISignatureFactory): IX509Certificate; overload;
function Generate(const ASignatureFactory: ISignatureFactory;
  AIsCritical: Boolean;
  const AAltSignatureFactory: ISignatureFactory): IX509Certificate; overload;
```

Preserve the existing one-argument behavior. The three-argument overload
generates a certificate with a primary signature from `ASignatureFactory`
and alternative-signature algorithm and value extensions produced using
`AAltSignatureFactory`. `AIsCritical` controls the critical flag of those
alternative-signature extensions. The resulting signatures must verify with
their respective public keys, including when the certificate carries a delta
certificate descriptor. Callers must be able to invoke either overload through
`IX509V3CertificateGenerator`.

### SLH-DSA key generation, signing, and PKCS integration

Kind: class_family
Location: CryptoLib/src/Crypto/Generators/ClpSlhDsaGenerators.pas; CryptoLib/src/Crypto/Parameters/ClpSlhDsaParameters.pas; CryptoLib/src/Crypto/Signers/ClpSlhDsaSigner.pas; CryptoLib/src/Crypto/Signers/ClpHashSlhDsaSigner.pas

`TSlhDsaKeyPairGenerator.Create` implements `IAsymmetricCipherKeyPairGenerator`
with `Init(const AParameters: IKeyGenerationParameters)` and
`GenerateKeyPair: IAsymmetricCipherKeyPair`. `TSlhDsaKeyGenerationParameters`
implements `IKeyGenerationParameters`, with these constructors:

```pascal
constructor Create(const ARandom: ISecureRandom;
  const AParameters: ISlhDsaParameters); overload;
constructor Create(const ARandom: ISecureRandom;
  const AParametersOid: IDerObjectIdentifier); overload;
```

`TSlhDsaSigner` and `THashSlhDsaSigner` both implement the existing `ISigner`
interface and expose `Create(const AParameters: ISlhDsaParameters;
ADeterministic: Boolean)`. They provide `Init`, `Update`, `BlockUpdate`,
`GenerateSignature`, `VerifySignature`, `Reset`, `GetAlgorithmName`, and
`GetMaxSignatureSize` with these signatures on each signer class:

```pascal
function GetAlgorithmName: String;
procedure Init(AForSigning: Boolean; const AParameters: ICipherParameters);
procedure Update(AInput: Byte);
procedure BlockUpdate(const AInput: TCryptoLibByteArray; AInOff, AInLen: Int32);
function GetMaxSignatureSize: Int32;
function GenerateSignature: TCryptoLibByteArray;
function VerifySignature(const ASignature: TCryptoLibByteArray): Boolean;
procedure Reset;
```

The Boolean constructor argument selects deterministic signing. The hash signer applies
the parameter set's prehash; both signers accept the existing
`TParameterUtilities.WithContext` and `WithRandom` wrappers.

Register the listed parameter sets with the existing `TGeneratorUtilities`,
`TSignerUtilities.GetSigner`/`InitSigner`, public/private key factories, and
SPKI/PKCS factories. Preserve raw key material on encoding/import round trips.
`TNistObjectIdentifiers` exposes `IdSlhDsaSha2_256f`, `IdSlhDsaShake_256f`,
`IdHashSlhDsaSha2_256fWithSha512`, and `IdHashSlhDsaShake_256fWithShake256`
for the corresponding NIST algorithm OIDs. Signer names follow the canonical
parameter name, including the prehash suffix where applicable.
