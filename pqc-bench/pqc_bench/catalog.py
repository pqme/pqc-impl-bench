"""Authoritative curated instance labels and references, without patch payloads."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pqc_bench.paths import BENCH

CATALOG = BENCH / "instances.catalog.json"
_FIELDS = {
    "repo",
    "family_override",
    "nist_revision",
    "test_scope",
    "pqc_relation",
    "language_override",
    "broad_scope_note",
    "benchmark",
    "disabled",
    "notes",
    "recipe",
    "driver",
    "issue",
    "findings",
}
_ENUMS = {
    "nist_revision": {"final-fips", "initial-public-draft", "submission-predecessor"},
    "test_scope": {"focused", "component", "full suite"},
    "pqc_relation": {
        "implements",
        "fixes-algorithm",
        "migration",
        "integration",
        "non-pqc",
    },
}


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"Duplicate catalog key: {key}")
        out[key] = value
    return out


def load_catalog(path: Path = CATALOG) -> dict[str, dict]:
    data = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_unique_object
    )
    if set(data) != {"schema_version", "instances"} or data["schema_version"] != 1:
        raise ValueError("Unsupported instance catalog schema")
    records = data["instances"]
    if not isinstance(records, dict):
        raise ValueError("Catalog instances must be an object keyed by instance ID")
    for iid, record in records.items():
        if not isinstance(record, dict) or set(record) - _FIELDS:
            raise ValueError(f"{iid}: invalid catalog fields")
        if not isinstance(record.get("repo"), str) or "/" not in record["repo"]:
            raise ValueError(f"{iid}: missing repository")
        for field, value in record.items():
            if field in {"benchmark", "disabled"}:
                valid = isinstance(value, bool)
            elif field == "notes":
                valid = isinstance(value, dict) and all(
                    isinstance(v, str) for v in value.values()
                )
            else:
                valid = isinstance(value, str) and bool(value)
            if not valid or (field in _ENUMS and value not in _ENUMS[field]):
                raise ValueError(f"{iid}: invalid {field}")
        for field in ("recipe", "driver", "issue", "findings"):
            if field in record:
                target = Path(record[field])
                if target.is_absolute() or ".." in target.parts:
                    raise ValueError(f"{iid}: unsafe {field} reference")
    return records


INSTANCES = load_catalog()


def column(field: str) -> dict:
    """Compatibility views let existing APIs keep their established behavior."""
    return {iid: record[field] for iid, record in INSTANCES.items() if field in record}


def validate(
    manifest: Path, records: dict | None = None, root: Path = BENCH
) -> list[str]:
    from pqc_bench.jsonl import iter_jsonl
    from pqc_bench.recipes import get_recipe
    from pqc_bench.acvp.drivers import for_repo

    records = INSTANCES if records is None else records
    errors = []
    seen = set()
    for row in iter_jsonl(manifest, resolve_artifacts=False):
        iid = row.get("instance_id")
        if iid in seen:
            errors.append(f"Duplicate manifest instance: {iid}")
        seen.add(iid)
        record = records.get(iid, {})
        if not record.get("benchmark"):
            errors.append(f"{iid}: absent from benchmark catalog")
            continue
        if row.get("repo") != record["repo"]:
            errors.append(f"{iid}: repository differs from manifest")
        for field in ("nist_revision", "test_scope", "pqc_relation", "recipe"):
            if not record.get(field):
                errors.append(f"{iid}: missing {field}")
        for field in ("recipe", "driver", "issue", "findings"):
            if field in record and not (root / record[field]).is_file():
                errors.append(f"{iid}: missing {field} file {record[field]}")
        try:
            get_recipe(record["repo"], iid)
        except (KeyError, ValueError, SystemExit) as exc:
            errors.append(f"{iid}: recipe cannot resolve: {exc}")
        if record.get("driver") and not any(
            driver.interface_issue == iid for driver in for_repo(record["repo"])
        ):
            errors.append(f"{iid}: no driver bound to its interface issue")
    expected = {iid for iid, record in records.items() if record.get("benchmark")}
    errors.extend(
        f"{iid}: catalog benchmark instance missing from manifest"
        for iid in sorted(expected - seen)
    )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate manifest membership and referenced files",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=BENCH / "instances.direct_pqc.implementations.nist_standard.jsonl",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Include historical candidate classifications",
    )
    args = parser.parse_args()
    if args.check:
        errors = validate(args.manifest)
        for error in errors:
            print(error)
        if not errors:
            print("Instance catalog and manifest agree; references resolve.")
        return int(bool(errors))
    print(
        json.dumps(
            {
                iid: record
                for iid, record in INSTANCES.items()
                if args.all or record.get("benchmark")
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0
