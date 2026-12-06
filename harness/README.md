# Agent harness

OpenHands generates patches for the 15 tasks through OpenRouter. Follow the
[replication guide](../replication/README.md) for dependency, image, and retrieval setup.

| Setting | Prompt | Score |
| --- | --- | --- |
| Correctness | `issue` | Frozen individual PR targets |
| Conformance | `acvp_issue` | Full-scope ACVP cases, including ML-DSA TR1 |

Each setting generates a separate patch. Conformance PR scores are diagnostic;
the harness's combined `resolved` flag is not the paper's ACVP-only metric.

## Run

From `harness/`, after setup:

```bash
uv run --locked pqcbench run --experiment paper-main --dry-run
```

`paper-main` is the default and selects 90 attempts. `paper-statement` adds 15, for 105 reported attempts. Both retain specification search. The historical `paper-nospec` configuration is not reported in the paper.
Remove `--dry-run` to start paid calls. `--models`, `--settings`, and `--instances`
select subsets; `--new-run` starts fresh attempts instead of resuming matching
configurations. `infer` generates patches only; `grade` grades saved predictions.

Tasks run sequentially, with their selected models/settings completed before
image cleanup. Locally built base images are retained; `--keep-images` also retains derived images. Agents receive a scrubbed repository
with fresh git history, no hidden tests/reference patches, and no general internet.
The gateway holds the API key and exposes document-scoped specification search.
Grading runs in fresh network-disabled containers with the candidate implementation.

## Outputs and checks

The local-build environment writes under `pqc-bench/.local-images/out/`; otherwise
the default is `harness/out/`. `inference/<setting>/<model>/<run-id>/` holds run metadata and
per-task `s0/prediction.json`, patches, trajectories, and logs. `evaluation/`
holds grades and per-case reports. Preserve both for regrading:

```bash
uv run --locked python scripts/regrade.py <setting> <model> <run-id>
uv run --locked pytest tests/unit -q
```

Docker checks without paid model calls:

```bash
uv run --locked python scripts/agent_check.py cloudflare__circl-470
uv run --locked python scripts/docker_check.py cloudflare__circl-470
```

The checks may pull/build images. `agent_check.py --real-spec` also needs the
retrieval service.
