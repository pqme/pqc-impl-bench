# Specification search

ColQwen2 embeds pages from the locked FIPS 203/204/205 PDFs; Qdrant stores them
for the harness's `spec_search` tool. Retrieval is unnecessary for table replay.

Run `python3 replication/prepare_specs.py` from the root, then:

```bash
cd vector-rag
cp .env.example .env
docker compose up -d
uv sync --locked
uv run --locked vector-rag ingest
uv run --locked vector-rag serve
```

`CORPUS_DIR` defaults to `../harness/specs`. Ingestion downloads model weights on
first use and recreates the collection. The embedder uses bfloat16. Before model
runs, `/info` on `127.0.0.1:8766` must report 182 pages and PDF hashes matching
`harness/specs/specs.lock.json`. Qdrant is bound to `127.0.0.1:6333`.

`POST /search` takes `query`, `k`, required `docs`, and optional `image`.
Results contain document, page, score, text, and optional PNG data. The gateway
restricts documents per task and limits results to three pages. `/health` checks
service availability; queries execute serially.

```bash
uv run --with pytest python -m pytest -q tests
```

The adapter and base-model revisions are pinned in `config.py` and reported by
`/info`. First use downloads both snapshots; cached snapshots work offline.

To validate restoration without changing an existing collection, run from the
repository root:

```bash
OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 vector-rag/.venv/bin/python replication/verify_retrieval.py
```

This restores `pqc_specs-bf16.snapshot` in a temporary Qdrant container, regenerates
page images from the locked PDFs, and tests `/info` and image-bearing search.
The restored index has 182 pages. Historical run metadata did not record weight
revisions; the pinned revisions come from the local model cache, so their exact
identity with the original indexing weights cannot be proved retrospectively.
