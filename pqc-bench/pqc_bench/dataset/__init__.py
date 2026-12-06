"""Manifest splits, run as modules.

    python3 -m pqc_bench.dataset.split_by_pqc_relation --dry-run
    python3 -m pqc_bench.dataset.split_nist_implementations --dry-run

Both label rows through `pqc_bench.taxonomy`, so a split stays in lockstep with
the export. Relabel an instance in the taxonomy, never in a split.
"""
