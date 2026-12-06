# Bundled FIPS specifications

| Document | Source |
| --- | --- |
| FIPS 203 (ML-KEM) | https://nvlpubs.nist.gov/nistpubs/fips/nist.fips.203.pdf |
| FIPS 204 (ML-DSA) | https://nvlpubs.nist.gov/nistpubs/fips/nist.fips.204.pdf |
| FIPS 205 (SLH-DSA) | https://nvlpubs.nist.gov/nistpubs/fips/nist.fips.205.pdf |

The PDFs were originally cached on 2026-07-30. `markdown/` preserves the existing
conversions, assets, and conversion metadata. PDF and Markdown bytes match
`harness/specs/specs.lock.json`; its historical `source` paths are provenance.
Run `python3 replication/prepare_specs.py` from the root to copy the locked inputs
into `harness/specs/`. Per-task document assignments are maintained in
`harness/instances/spec_documents.toml`.
