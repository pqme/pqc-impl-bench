# Reviewed Rust patch splits

`RustCrypto__signatures-877`, `orion-rs__orion-431`, and `orion-rs__orion-654`
separate embedded tests from implementation changes. Both manifests contain the
reviewed patches; recorded hashes prevent silent regeneration with heuristic splits.

For reference reconstruction, apply **base → test_patch → patch**. The test patch
can create incomplete source fragments, so an R2 build failure is `NOT_RUN`.
Both patches together reproduce the pinned upstream tree.

For model candidates, the grader omits unselected embedded-test fragments that
would conflict with base-relative implementation files. Selected integration
tests, fixtures, and reporting overlays remain fixed. RustCrypto's reviewed
development dependencies and benchmark registration are merged into the candidate
Cargo manifest without replacing production dependencies. Reports record these
adjustments and verify their fingerprints.

Reference evidence is retained under
[manual-split-20261114](../experiments/individual_cases/evidence/manual-split-20261114/) and
[test-dependencies-20261116](../experiments/individual_cases/evidence/test-dependencies-20261116/).
The latter supersedes RustCrypto's earlier reference. Current runners stage
manifest patches; embedded historical patch copies in base images are not authoritative.

To replay a split from a historical manifest and local upstream clone:

```bash
PYTHONPATH=pqc-bench python3 -m pqc_bench.manual_splits \
  --manifest /path/to/historical-instances.jsonl --instance-id orion-rs__orion-431 \
  --repository /path/to/orion-clone --output /tmp/replayed-split
```
