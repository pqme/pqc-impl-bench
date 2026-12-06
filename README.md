# PQCImplement-Bench

Replication package for **PQCImplement-Bench: Evaluating LLMs on Implementing
NIST Post-Quantum Standards in Production Cryptographic Libraries**, accepted
at **Agentic SE at AAAI**.

Souhardya Saha Dip, Moshood A. Fakorede, A. B. Siddique, and Umar Farooq.

[Paper](https://arxiv.org/abs/2612.03088v1) ·
[Repository](https://github.com/pqme/pqc-impl-bench) · [Citation](CITATION.cff)

Source branch: `ase_aaai`. Download the dataset, retrieval snapshot, and historical
runs from [release `ase-aaai-v1.0.0`](https://github.com/pqme/pqc-impl-bench/releases/tag/ase-aaai-v1.0.0).

The benchmark evaluates ML-KEM, ML-DSA, and SLH-DSA implementation
in existing libraries: **15 tasks from 14 PRs across nine repositories**.

| Setting | Targets |
| --- | --- |
| Correctness | 10,991 individual PR cases |
| Conformance | 15,351 assigned ACVP case evaluations |

Each setting generates a separate patch. PR scores for conformance patches are
diagnostic. Counts include repeated inputs across tasks.

Reproduce the six paper tables offline with Python 3.11+:

```bash
python3 replication/reproduce.py
```

Start with the [replication guide](replication/README.md) for setup, experiments,
and [large-file downloads](replication/README.md#download-the-large-files)
from GitHub Releases. Execution uses locally built task images; no benchmark
registry account is required. Component guides:

- [Dataset and grading](pqc-bench/README.md)
- [Agent harness](harness/README.md)
- [Specification search](vector-rag/README.md)
- [Candidate scraper](scraper/README.md)
