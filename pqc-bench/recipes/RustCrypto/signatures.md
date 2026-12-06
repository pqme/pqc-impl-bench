# RustCrypto/signatures

Rust toolchain. Cargo compiles at test time, after patches are applied, so the
image build only warms the dependency cache — it builds the whole workspace's
test targets so the patched recompile is incremental.

`language = "rust"` because Rust co-locates `#[cfg(test)]` with the
implementation, so the fix/test split is re-derived at hunk level instead of
trusting the dataset's file-level split.

## Repo default

Every crate in the workspace, every test binary. `--no-fail-fast` runs all
binaries — lib unittests, integration, doctests — in each phase; without it cargo
stops at the first failing binary, which hides later tests and inflates
`R2_NOT_RUN_TO_R3_PASS`. `--test-threads=1` keeps output deterministic. `R2_FAIL_TO_R3_PASS` stays
bounded to the fix under test; the workspace breadth is there to widen
`R2_PASS_TO_R3_PASS` coverage.

## RustCrypto__signatures-877

Fills the previously empty `ml-dsa` crate with the complete FIPS 204
implementation. Focused evaluation runs the three NIST ACVP programs (key-gen,
sig-gen, sig-ver).

The broad command is split in two: it first preserves coverage for every
unaffected workspace crate (`--exclude ml-dsa`), then runs the complete ML-DSA
package with all features. Splitting the phases stops an expected R2 ML-DSA
compile failure from hiding unrelated results.
