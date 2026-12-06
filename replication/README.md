# Replication guide

The package supports offline table replay, grading saved patches, and new model
runs. Aggregate results are tracked in Git; full run archives are distributed as
release assets. Task images are built locally. Source is on branch `ase_aaai` in
[pqme/pqc-impl-bench](https://github.com/pqme/pqc-impl-bench); large files are in
[release `ase-aaai-v1.0.0`](https://github.com/pqme/pqc-impl-bench/releases/tag/ase-aaai-v1.0.0).

## Replay tables

From the repository root, with Python 3.11+:

```bash
python3 replication/reproduce.py
python3 -m unittest discover -s replication/tests -v
```

No downloads, Docker, API key, or third-party Python packages are needed.
Expected: 15 tasks, 105 recorded attempts, and six exact table matches.
`results/` contains frozen evidence; `expected_tables/` contains reference tables.
Use `--output-dir PATH` to retain generated tables.

The paper reports task-level means. Correctness uses PR scores; conformance uses
ACVP scores, with PR results diagnostic. Missing/build-blocked cases remain in the
denominator. Manual adjudications and source hashes are retained in the evidence.
Regrading uses the separate `runs.tar.gz` archive. Extract it at the package root
to restore `harness/out/`; all 105 model patches retain their original hashes.

## Download the large files

The download script restores the dataset (both aliases and the historical OpenSSL split manifest),
retrieval snapshot, and optional historical evidence without Git LFS. It checks
SHA-256 and byte counts against the tracked `downloads.json`, including every
part of a split archive. Existing matching files are reused; local edits are
preserved unless `--force` is explicitly supplied.

Restore the release assets with:

```bash
python3 replication/download_artifacts.py --repo pqme/pqc-impl-bench --tag ase-aaai-v1.0.0
# Optional: also download the 105 historical attempts and search evidence.
python3 replication/download_artifacts.py --repo pqme/pqc-impl-bench --tag ase-aaai-v1.0.0 --all
python3 replication/verify_run_archive.py replication/release/runs.tar.gz
```

The default downloads only the dataset and snapshot. Use `--groups runs search`
for historical evidence alone. Verified parts are cached in `replication/.downloads/`;
they can be deleted after restoration. Allow roughly 6 GB for all restored
payloads and cached parts, plus space to extract the run archive. A hydrated source
archive already contains the dataset and snapshot. The Git repository omits these
payloads; the script restores them. It also supports older checkouts containing
LFS pointers.

For local verification before publication, use `--base-url file:///ABSOLUTE/ASSET_DIR`.
Maintainers can prepare that directory with:

```bash
python3 replication/package_artifacts.py --output replication/release/github-v1
```

This requires the hydrated dataset, snapshot, and previously prepared sanitized
run/search archives listed in `replication/release/review-manifest.json`. Review the
generated `downloads.json`, copy it to `replication/downloads.json`, then refresh
the input lock. The packager splits the run archive into 1 GiB parts. Publish only
the generated assets, `downloads.json`, and `SHA256SUMS`; never upload the whole
`replication/release/` directory or its private preparation files. These commands
do not upload anything or change repository history.

## Prepare execution

Prebuilt base images for all 15 tasks are available in the public
[GHCR package](https://github.com/orgs/pqme/packages/container/package/pqc-impl-bench)
under `ghcr.io/pqme/pqc-impl-bench`, with tags `<lowercase-instance-id>-base-v1`.
The manifests and setup commands below still use the local-build workflow;
integration of these published images is pending.

Use Linux x86-64, Docker, Python 3.12 and `uv`. Build the task images locally;
no benchmark registry account or image archive is needed. Setup downloads public
OS/toolchain images, pinned upstream sources and dependencies. Agent execution and
grading retain their network restrictions.

From the repository root:

```bash
# Restore the dataset and snapshot using the download instructions above.
# Skip restoration when using a hydrated source archive.
python3 replication/reproduce.py --dataset
python3 replication/prepare_specs.py
uv sync --locked --project harness
python3 replication/build_images.py --jobs 4
source pqc-bench/.local-images/env.sh
(cd harness && uv run --locked pqcbench data import && uv run --locked pqcbench data validate && uv run --locked pqcbench specs verify)
```

The builder covers all 15 tasks. Use `--instance ID` to build a subset, or
`--prepare-only` to inspect the Dockerfiles first. Full experiment configuration
validation requires all 15 builds. Build logs, Dockerfiles and the
local execution manifest are under `pqc-bench/.local-images/`. Source `env.sh` in
each shell used for experiments. Local base images survive experiment cleanup.

Rebuilds have new image IDs. Their separate references preserve all 10,991 PR
targets and patch hashes, and record the original reference hash. The tracked
JSONLs identify the historical images by local Docker ID, without registry URLs.
These IDs preserve the link to the original grading references; fresh rebuilds
use the generated local manifest instead. The builder does not rewrite the
tracked JSONLs or paper evidence. Public base images are pinned by
digest; package repositories can change, so these are source rebuilds, not
byte-identical reconstructions of the historical images.

Fetch ACVP vectors and dependencies before offline grading:

```bash
python3 - <<'PYV'
import json, subprocess, sys
from pathlib import Path
sets = json.loads(Path('pqc-bench/acvp/vectors/manifest.json').read_text())['vector_sets']
subprocess.run([sys.executable, 'pqc-bench/fetch_acvp_vectors.py',
    '--commit', '975de31eb83d87039ec88934fdc47d8c312b892d', *sets], check=True)
PYV
python3 pqc-bench/fetch_acvp_deps.py
```

Before model experiments, validate the rebuilt images against gold PR patches,
empty-patch controls, leak probes and every enabled ACVP case:

```bash
harness/.venv/bin/python replication/calibrate.py --output pqc-bench/.local-images/calibration
```

Every task must report `passed`. Inspect its logs if a build or check fails; do not
report setup failures as model failures. Choose a new output directory for a
repeat calibration. Building and calibration make no model API calls. The first
build and OpenJDK calibration can take substantial time and disk space.

See the [harness guide](../harness/README.md) and [ACVP guide](../pqc-bench/acvp/README.md).

## Experiments

The paper reports 105 attempts. Specification search is retained in both reported
experiments; the historical no-specification ablation is not reported.

| Configuration | Models | Settings | Attempts |
| --- | --- | --- | ---: |
| `paper-main` | GPT-6.1-Sol, Kimi K3.1 Pro, GLM-5.3-FlashX | Correctness and conformance | 90 |
| `paper-statement` | GPT-6.1-Sol | Conformance, statement only; search retained | 15 |

Use [vector-rag](../vector-rag/README.md) for specification search. `/info` must
report 182 pages and hashes matching the locked PDFs. Put `OPENROUTER_API_KEY`
in a local root `.env`; keep it out of archives. Plan without running:

```bash
cd harness
uv run --locked pqcbench run --experiment paper-main --dry-run
uv run --locked pqcbench run --experiment paper-statement --dry-run
cd ..
```

Removing `--dry-run` starts paid attempts. Configured limits are $4 and 150 steps
per attempt; provider and infrastructure charges can differ. Model IDs, routes,
and reasoning settings are in `harness/configs/models/`. Hosted model changes may
prevent exact reproduction. The default experiment is `paper-main`.

Saved-patch regrading uses `harness/scripts/regrade.py`. After extracting the run
archive, copy `harness/out/inference/` into `pqc-bench/.local-images/out/inference/`
and regrade there with the local environment active. Keep the archive intact:
regrading writes new evaluations, while the original grades remain in the archive.
Aggregate evidence cannot replace the saved patches.

## Evidence and maintenance

Historical ACVP coverage predates ML-DSA TR1. Its `finding` filenames/hashes and
pinned driver comments are provenance for removed Markdown, not file dependencies.
Retained JSON evidence and diagnostic source hashes remain validated. The historical
R1/R2/R3 README labels retired upload instructions; its README checksum was
refreshed for that documentation correction. Recorded phase results are unchanged.

Generators are in `scripts/`; default output `generated/` is ignored by Git.
`generate_stats_tables.py --from-source` requires raw scraper exports and vectors.
`export_results.py --output PATH` requires the original selected runs and `openpyxl`.
After an intentional evidence change, review it before refreshing the lock with
`python3 replication/lock_inputs.py --write`. Neither operation is needed for replay.

## Source export and publication

Publish only the prepared source files or source archive, without
Git history, local environments, build outputs, or private redaction rules.
The release download must restore actual JSONL and snapshot files, not Git LFS
pointers; `reproduce.py --dataset` checks the dataset payload.

To prepare and validate a source archive locally:

```bash
python3 replication/prepare_review.py --output /tmp/pqc-release-source
PYTHONDONTWRITEBYTECODE=1 python3 /tmp/pqc-release-source/replication/reproduce.py --dataset
python3 replication/prepare_review.py --output /tmp/pqc-release-source --seal --archive /tmp/pqc-release-source.tar.gz
```

The sealer includes only inventoried source files and clears archive ownership.
Caches created by validation are excluded. Sealing recursively checks nested archives
for credentials and generated/private files. Public paper authorship is retained;
private identity-redaction rules are only needed for a separate anonymous export.
The export inventory retains its historical filename, `ANONYMIZATION.json`.
Upstream licenses remain verbatim. Full run archives are separate release assets.
No upload is performed by these commands.

The release source uses branch `ase_aaai` and tag `ase-aaai-v1.0.0`.
Payload paths listed in `downloads.json` are excluded from Git, and no Git LFS
attributes are required. Keep private development in a separate repository.
