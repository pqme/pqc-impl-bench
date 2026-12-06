# Individual PR-case grading

The 15 tasks use 10,991 frozen PR-case targets. Adapters report vectors, scenarios,
and repeated trials inside selected PR tests; they do not add ACVP tests.
Source hashes, catalogs, and reporting overlays are bound to each grading reference.

## Run

Prepare local base images using the [replication guide](../../../replication/README.md);
this runner does not pull or build images.
Run from the repository root with a fresh output directory:

```bash
# Reference phases; omit --instance-id to run all tasks sequentially.
PYTHONPATH=pqc-bench python3 -m pqc_bench cases run \
  --manifest pqc-bench/.local-images/instances.jsonl \
  --instance-id cloudflare__circl-470 --output /tmp/pr-reference

# Candidate grading against frozen targets.
PYTHONPATH=pqc-bench python3 -m pqc_bench evaluate \
  --manifest pqc-bench/.local-images/instances.jsonl \
  --instance-id cloudflare__circl-470 --candidate-patch /absolute/path/model.patch \
  --output /tmp/pr-candidate
```

The selected manifest supplies the tasks, validated image references, and adapters.
Omitting `--manifest` selects the historical manifest, not freshly rebuilt images.

R1 is base, R2 adds `test_patch`, and R3 adds gold. `--phase R3` selects only R3.
Cargo tasks can use `--fetch-dependencies` to populate caches before offline
build/test execution. Tests run in disposable containers with networking disabled.

## Results

- `R1.json`, `R2.json`, `R3.json` and logs record reference outcomes.
- Per-phase `report.json` records individual cases and operation/group totals.
- `comparison.json` records reference transitions.
- `evaluation.json` scores the candidate against fixed targets.

Cases retain their ID, parent test, operation, group, input fingerprint, status,
and reason. `PASSED`, `FAILED`, `SKIPPED`, `ERROR`, and `NOT_RUN` are distinct.
Unreached cases are not counted as observed failures. Native early exits remain
visible, and NIST group/case IDs appear only when supplied by the PR fixture.

`FAIL_TO_PASS` combines `R2_FAIL_TO_R3_PASS` and `R2_NOT_RUN_TO_R3_PASS`;
`PASS_TO_PASS` uses `R2_PASS_TO_R3_PASS`. Candidate failures, skips, and unexecuted
targets remain in the denominator. Gold-skipped cases are reported but are not
grading targets. Invalid evidence is rejected. Candidate results never redefine
the targets.

Randomized trials use fixed, fingerprinted inputs. Frozen PR tests and fixtures
are protected from candidate edits. [Reviewed Rust splits](../../patch_splits/README.md)
handle shared files and hidden-test dependencies explicitly.

[evidence/](evidence/) retains historical phase archives and checksums. Use
`cases --help` for comparison and reference-maintenance commands; `cases freeze`
changes published targets and is not part of normal replication.
