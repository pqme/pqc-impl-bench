# OpenSSL PR 26715 split

The dataset separates one upstream PR into two tasks:

| Task | Algorithm | PR targets | Current ACVP cases |
| --- | --- | ---: | ---: |
| `openssl__openssl-26715-a` | ML-DSA | 47 | 1,335 |
| `openssl__openssl-26715-b` | ML-KEM | 7 | 435 |

ML-DSA is already present in the ML-KEM starting revision. Each task has its own
base commit, patches, image, description, and frozen grading reference. Together
the two commit ranges reconstruct the upstream change; they do not share a base.
All 54 original PR cases are retained.

Reference reconstruction applies `test_patch` before `patch`. OpenSSL builds run
`make errors` after Configure to generate error definitions from the evaluated
source. Both task images are pinned by digest in the manifests.

[evidence/](evidence/) retains split validation, phase reports, and checksums.
The original split calibration had 615 ML-DSA ACVP cases; [TR1](../../acvp/TR1.md)
expanded that to 1,335. R1/R2 targets were not run, gold R3 passed all targets,
and empty-submission PR controls passed none.

Use the normal [PR grader](../individual_cases/README.md) and
[full-scope ACVP grader](../../acvp/README.md) for replication. `prepare.py`,
`validate.py`, and `controls.py` are maintenance tools for rebuilding or checking
the split; consult their `--help` before use. Frozen references live in
`evidence/reference.tar.gz`.
