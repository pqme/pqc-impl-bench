# vlang/v

#26711 adds the pure-V FIPS 204 ML-DSA module. The compiler is built at the
frozen base commit before any patches are applied; each phase then compiles the
selected library tests against that compiler.

## Why the bootstrap artifacts are pinned

V's default make target follows moving `vc`/`tccbin` branches. `build_commands`
pins the `vc` artifact generated from this exact V base, plus the
contemporaneous Linux tcc/libgc bundle, so the frozen source stays buildable when
bootstrap syntax changes upstream.

## Test scope

The ML-DSA test exercises all three parameter sets, deterministic and randomized
signing, context and pre-hash handling, malformed inputs, and the bundled
vectors.

The source PR's scraper did not recognise V's `*_test.v` convention, so the exact
test files and the generated-vector support are forced into `test_patch` through
`test_patch_files`.

## Why `-stats`

It is what makes the targets legible. Without it `v test` prints a single
aggregate line per `_test.v` file, so the whole module collapses to one result.
With it the runner prints one line per test *function* —

```
OK [ 1/13] 121.558 ms 37 asserts | x.crypto.mldsa.test_keygen_sign_verify()
```

— which the `vtest` parser turns into thirteen file-qualified targets. It costs
nothing: the module's tests run in well under a second either way.

## Fix-enabled

`mldsa_test.v` is test-side, so at R1 it does not exist and at R2 it cannot
compile, because the `x.crypto.mldsa` module is fix-side. Neither phase emits a
per-function line, and all thirteen appear only at R3.

## Broad command

Regression coverage for the complete standard and experimental crypto library
trees, including the new streaming SHA-3 XOF tests. Both trees run even when the
first reports failures. The grouped command keeps patch application ahead of the
complete suite and returns failure if either invocation fails, rather than
silently returning only the second status; if one process is interrupted, its
abnormal status is retained for the parser to reject.
