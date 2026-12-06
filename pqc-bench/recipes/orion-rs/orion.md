# orion-rs/orion

Two instances, siblings of each other: #431 adds a native pure-Rust FIPS 203
ML-KEM-512/768/1024, and #654 adds the signature-side FIPS 204
ML-DSA-44/65/87.

## Build

Cargo builds the library after the phase patches are applied. The image build
only warms the base dependency graph, because neither the ML-KEM nor the ML-DSA
modules exist at the pinned base.

## orion-rs__orion-431 (repo default)

The focused command runs the two NIST ACVP integration tests: deterministic key
generation for all three parameter sets, and deterministic
encapsulation/decapsulation. The test modules and vectors are test-side;
field/ring arithmetic, NTT, sampling, serialization, K-PKE and the public ML-KEM
APIs all remain fix-side.

The broad command covers every library, unit, integration and documentation test
with all Orion features enabled. `--no-fail-fast` keeps a failing target from
hiding later targets from the recorded broad result.

## orion-rs__orion-654

Same build; the scoring scope is the ML-DSA NIST vector tests rather than
ML-KEM's.

Focused: deterministic key generation, signature generation and signature
verification for all three parameter sets, against NIST's published ACVP
`internalProjection` vectors. Field/ring arithmetic, NTT, sampling, packing,
hint handling and the public ML-DSA APIs all stay fix-side.

Broad: adds the C2SP/Wycheproof signing and verification suites the PR also
vendors, which exercise malformed inputs and seed handling.
