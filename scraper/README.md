# Candidate scraper

Deno tools collect GitHub PR candidates and their metadata. Scraping is separate
from benchmark execution and is not required to replay the paper's tables.
The final dataset has 15 tasks from 14 PRs; OpenSSL contributes two tasks.

## Final-standard search

Set a GitHub token using the repository's `.env.example`. Run from the root:

```bash
deno run --config scraper/deno.json -A scraper/pipeline/search_prs.ts \
  --keyword-profile=nist-standard --limit=all \
  --from-year=2008 --to-year=2026 --since=2008-01-01 --until=2026-11-12 \
  --out=data/nist-search/candidates.jsonl --sqlite=data/nist-search/candidates.sqlite \
  --searches-per-request=2 --search-page-size=25 \
  --graphql-delay-ms=4000 --checkpoint-every=1
```

This profile uses only `ML-KEM`, `MLKEM`, `ML-DSA`, `MLDSA`, `SLH-DSA`, `SLHDSA`,
`FIPS 203`, `FIPS 204`, and `FIPS 205`. The default `all` profile is broader.
Use separate output/state paths for each collection; repeat the command to resume.
A fresh search is a dated reconstruction, not a replay of the original GitHub state.

Count unique merged PRs by repository and PR number. The search covers titles,
bodies, and comments; keyword matches do not establish benchmark eligibility.
Check completion and search-cap warnings before reporting totals. The full
pipeline adds issue/test filters, so use search alone for the raw denominator.

The merged-PR search found 11 selected source PRs. OpenJDK #21364 and #21478 and
OpenSSL #26715 are supplementary additions: their changes were integrated, but
GitHub marks the PRs unmerged. Raw collection exports are not bundled; frozen
statistics and archive limitations are in the [replication guide](../replication/README.md).

## Other tools and tests

```bash
deno task --config scraper/deno.json pipeline -- --help
deno task --config scraper/deno.json check
deno task --config scraper/deno.json test
```

`pipeline/` contains search/filter/enrichment commands; `analysis/` reports on
exports; `patches/` reconstructs patches; `dataset/` maintains source metadata.
See `deno.json` and each command's `--help` for options. Tests use local fixtures;
Deno may download dependencies on first use. Do not include tokens or `.env` in
shared output.
