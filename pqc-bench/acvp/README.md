# ACVP conformance

The paper harness uses `--candidate-full-scope`, with task text from `acvp_issue`.

| Family | Tasks | Cases per task | Assigned evaluations |
| --- | ---: | ---: | ---: |
| ML-KEM | 5 | 435 | 2,175 |
| ML-DSA | 8 | 1,335 | 10,680 |
| SLH-DSA | 2 | 1,248 | 2,496 |
| Total | 15 | | 15,351 |

Vectors are pinned to `975de31eb83d87039ec88934fdc47d8c312b892d`.
[ML-DSA TR1](TR1.md) adds 720 cases per ML-DSA task. These are evaluations across
tasks, not distinct vectors.

## Run

Follow the [replication setup](../../replication/README.md) to fetch vectors,
cache dependencies, and prepare images. From the repository root:

```bash
python3 pqc-bench/run_acvp.py --candidate-full-scope \
  --manifest pqc-bench/.local-images/instances.jsonl \
  --instance-id cloudflare__circl-480 --patch /absolute/path/model.patch \
  --output /tmp/circl480-candidate
```

Use a new or empty output directory. The image must already be available locally;
`--image` overrides the manifest reference. Containers run without networking.
Only the candidate patch is applied to the base; no gold or PR test patch is added.
Drivers receive prompts, while expected answers stay on the host.

`report.json` contains totals, per-set states, and individual case verdicts.
Build failures, missing interfaces, and unexecuted cases remain in the denominator.
`HARNESS_ERROR` requires investigation or regrading. Logs and responses are saved
beside the report. PR diagnostic grading runs separately with hidden PR tests.

## Reference calibration

Replace `--patch PATH` with `--gold-plus-acvp`. This applies gold plus the reference
[ACVP modification](patches/README.md), inserting `test_patch` first for reviewed
splits that require it. Never use this mode to grade model submissions.

[issues/](issues/) contains the conformance descriptions and a task-field-only
`tasks.jsonl` overlay. The harness uses the manifest's embedded `acvp_issue`.
Reference modifications exist for nine tasks; six have an empty `acvp_patch`.

## Historical evidence

Without `--candidate-full-scope`, the runner uses historical registered filters.
Its scores are not the paper's full-scope scores.
[coverage.json](findings/coverage.json) records the pre-TR1 scope: 9,591 assigned
cases, of which 7,980 were registered. [evidence/](findings/evidence/) retains the
original diagnostic reports, TR1 calibration, and harness checks. TR1 negative
controls intentionally fail 360 changed-seed cases and pass 360 expanded-key cases.

```bash
PYTHONPATH=pqc-bench python3 -m pqc_bench findings --check
```

This checks records and pinned evidence. Omit `--check` to print an optional
overview. Historical source filenames/hashes remain provenance, not dependencies
on the removed Markdown reports. [Experiment scripts](experiments/README.md) and
recorded driver hashes must remain consistent with their evidence.
