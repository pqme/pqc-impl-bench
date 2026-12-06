"""Generate coverage tables from audited records and pinned diagnostic evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from pqc_bench.catalog import INSTANCES
from pqc_bench.paths import ACVP_DIR

FINDINGS = ACVP_DIR / "findings"


def _count(value: object) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid case count: {value!r}")
    return value


def _pinned(root: Path, name: str, digest: str) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Evidence outside findings directory: {name}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(
            f"{name}: source changed; review and update coverage.json before regeneration"
        )
    return path


def diagnostic_counts(row: dict, root: Path, vectors_commit: str) -> dict | None:
    diagnostic = row.get("diagnostic")
    if not diagnostic:
        return None
    if diagnostic["kind"] not in {"modified-build", "adapter-only"}:
        raise ValueError("Unknown diagnostic kind")
    path = _pinned(root, diagnostic["evidence"], diagnostic["sha256"])
    evidence = json.loads(path.read_text(encoding="utf-8"))
    if evidence["instance_id"] != row["instance_id"]:
        raise ValueError(f"{path}: evidence instance mismatch")
    if not evidence["vectors_commits"] or set(evidence["vectors_commits"].values()) != {
        vectors_commit
    }:
        raise ValueError(f"{path}: diagnostic vector revision mismatch")
    keys = diagnostic["case_count_keys"]
    if not keys or len(keys) != len(set(keys)):
        raise ValueError("Diagnostic case count keys must be nonempty and unique")
    total = passed = failed = registered = 0
    for key in keys:
        if not key.startswith(
            (
                "ML-",
                "SLH-",
                "registered_scope_",
                "unchanged_scope_",
                "enabled_",
                "external_mu_",
                "internal_interface_",
                "pre_hash_",
            )
        ):
            raise ValueError(
                f"Control or exclusion count cannot be graded as a published case: {key}"
            )
        counts = evidence["counts"][key]
        n = _count(counts.get("executed", counts.get("total")))
        p = _count(counts["passed"])
        f = _count(counts.get("failed", n - p))
        if p + f != n:
            raise ValueError(f"{path}/{key}: executed != passed + failed")
        if "registered_total" in counts:
            registered += _count(counts["registered_total"])
        elif key.startswith(("registered_scope_", "unchanged_scope_")):
            registered += n
        total += n
        passed += p
        failed += f
    if registered != row["graded"]:
        raise ValueError(
            f"{path}: diagnostic registered scope differs from coverage record"
        )
    return {
        "kind": diagnostic["kind"],
        "executed": total,
        "passed": passed,
        "failed": failed,
    }


def load_coverage(path: Path = FINDINGS / "coverage.json") -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["schema_version"] != 1:
        raise ValueError("Unsupported findings schema")
    root = path.parent
    pins = json.loads((root.parent / "vectors/manifest.json").read_text())[
        "vector_sets"
    ]
    for sets in data["algorithms"].values():
        for name, count in sets.items():
            _count(count)
            if pins[name]["commit"] != data["vectors_commit"]:
                raise ValueError(
                    f"{name}: vector revision differs from coverage record"
                )
    seen = set()
    for row in data["rows"]:
        key = row["instance_id"], row["algorithm"]
        if key in seen:
            raise ValueError(f"Duplicate findings row: {key}")
        seen.add(key)
        record = INSTANCES[row["instance_id"]]
        if not record.get("benchmark") or record.get("nist_revision") != "final-fips":
            raise ValueError(f"{key}: not an active final-FIPS instance")
        # finding/finding_sha256 describe archived editorial sources, not runtime inputs.
        row["published"] = sum(data["algorithms"][row["algorithm"]].values())
        row["excluded"] = sum(_count(g["cases"]) for g in row["excluded_groups"])
        if _count(row["graded"]) + row["excluded"] != row["published"]:
            raise ValueError(f"{key}: published != graded + excluded")
        if _count(row["graded_passed"]) > row["graded"]:
            raise ValueError(f"{key}: passed exceeds graded cases")
        for probe in row.get("gold_probes", []):
            if _count(probe["passed"]) + _count(probe["failed"]) != _count(
                probe["executed"]
            ):
                raise ValueError(f"{key}: invalid gold probe counts")
        if sum(p["executed"] for p in row.get("gold_probes", [])) > row["excluded"]:
            raise ValueError(f"{key}: gold probes exceed excluded cases")
        row["diagnostic_counts"] = diagnostic_counts(row, root, data["vectors_commit"])
        if (
            row["diagnostic_counts"]
            and row["diagnostic_counts"]["executed"] > row["published"]
        ):
            raise ValueError(f"{key}: diagnostic exceeds published cases")
    expected = {
        iid for iid, r in INSTANCES.items() if r.get("benchmark") and r.get("findings")
    }
    if {iid for iid, _ in seen} != expected:
        raise ValueError("Coverage inventory differs from the instance catalog")
    return data


def render(data: dict) -> str:
    rows = data["rows"]
    instances = {r["instance_id"] for r in rows}
    published = sum(r["published"] for r in rows)
    graded = sum(r["graded"] for r in rows)
    passed = sum(r["graded_passed"] for r in rows)
    probes = [p for r in rows for p in r.get("gold_probes", [])]

    def reachable(row: dict) -> int:
        diagnostic = row["diagnostic_counts"]
        if diagnostic:
            return diagnostic["executed"]
        # Gold probes are explicitly disjoint from the registered scope here.
        return row["graded"] + sum(p["executed"] for p in row.get("gold_probes", []))

    complete = {
        iid
        for iid in instances
        if all(reachable(r) == r["published"] for r in rows if r["instance_id"] == iid)
    }
    lines = [
        "# ACVP findings — generated overview",
        "",
        "<!-- Generated by pqc-bench findings. Edit coverage.json and review the pinned evidence, then regenerate. -->",
        "",
        "Counts come from audited [coverage records](coverage.json); diagnostic results are read from pinned evidence JSON. "
        "Descriptions are retained in the coverage records.",
        "",
        "**Historical scope:** the tables below cover the nine originally selected vector sets. "
        "They omit the 720 published `ML-DSA-sigGen-FIPS204-tr1` cases per ML-DSA instance. "
        "See [TR1 integration](../TR1.md) for the expanded scope and branch-specific calibration. "
        "Here, 'all published' refers only to the listed sets, not the entire public corpus.",
        "",
        "| Measure | Value |",
        "|---|---:|",
        f"| Instances / repositories | {len(instances)} / {len({INSTANCES[i]['repo'] for i in instances})} |",
        f"| Published case–instance evaluations | {published:,} |",
        f"| Graded in registered scope | {graded:,} ({graded / published:.1%}) |",
        f"| Registered gold results | {passed:,} passed / {graded - passed:,} failed |",
        f"| Excluded from registered scope | {published - graded:,} |",
        f"| Measured failures in separate frozen-gold probes | {sum(p['failed'] for p in probes)} |",
        f"| All published cases executable, including diagnostics | {len(complete)} / {len(instances)} |",
        f"| Still unable to execute every case | {len(instances - complete)} |",
        "",
        f"Vector revision: `{data['vectors_commit']}`. Counts are evaluations per instance, not distinct vectors.",
        "",
        "Excluded means outside the registered scope, even when diagnostics execute the case. "
        "Modified-build and adapter-only diagnostics do not change the official score. Control checks are never counted as published cases.",
        "",
        "| Algorithm | Published per instance | Vector-set breakdown |",
        "|---|---:|---|",
    ]
    for family, sets in data["algorithms"].items():
        lines.append(
            f"| {family} | {sum(sets.values()):,} | "
            + "; ".join(f"{name}: {n}" for name, n in sets.items())
            + " |"
        )
    for family in data["algorithms"]:
        selected = [r for r in rows if r["algorithm"] == family]
        lines += [
            "",
            f"## {family}",
            "",
            "| Instance | Published | Graded: passed / failed (coverage) | Excluded | Diagnostic (not scored) | Excluded groups (cases) | Why excluded or failed | Additional evidence |",
            "|---|---:|---:|---:|---|---|---|---|",
        ]
        for row in selected:
            diagnostic = row["diagnostic_counts"]
            label = (
                "—"
                if diagnostic is None
                else (
                    f"[{diagnostic['kind']}]({row['diagnostic']['evidence']}): **{diagnostic['executed']}/{row['published']} executed**, "
                    f"{diagnostic['passed']} passed, {diagnostic['failed']} failed"
                )
            )
            groups = (
                "<br>".join(
                    f"{g['label']}: **{g['cases']}**" for g in row["excluded_groups"]
                )
                or "None"
            )
            cells = [
                f"`{row['instance_id']}`",
                f"{row['published']:,}",
                f"**{row['graded_passed']:,} / {row['graded'] - row['graded_passed']:,}** ({row['graded'] / row['published']:.1%})",
                str(row["excluded"]),
                label,
                groups,
                row["reason"],
                row["additional_evidence"],
            ]
            lines.append(
                "| "
                + " | ".join(c.replace("|", "\\|").replace("\n", "<br>") for c in cells)
                + " |"
            )
        p = sum(r["published"] for r in selected)
        g = sum(r["graded"] for r in selected)
        passed = sum(r["graded_passed"] for r in selected)
        lines.append(
            f"| **{family} total** | **{p:,}** | **{passed:,} / {g - passed:,}** ({g / p:.1%}) | **{p - g:,}** | | | | |"
        )
    lines += [
        "",
        "## Separate frozen-gold probes",
        "",
        "These published cases were excluded from the registered score. They are not results from a repaired implementation.",
        "",
        "| Instance | Probe | Executed | Passed | Failed |",
        "|---|---|---:|---:|---:|",
    ]
    for row in rows:
        for probe in row.get("gold_probes", []):
            lines.append(
                f"| `{row['instance_id']}` | {probe['label']} | {probe['executed']} | {probe['passed']} | {probe['failed']} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Validate coverage and pinned evidence; with --out, also check that output"
    )
    parser.add_argument("--data", type=Path, default=FINDINGS / "coverage.json")
    parser.add_argument("--out", type=Path, help="Write an optional overview; otherwise print to stdout")
    args = parser.parse_args()
    try:
        text = render(load_coverage(args.data))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    if args.check:
        if args.out is not None and (not args.out.exists() or args.out.read_text(encoding="utf-8") != text):
            print(f"Stale findings summary: {args.out}; run pqc-bench findings")
            return 1
        print("Coverage records and pinned evidence are valid.")
    elif args.out is not None:
        args.out.write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text, end="")
    return 0
