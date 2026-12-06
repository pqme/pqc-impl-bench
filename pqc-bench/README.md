# Dataset and grading

The dataset contains 15 tasks from 14 PRs. OpenSSL PR 26715 contributes separate
ML-DSA and ML-KEM tasks. For setup and paper reproduction, use the
[replication guide](../replication/README.md).

## Manifest

[instances.jsonl](instances.jsonl) and
[instances.direct_pqc.implementations.nist_standard.jsonl](instances.direct_pqc.implementations.nist_standard.jsonl)
contain identical records. The release download script restores both paths from
one compressed payload; the hydrated source archive includes both files. The
release Git repository omits these payloads and does not require Git LFS. See
[large-file downloads](../replication/README.md#download-the-large-files).
The main fields are:

| Field | Purpose |
| --- | --- |
| `instance_id`, `repo`, `prUrl`, `base_commit` | Task identity and starting revision |
| `issue` | Correctness task: `problem_statement`, `requirements`, `interface` |
| `acvp_issue` | Conformance task with the same structure |
| `patch`, `test_patch` | Gold implementation and hidden PR tests |
| `acvp_patch` | Incremental reference modification; never applied to a model candidate |
| `FAIL_TO_PASS`, `PASS_TO_PASS` | Frozen individual PR grading targets |
| `pqc_bench.execution` | Build/test commands and digest-pinned `base_image` |
| `pqc_bench.grading` | Reference path/hash and reporting adapter |

Interface objects contain `name`, `kind`, repository-relative `location`, and
`description`. Correctness Markdown in [issues/](issues/) retains only the three
task sections and loader metadata. Do not expose complete manifest records to
an agent: they include solutions and hidden tests.

## PR grading

[Recipes](recipes/) select PR tests; [individual-case adapters](experiments/individual_cases/README.md)
report the vectors and trials inside those tests. There are 10,991 frozen targets.
`FAIL_TO_PASS` includes both actual failure-to-pass and not-run-to-pass transitions.
Candidate failures, skips, and unexecuted targets remain in the denominator.

From the repository root, after preparing images and dependencies:

```bash
PYTHONPATH=pqc-bench python3 -m pqc_bench evaluate \
  --manifest pqc-bench/.local-images/instances.jsonl \
  --instance-id cloudflare__circl-470 \
  --candidate-patch /absolute/path/model.patch --output /tmp/pr-evaluation
```

Use `--predictions predictions.jsonl` instead of the two candidate arguments to
score a batch. Frozen references never change in response to candidate results.
See [manual Rust splits](patch_splits/README.md) and the
[OpenSSL split](experiments/openssl_split/README.md) for patch-order exceptions.

## ACVP conformance

The [full-scope runner](acvp/README.md) grades 15,351 assigned cases, including
ML-DSA TR1. It applies the candidate to the base without PR tests. Expected answers
stay on the host. Reference patches are used only for explicit calibration.
The [agent harness](../harness/README.md) selects the appropriate task and grader.

## Checks and maintenance

The core tools require Python 3.11+ and a source checkout. Run from the root:

```bash
PYTHONPATH=pqc-bench python3 -m pqc_bench catalog --check
PYTHONPATH=pqc-bench python3 -m pqc_bench findings --check
python3 -m pip install -r pqc-bench/requirements-dev.txt
PYTHONPATH=pqc-bench python3 -m pytest pqc-bench/tests -q
```

Editable installation (`pip install -e ./pqc-bench`) also provides `pqc-bench`.
An ordinary wheel lacks required checkout assets. Use `COMMAND --help` for options.
Model inference runs through the [OpenHands harness](../harness/README.md).

After an intentional task-text edit, maintainers can sync both manifests with
`PYTHONPATH=pqc-bench python3 -m pqc_bench.model_visible_issue MANIFEST...` for
correctness or `python3 -m pqc_bench.acvp.publication MANIFEST...` with the same
`PYTHONPATH` for conformance. Also refresh `acvp/issues/tasks.jsonl` from its
Markdown. These operations are not needed to reproduce the frozen dataset.
