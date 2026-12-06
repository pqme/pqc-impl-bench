# Xor-el/CryptoLib4Pascal

#115 adds ML-KEM (FIPS 203), ML-DSA (FIPS 204) and SLH-DSA (FIPS 205) to a
Pascal/Delphi crypto library. The first Pascal instance in the benchmark: Free
Pascal compiles through Lazarus' `lazbuild`, driven by the project's own `.lpk`
package and `.lpi` project files rather than a package manager.

## Why the sibling libraries are pinned to odd revisions

CryptoLib4Pascal needs two sibling libraries by the same author, and **no
released pair of them builds this commit**. HashLib v4.2 lacks `IXOFStream`,
which the patched `ClpXof.pas` requires, while v4.3 removes
`EArgumentHashLibException`, which the repository's own `ScryptTests.pas` still
raises.

So HashLib is pinned to the last commit before this PR merged — the revision the
author developed against — and SimpleBaseLib to the v2.8 tag.

Package *links* are registered at the base commit rather than built: `lazbuild`
re-reads each `.lpk` at build time, so the unit list the fix patch adds to
`CryptoLib4PascalPackage.lpk` is picked up in the phase that applies it.

Debian ships `lazbuild` under a versioned directory and not on PATH. The build
links the `default` alternative rather than globbing, because the glob also
matches the versioned directory, and two sources make `ln` treat the target as a
directory and fail.

## Focused scope

The console runner registers one FPCUnit suite class per area; the ML-DSA class
is `TTestMlDsa`, and `--suite=` selects exactly one class.

`--format=plain` is what makes the 27 cases legible: the default XML writer emits
no per-case verdict the parser can key on, and `--format=plainnotiming` drops the
timing field the `fpcunit` parser anchors each case line on.

**`lazbuild`'s output is deliberately not redirected.** The harness recognises a
broken build by the compiler's `Error:` lines. The `&&` matters as much:
`build_commands` leave a binary from the base commit in the image, so a phase
whose rebuild fails must stop rather than run that stale executable and report
the base commit's results as its own.

This is a fix-enabled instance. `MlDsaTests.pas` is test-side, so `TTestMlDsa`
does not exist at R1, and at R2 the test units cannot compile against a base
library that has no ML-DSA signer: all 27 cases appear only at R3.

## Broad scope

Covers the other two standards this PR adds. `--suite=` takes a single class, so
the suites are invoked in turn and their reports appended; the parser sums the
per-report case counts. It keeps running after a failing suite but returns
non-zero if any failed, and preserves an abnormal status (a crash or a kill) so
the parser rejects a truncated sweep.

**The SLH-DSA class is `TTestSlhDsaFast`.** `SlhDsaTests.pas` registers that one
and leaves `TTestSlhDsaSlow` commented out, so the suite that matches the unit's
name is not the suite that exists. A name no class answers to is the failure the
broad command's guard exists for — the runner prints "No tests selected." and
exits 0, so without the guard a mistyped suite is indistinguishable from one that
passed.

Only the broad command needs it: a mistyped focused suite yields zero results at
R3, which `run_instance.py` already refuses as an invalid run.

## Why `test_patch_files` lists 120 paths

The dataset's test detector matches `/test/`, `/tests/` and `-tests/`, but this
project's suite lives in `CryptoLib.Tests/`, so every one of its 120 files was
classified as implementation and the PR arrived with an **empty test_patch**.

The detector is a deliberate port of the synthesizer's own rules and must not
drift from them, so the whole subtree is routed through `test_patch_files`
instead: the test project, its FPCUnit units, and the NIST KAT/ACVP vector data
they read.
