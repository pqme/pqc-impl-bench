# cloudflare/circl

Cloudflare's Go crypto library, a normal Go module. Tests live in `*_test.go`
files generated from `sign/dilithium/templates/*`, so the dataset's file-level
split is correct and the default `generic` patch builder applies. `go test -json`
feeds the `go` parser, and `GOTOOLCHAIN=auto` fetches the toolchain the module's
`go.mod` pins.

Four instances, each with its own override.

## The repo default targets an instance that is not in the manifest

The top-level `test_command` was written for #517 ("sign/mldsa: Add test for
ML-DSA signature verification"), which is not in the current manifest. All four
instances below override it, so the default never runs; it is kept because the
schema requires `test_command` at the repo level.

For the record on #517: it added the production helper `unsafeVerifyInternal`
(ML-DSA `Verify_internal`) to `sign/mldsa/mldsa*/dilithium.go` and a new ACVP
`sigVer` subtest calling it. At R2 the generated `acvp_test.go` references a
helper that does not exist yet, so the mldsa packages fail to compile — no test
runs at R2 and the ACVP tests appear only at R3.

## cloudflare__circl-470

ML-KEM ACVP vectors, scoped to `./kem/mlkem`.

## cloudflare__circl-480

Adds FIPS 204 ML-DSA-44/65/87 with ACVP key-generation and signature vectors
while retaining the legacy Dilithium packages. A large algorithm PR, because it
also removes the old AES modes and updates the generic signature API. Focused
evaluation stays on the three new ML-DSA packages.

## cloudflare__circl-512

Adds all twelve FIPS 205 SLH-DSA parameter sets, pure and pre-hash signatures,
and ACVP key-generation / signature-generation / verification vectors. The vector
archives and `*_test.go` files are test-side; the implementation, scheme registry
and production helpers are fix-side.

The focused command pins `TgID_3` so one test group per operation runs rather
than the full set, which keeps the frozen gate affordable.
