# open-quantum-safe/liboqs

A CMake/Ninja C project, two workshop instances, each with its own override.

`language` is omitted (so `generic`) because C keeps tests in separate files and
the dataset's file-level split is already correct.

## Two quirks the harness has to absorb

1. **Re-configure, not just rebuild.** Patches change C source after the image is
   built, so the test command must rebuild. liboqs also copies its public headers
   into `build/include` at *configure* time, so a fix that edits a header is
   invisible to a plain `cmake --build`. Every phase therefore re-runs `cmake -B
   build` before building.
2. **No ctest registrations and no pytest KEM driver at these commits.**
   Correctness is the `test_kem <Alg>` / `test_sig <Alg>` binaries, where exit 0
   means pass. The commands drive them per algorithm and print pytest-style
   summary lines so the existing `pytest` parser can read them.

`build_commands` warms configure + compile in the image (~40s) and the test
command redoes both after patches are applied. `|| true` keeps a transient
warm-up problem from failing the image build; the real build is verified per
phase.

## The repo default targets an instance that is not in the manifest

The top-level `test_command` is the **full** functional suite — a full build of
all algorithms, then every KEM (`test_kem`, 35) and stateless SIG (`test_sig`,
224) correctness check. It was written for an NTRU header fix that is not in the
current manifest, and all two workshop instances below override it.

Its reasoning, for the record: a KEM fix can only flip KEM tests, so FAIL_TO_PASS
stays bounded to the touched algorithms while running everything maximises
PASS_TO_PASS regression coverage. The SIG sweep dominates runtime (~7 min/phase),
which is the cost of full coverage, paid once per instance at discovery and then
frozen. Excluded: `test_sig_stfl` (stateful signatures, special setup) and the
KAT, constant-time and code-convention checks, which need astyle/valgrind and are
infrastructure rather than function.

If the build fails, the `&&` chain stops and no lines are emitted, so that phase
shows 0 tests — which is itself the signal that the patch did not compile.

## open-quantum-safe__liboqs-1919

"Add ML-DSA / FIPS 204 final", the signature-side counterpart of #1899, closing
the same issue (#1891). It replaces the `ML-DSA-*-ipd` registrations with the
approved FIPS 204 ones and extends `tests/test_acvp_vectors.py` with four ML-DSA
cases — keyGen, deterministic and randomised sigGen, sigVer — driven through
`vectors_sig`, plus the FIPS204 vectors #1899 had already landed unused.

The focused command selects the twelve exact pytest node IDs for these four
signature operations and three parameter sets. It builds only `vectors_sig`;
unchanged ML-KEM tests are no longer selected. The selected functions are added
or rewritten in the PR's test patch.

**Unlike #1899 this is `R2_NOT_RUN_TO_R3_PASS`, not an observed flip.** R1 has no selected
test IDs. At R2 the rewritten `tests/vectors_sig.c` requires the re-vendored
`pqcrystals_ml_dsa_{44,65,87}_ref_{signature,verify}_internal` symbols, so the
build fails before pytest runs. R3 supplies those symbols and all twelve tests
pass. The measured focused counts are **R1 0, R2 0, R3 12**; `R2_PASS_TO_R3_PASS` and
collateral are empty.

The previous whole-file command recorded 15/0/21 and included nine already
passing ML-KEM tests. Its results and the new logs are retained under
[`validation/pr-test-selection/open-quantum-safe__liboqs-1919/`](../../validation/pr-test-selection/open-quantum-safe__liboqs-1919/).
The twelve frozen evaluation targets are unchanged. The broader ML-DSA command
remains a separate diagnostic.

## open-quantum-safe__liboqs-2175

Builds the twelve pure SLH-DSA parameter sets and reports **one result per set**
rather than a single aggregate: `PASSED test_sig::<ALG>` / `FAILED
test_sig::<ALG>` lines feed the pytest parser, so the frozen targets are named
(`test_sig::SLH_DSA_PURE_SHAKE_128S` and its eleven siblings) instead of one
opaque `functional_test`. Measured on the frozen image: configure+build 3s, and
66s for all twelve — the small `s` variants dominate at 4-14s each, the fast `f`
variants are 1-3s — so the finer granularity is nearly free.

**The algorithm list is hardcoded on purpose.** `test_sig` with no arguments
prints every *registered* name, not every *enabled* one, so a derived loop would
emit 156 rows at R3 (144 of them "not enabled" failures) and, at base, no SLH-DSA
rows at all — which would turn a clean runtime flip into a fix-enabled instance.
With the names fixed, R1/R2 run each one and report "not enabled" (exit 1),
giving twelve FAILED rows, and R3 gives twelve PASSED rows: twelve FAIL_TO_PASS
targets.

The broad command builds the whole family and sweeps every registered SLH-DSA
name, adding the 144 pre-hash variants to the twelve pure ones. At base no
SLH-DSA name is registered, so the filtered list is empty and the broad phase
reports no test there; at R3 all 156 run.
