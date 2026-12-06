"""Per-instance PQC labels: family, relation, NIST revision and test scope.

The labels are hand-curated, one entry per instance, in `instances.catalog.json`.
On the workshop branch they cover only the 14 selected instances.

This is benchmark knowledge, not scraping knowledge, which is why it lives here
and not beside the collector: three different consumers need it, and all three
are on this side of the repository.

  pqc_bench.acvp.eligibility     refuses a driver/vector pairing whose family or
                                 specification revision does not match
  pqc_bench.export               the spreadsheet columns and their distributions
  pqc_bench.dataset              the two manifest splits
"""

from __future__ import annotations

from ._data import (
    _FAMILY_BY_INSTANCE,
    _NIST_REVISION_STATUS_BY_INSTANCE,
    _PQC_FAMILIES,
    _PQC_RELATION_BY_INSTANCE,
    _REPO_NAME_IGNORE,
    _TEST_SCOPE_BY_INSTANCE,
    TEMPORARILY_DISABLED_INSTANCE_IDS,
)


def pqc_family(row: dict) -> str:
    override = _FAMILY_BY_INSTANCE.get(row.get("instance_id"))
    if override:
        return override
    parts = [row.get("title") or ""]
    if (row.get("repo") or "") not in _REPO_NAME_IGNORE:
        parts.append(row.get("repo") or "")
    hay = " ".join(parts).lower()
    fams = [name for name, kws in _PQC_FAMILIES if any(k in hay for k in kws)]
    return "|".join(fams) if fams else "general/infra"


def nist_revision_status(row: dict) -> str:
    """Return the frozen patch's NIST specification-revision category."""
    return _NIST_REVISION_STATUS_BY_INSTANCE.get(
        row.get("instance_id"), "not-applicable"
    )


def test_scope(row: dict) -> str:
    return _TEST_SCOPE_BY_INSTANCE.get(row.get("instance_id"), "unknown")


def pqc_relation(row: dict) -> str:
    if row.get("instance_id") in TEMPORARILY_DISABLED_INSTANCE_IDS:
        return "disabled"
    return _PQC_RELATION_BY_INSTANCE.get(row.get("instance_id"), "unlabelled")


__all__ = [
    "TEMPORARILY_DISABLED_INSTANCE_IDS",
    "nist_revision_status",
    "pqc_family",
    "pqc_relation",
    "test_scope",
]
