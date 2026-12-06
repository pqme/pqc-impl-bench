"""Textual diff sizes and separately sourced original GitHub change sizes."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import re
import statistics
import subprocess
import time
import tempfile

METRICS = ("changed_files", "additions", "deletions")
SCOPES = ("whole_pr", "gold_patch", "test_patch")


def patch_statistics(patch: str | None) -> tuple[dict, set[str]]:
    """Count files (including binary files), and textual lines using Git.

    Missing payloads remain unknown; an explicitly empty patch has zero counts.
    NUL-separated output handles quoted filenames, tabs, and rename records.
    """
    if patch is None:
        return {k: None for k in (*METRICS, "binary_files", "sha256")}, set()
    if not isinstance(patch, str):
        raise ValueError("Patch payload must be a string")
    raw = patch.encode("utf-8")
    result = dict.fromkeys((*METRICS, "binary_files"), 0)
    result["sha256"] = hashlib.sha256(raw).hexdigest()
    paths = set()
    if not patch.strip():
        return result, paths
    # Git silently filters paths when invoked from a repository subdirectory.
    # A neutral directory makes counts independent of the caller's cwd.
    with tempfile.TemporaryDirectory(prefix="pqc-patch-stats-") as directory:
        proc = subprocess.run(
            ["git", "apply", "--numstat", "-z", "-"], input=raw,
            capture_output=True, check=True, cwd=directory,
        )
    fields = iter(proc.stdout.split(b"\0"))
    for record in fields:
        if not record:
            continue
        added, deleted, path = record.split(b"\t", 2)
        if not path:
            next(fields)  # old path of a rename/copy
            path = next(fields)
        paths.add(path.decode("utf-8", errors="surrogateescape"))
        if added == b"-" and deleted == b"-":
            result["binary_files"] += 1
        else:
            result["additions"] += int(added)
            result["deletions"] += int(deleted)
    result["changed_files"] = len(paths)
    return result, paths


def github_statistics(row: dict) -> dict:
    """Fetch PR totals or all commit-file pages using authenticated gh."""
    url = row.get("prUrl") or ""
    match = re.fullmatch(
        r"https://github\.com/([\w.-]+/[\w.-]+)/(pull|commit)/([\w.-]+)/?", url
    )
    if not match:
        raise ValueError(f"Unsupported GitHub PR/commit URL: {url!r}")
    repo, kind, identifier = match.groups()
    resource = "pulls" if kind == "pull" else "commits"
    command = ["gh", "api"]
    if kind == "commit":
        command.extend(["--paginate", "--jq", "{files: .files, stats: .stats} | @json"])
    command.append(f"repos/{repo}/{resource}/{identifier}")
    for attempt in range(3):
        try:
            proc = subprocess.run(command, capture_output=True, text=True, check=True, timeout=45)
            break
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            if attempt == 2 or "HTTP 403" in str(getattr(exc, "stderr", "")) or "HTTP 401" in str(getattr(exc, "stderr", "")):
                detail = getattr(exc, "stderr", None) or str(exc)
                raise RuntimeError(f"GitHub statistics unavailable for {url}: {detail}") from exc
            time.sleep(attempt + 1)
    if kind == "commit":
        payload = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        values = {
            "changed_files": len({f["filename"] for page in payload for f in page["files"]}),
            "additions": payload[0]["stats"]["additions"],
            "deletions": payload[0]["stats"]["deletions"],
        }
    else:
        payload = json.loads(proc.stdout)
        values = {k: payload[k] for k in METRICS}
    if any(type(v) is not int or v < 0 for v in values.values()):
        raise ValueError(f"Invalid GitHub statistics for {url}")
    return {
        **values, "source": f"GitHub {kind} API", "url": url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    }


def patch_rows(instances: list[dict], exported: list[dict], *, github: bool = False, github_cache: dict | None = None) -> list[dict]:
    """Join curated labels to patch counts without modifying the manifest."""
    by_id = {row["instance_id"]: row for row in instances}
    originals = [by_id[row["instance_id"]] for row in exported]
    if github and github_cache is not None:
        raise ValueError("Choose live GitHub statistics or a saved snapshot")
    if github_cache is not None:
        whole_stats = []
        for r in originals:
            cached = github_cache[r["instance_id"]]
            if (cached.get("url") != r.get("prUrl")
                    or not cached.get("retrieved_at")
                    or not str(cached.get("source", "")).startswith("GitHub")
                    or any(type(cached.get(k)) is not int or cached[k] < 0 for k in METRICS)):
                raise ValueError(f"Invalid GitHub snapshot for {r['instance_id']}")
            whole_stats.append({**cached, "source": cached["source"].removesuffix(" (saved snapshot)") + " (saved snapshot)"})
    elif github:
        with ThreadPoolExecutor(max_workers=2) as pool:
            whole_stats = list(pool.map(github_statistics, originals))
    else:
        whole_stats = []
        for r in originals:
            values = {"changed_files": r.get("changedFiles"),
                      "additions": r.get("additions"), "deletions": r.get("deletions")}
            available = all(type(v) is int and v >= 0 for v in values.values())
            whole_stats.append({
                **(values if available else dict.fromkeys(METRICS)),
                "source": "manifest metadata" if available else "unavailable (use --github-stats)",
                "url": r.get("prUrl"), "retrieved_at": None,
            })
    rows = []
    for original, labels, whole in zip(originals, exported, whole_stats):
        gold, gold_paths = patch_statistics(original.get("patch"))
        test, test_paths = patch_statistics(original.get("test_patch"))
        row = {k: labels.get(k) for k in ("instance_id", "repo", "language", "pqc_family")}
        row["change_kind"] = "commit" if "/commit/" in (original.get("prUrl") or "") else "PR"
        row["pr_link"] = original.get("prUrl")
        for scope, values in zip(SCOPES, (whole, gold, test)):
            row.update({f"{scope}_{k}": values[k] for k in METRICS})
        row.update({
            "gold_patch_binary_files": gold["binary_files"],
            "test_patch_binary_files": test["binary_files"],
            "shared_gold_test_files": len(gold_paths & test_paths)
                if gold["changed_files"] is not None and test["changed_files"] is not None else None,
            "whole_pr_source": whole["source"],
            "whole_pr_retrieved_at_utc": whole["retrieved_at"],
            "gold_patch_sha256": gold["sha256"],
            "test_patch_sha256": test["sha256"],
        })
        rows.append(row)
    return rows


def patch_summary(rows: list[dict]) -> list[tuple[str, list[tuple]]]:
    blocks = []
    for scope, title in zip(SCOPES, ("Whole PR / commit", "Gold patch", "Test patch")):
        pairs = [("Instances with statistics", sum(r[f"{scope}_changed_files"] is not None for r in rows))]
        for metric in METRICS:
            values = [r[f"{scope}_{metric}"] for r in rows if r[f"{scope}_{metric}"] is not None]
            pairs.extend([
                (f"Total {metric}", sum(values) if values else None),
                (f"Median {metric}", statistics.median(values) if values else None),
            ])
        blocks.append((title, pairs))
    return blocks


def methodology_rows() -> list[dict]:
    return [{"topic": topic, "description": description} for topic, description in (
        ("Whole PR / commit", "Original GitHub API totals with --github-stats, or a saved API snapshot with --github-stats-file; otherwise manifest metadata or blank. Commit-based instances use the commit API."),
        ("Gold patch", "git apply --numstat on the exact manifest patch field. Includes all content retained there, including documentation/configuration."),
        ("Test patch", "git apply --numstat on the exact manifest test_patch field, including fixtures and test support."),
        ("Binary files", "Included in changed_files; no textual additions/deletions assigned locally. GitHub may classify a file differently."),
        ("Shared files", "A file modified in both gold and test patches counts in both columns, but only once in the original whole change."),
        ("Comparability", "Whole-change totals are sourced independently; curated patches need not sum to GitHub totals. No missing data is replaced with zero."),
        ("Scope", "Separate ACVP, diagnostic, and individual-case reporting patches are excluded. Algorithms describe implementation scope, not necessarily selected test coverage."),
        ("Provenance", "Patch SHA-256 values hash the exact UTF-8 manifest strings. API retrieval timestamps are UTC. The manifest is not modified."),
    )]
