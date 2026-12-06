"""Reviewed patch splits that must not be replaced by heuristic classification."""
from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

from pqc_bench.diffs import file_path, split_file_diffs
from pqc_bench.paths import BENCH


def reviewed_split(row: dict) -> dict | None:
    iid = row.get("instance_id", "")
    if not iid or Path(iid).name != iid:
        return None
    path = BENCH / "patch_splits" / (iid + ".json")
    if not path.exists():
        return None
    spec = json.loads(path.read_text())
    expected = {
        "instance_id": iid,
        "base_commit": row["base_commit"],
        "gold_patch_sha256": hashlib.sha256(row["patch"].encode()).hexdigest(),
        "test_patch_sha256": hashlib.sha256(row["test_patch"].encode()).hexdigest(),
    }
    if spec.get("schema_version") != 1 or any(spec.get(k) != v for k, v in expected.items()):
        raise ValueError(f"stored patches differ from reviewed manual split: {iid}")
    shared = {file_path(d) for d in split_file_diffs(row["patch"])} & {
        file_path(d) for d in split_file_diffs(row["test_patch"])
    }
    if shared != set(spec["shared_paths"]):
        raise ValueError(f"shared paths differ from reviewed manual split: {iid}")
    diffs = {file_path(d): d for d in split_file_diffs(row["test_patch"])}
    for path, metadata in spec.get("cargo_test_metadata", {}).items():
        if path not in shared or Path(path).is_absolute() or ".." in Path(path).parts:
            raise ValueError("test metadata must be a reviewed shared manifest")
        lines = diffs[path].splitlines(True)
        if any(line.startswith("-") and not line.startswith("---") for line in lines):
            raise ValueError("Cargo test metadata split must only add declarations")
        additions = "".join(line[1:] for line in lines if line.startswith("+") and not line.startswith("+++"))
        if tomllib.loads(additions) != metadata or set(metadata) - {"dev-dependencies", "bench"}:
            raise ValueError("Cargo test metadata differs from test patch")
    return spec


def candidate_test_patch(row: dict, catalog: dict, candidate: str) -> tuple[str, set[str]]:
    """Keep selected tests fixed without colliding with base-relative source files.

    Shared paths in these overrides contain unselected embedded unit tests.
    Gold reconstruction includes them. Base-relative model patches supply their
    own implementation files, so those unselected test fragments are omitted.
    Shared Cargo manifests are merged separately using reviewed test metadata;
    they are not omitted tests. The returned paths are only unselected sources.
    An exact gold patch is accepted as a test-first positive control as well.
    """
    spec = reviewed_split(row)
    if spec is None:
        return row["test_patch"], set()
    shared = set(spec["shared_paths"])
    metadata = set(spec.get("cargo_test_metadata", {}))
    if not metadata <= shared:
        raise ValueError("test metadata must be a reviewed shared manifest")
    if shared & set(catalog["source_files"]):
        raise ValueError("a selected test/fixture cannot be an omitted shared source")
    if candidate == row["patch"]:
        return row["test_patch"], shared
    patch = "\n".join(
        d.rstrip("\n") for d in split_file_diffs(row["test_patch"])
        if file_path(d) not in shared
    ) + "\n"
    return patch, shared - metadata


def merge_cargo_test_metadata(content: str, metadata: dict) -> str:
    """Overlay only reviewed test dependencies/bench registration on a candidate.

    This runs on the host. TOML parsing handles quoted keys, dotted tables and
    multiline values; no candidate-supplied text is executed. Re-serialization
    is confined to the disposable grading checkout, preserving all other values.
    """
    if set(metadata) - {"dev-dependencies", "bench"}:
        raise ValueError("only Cargo test metadata may be overlaid")
    document = tomllib.loads(content)
    if "dev-dependencies" in metadata:
        document.setdefault("dev-dependencies", {}).update(metadata["dev-dependencies"])
    if "bench" in metadata:
        names = {entry["name"] for entry in metadata["bench"]}
        document["bench"] = [entry for entry in document.get("bench", [])
                             if entry.get("name") not in names] + metadata["bench"]

    def value(item):
        if isinstance(item, dict):
            return "{ " + ", ".join(json.dumps(k) + " = " + value(v) for k, v in item.items()) + " }"
        if isinstance(item, list):
            return "[" + ", ".join(map(value, item)) + "]"
        if isinstance(item, (str, bool, int, float)):
            return json.dumps(item, ensure_ascii=False)
        raise ValueError("unsupported Cargo manifest value")

    merged = "\n".join(json.dumps(k) + " = " + value(v) for k, v in document.items()) + "\n"
    if tomllib.loads(merged) != document:
        raise ValueError("Cargo test metadata merge changed manifest values")
    return merged


