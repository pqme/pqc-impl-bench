# AAAI workshop R1/R2/R3 validation — 2026-11-10

> Historical evidence from 2026-11-10, before the OpenSSL split and individual-case
> grading. The current dataset has 15 tasks. For current execution, use the
> [replication guide](../../../replication/README.md).

**14/14 instances validated; 42 phases executed.** All R3 parsed results pass,
and every approved evaluation target list matches the selected manifest.
All 14 base images were built (Docker cache allowed), verified at the pinned
base commit with no tracked changes, and tagged locally. No images were pushed.

| Instance | R1 results | R2 results | R3 results | Validation |
|---|---:|---:|---:|---|
| `cloudflare__circl-470` | 0 | 3 | 3 | Pass |
| `cloudflare__circl-480` | 0 | 0 | 9 | Pass |
| `cloudflare__circl-512` | 0 | 0 | 38 | Pass |
| `open-quantum-safe__liboqs-1919` | 0 | 0 | 12 | Pass |
| `open-quantum-safe__liboqs-2175` | 12 | 12 | 12 | Pass |
| `openjdk__jdk-13987b42` | 1 | 1 | 1 | Pass |
| `openjdk__jdk-21364` | 1 | 1 | 1 | Pass |
| `openssl__openssl-26715` | 0 | 0 | 3 | Pass |
| `orion-rs__orion-431` | 0 | 0 | 2 | Pass |
| `orion-rs__orion-654` | 0 | 0 | 3 | Pass |
| `randombit__botan-3893` | 0 | 0 | 9 | Pass |
| `RustCrypto__signatures-877` | 0 | 0 | 3 | Pass |
| `vlang__v-26711` | 0 | 0 | 13 | Pass |
| `Xor-el__CryptoLib4Pascal-115` | 0 | 0 | 27 | Pass |

R3 produced **136 parsed test results**, all passing. These are PR test
results, not external ACVP case counts. Counts include parent results where the
repository parser reports them. A zero count or nonzero exit at R1/R2 can be
expected when the tests or implementation do not yet exist; validation checks
the observed transitions and the approved targets.

## Recorded evidence

- [summary.csv](summary.csv) and [summary.json](summary.json): counts, phase exit codes, validation, and image verification.
- [images.json](images.json): 14 local image IDs, base commits, recipe digests, and anonymized registry placeholders retained as provenance; these are not usable image addresses.
- [run.json](run.json): exact input manifest SHA-256 and run timestamps.
- [inputs.json](inputs.json): hashes of the generated Dockerfiles and applied patch files.
- [logs.tar.gz](logs.tar.gz): build/runner logs, all 42 phase logs, and image base-verification logs.
- Each instance directory contains its parsed per-test statuses, report, and result record.
- [harness-provenance.json](harness-provenance.json) and [harness-working-tree.diff](harness-working-tree.diff): harness source provenance.

Each phase uses a fresh container. Base images contain the harness patch files
under `/tmp`, but the patches are not applied to the base checkout. The recipe's
focused PR test command is used; broad suites and external ACVP are separate.

## Recipe provenance note

CryptoLib4Pascal's input manifest records an older recipe digest. Git commit
`6fc1a9357395827371706c4edabee17842257c42` changed only `full_test_command`;
its focused test command is unchanged. This run records the current digest.
See [recipe-drift.json](recipe-drift.json). The input manifests were not changed
by this evaluation run.

## Historical distribution note

The original GHCR upload instructions are obsolete. Registry fields in this
release contain anonymized placeholders, and the original build contexts are
not distributed. Do not use these fields to pull or push images. Current
replication builds images locally using `replication/build_images.py` from the
repository root. The recorded phase results above are unchanged.
