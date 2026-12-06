"""Exercise moved command entry points against small, independent fixtures."""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("location", ["root", "bench", "unrelated"])
@pytest.mark.parametrize("explicit_root", [False, True])
def test_export_keeps_annotations_and_curated_language(tmp_path, location, explicit_root):
    root = tmp_path / "checkout"
    bench = root / "pqc-bench"
    bench.mkdir(parents=True)
    # A checkout now supplies curated labels as data rather than Python maps.
    bench.joinpath("instances.catalog.json").write_text(json.dumps({
        "schema_version": 1,
        "instances": {"cloudflare__circl-480": {
            "repo": "cloudflare/circl", "pqc_relation": "implements",
            "family_override": "ML-DSA", "nist_revision": "final-fips",
        }},
    }))
    other = tmp_path / "unrelated"
    other.mkdir()
    annotation_root = tmp_path / "alternate" if explicit_root else root
    annotations = annotation_root / "annotation/v8/rust_single_language"
    annotations.mkdir(parents=True)
    annotations.joinpath("fixture.annotation.pretty.json").write_text(json.dumps([
        {"repo": "cloudflare/circl", "number": 480,
         "annotation": {"task_difficulty": 7, "confidence_1_to_5": 4,
                        "problem_statement_sufficient_label_0_to_3": 3}}
    ]))
    filters = annotation_root / "filters/v8"
    filters.mkdir(parents=True)
    filters.joinpath("rust_single_language.kept_prs.jsonl").write_text(
        '{"instance_id":"cloudflare__circl-480"}\n'
    )
    bench.joinpath("instances.direct_pqc.implementations.nist_standard.jsonl").write_text(
        json.dumps({"instance_id": "cloudflare__circl-480", "repo": "cloudflare/circl",
                    "number": 480, "prPrimaryLanguage": "Markdown"}) + "\n"
    )
    # Bind checkout paths before importing the actual command. Everything after
    # that (argument parsing, input selection, annotation lookup and CSV writing)
    # runs in a fresh process, as it does for `python -m pqc_bench.export`.
    script = '''
import runpy
import sys
from pathlib import Path
import pqc_bench.paths as paths
paths.BENCH = Path(sys.argv.pop(1))
paths.ROOT = paths.BENCH.parent
runpy.run_module("pqc_bench.export", run_name="__main__")
'''
    args = [sys.executable, "-c", script, str(bench), "--out", "overview.xlsx"]
    if explicit_root:
        args += ["--repo-root", str(annotation_root)]
    env = dict(os.environ, PYTHONPATH=str(BENCH))
    cwd = {"root": root, "bench": bench, "unrelated": other}[location]
    result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    with (annotation_root / "overview_csv/Implementations.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1
    # Difficulty is intentionally hidden; exported annotation fields must still
    # be loaded from the selected checkout root.
    assert "task_difficulty" not in rows[0]
    assert rows[0]["confidence"] == "4"
    assert rows[0]["problem_statement_sufficient"] == "3"
    assert rows[0]["language"] == "Rust"