def rebuild(row: dict, repository: Path, output: Path) -> dict:
    """Replay explicit reviewed ranges against the historical, unsplit input row.

    Work in a disposable clone; verify both the input hashes and upstream tree
    before generating a test-first split. No test-detection heuristics are used.
    """
    import subprocess
    import tempfile

    spec = json.loads((BENCH / "patch_splits" / (row["instance_id"] + ".json")).read_text())
    digest = lambda value: hashlib.sha256(value.encode()).hexdigest()
    if (row["base_commit"] != spec["base_commit"]
            or digest(row["patch"]) != spec["input_patch_sha256"]
            or digest(row["test_patch"]) != spec["input_test_patch_sha256"]):
        raise ValueError("replay requires the exact historical input patches")
    with tempfile.TemporaryDirectory(prefix="pqc-manual-split-") as tmp:
        root = Path(tmp) / "repo"
        subprocess.run(["git", "clone", "--quiet", "--shared", str(repository.resolve()), str(root)], check=True)

        def git(*args):
            return subprocess.check_output(["git", "-C", str(root), *args], text=True, stderr=subprocess.PIPE)

        def reset():
            git("reset", "--hard", row["base_commit"])
            git("clean", "-fd")

        def apply(value):
            patch = Path(tmp) / "apply.patch"
            patch.write_text(value)
            git("apply", "--whitespace=nowarn", str(patch))

        reset()
        apply(row["test_patch"])
        apply(row["patch"])
        git("add", "--all")
        tree = git("write-tree").strip()
        if tree != spec["reconstructed_tree"] or git("rev-parse", spec["upstream_commit"] + "^{tree}").strip() != tree:
            raise ValueError("original patches do not reconstruct the reviewed upstream tree")
        sources = {path: git("show", tree + ":" + path)
                   for path in [*spec["files"], *spec["whole_test_files"]]}
        reset()
        apply(row["test_patch"])
        for path, item in spec["files"].items():
            source = sources[path]
            if digest(source) != item["sha256"]:
                raise ValueError(f"reviewed source changed: {path}")
            lines = source.splitlines(True)
            chunks = ["".join(lines[start - 1:end]) for start, end in item["test_ranges"]]
            if list(map(digest, chunks)) != item["test_chunks_sha256"]:
                raise ValueError(f"reviewed test ranges changed: {path}")
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(item["base_content"] + "".join(chunks))
        for path in spec["whole_test_files"]:
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(sources[path])
        git("add", "--all")
        test_tree = git("write-tree").strip()
        updated = dict(row, test_patch=git("diff", "--binary", row["base_commit"], test_tree),
                       patch=git("diff", "--binary", test_tree, tree))
        reviewed_split(updated)
        reset()
        apply(updated["test_patch"])
        apply(updated["patch"])
        git("add", "--all")
        if git("write-tree").strip() != tree:
            raise ValueError("manual split failed reconstruction")
    output.mkdir(parents=True, exist_ok=False)
    (output / "test.patch").write_text(updated["test_patch"])
    (output / "fix.patch").write_text(updated["patch"])
    return updated


if __name__ == "__main__":
    import argparse
    from pqc_bench.loader import load_pr_row

    parser = argparse.ArgumentParser(description="Replay a reviewed manual split from historical inputs")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rebuild(load_pr_row(args.manifest, args.instance_id), args.repository, args.output)
