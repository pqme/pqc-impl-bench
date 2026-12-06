from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from pqcbench.paths import default_layout

FIXTURES = Path(__file__).parent / "fixtures"
DIGEST = "sha256:" + "ab" * 32


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip ``data``-marked tests when the imported benchmark data is absent."""
    if default_layout().instances_dir.is_dir():
        return
    skip = pytest.mark.skip(reason="benchmark data not imported under ../data/instances")
    for item in items:
        if "data" in item.keywords:
            item.add_marker(skip)


def task(extra_requirement: str | None = None) -> dict[str, Any]:
    requirements = ["Sizes match FIPS 203.", "Existing Kyber schemes keep working."]
    if extra_requirement:
        requirements.append(extra_requirement)
    return {
        "problem_statement": (
            "# Add ML-KEM to Demo\n\n## Problem Statement\n\nImplement ML-KEM.\n\n"
            "```text\n## Not a heading inside a fence\n```"
        ),
        "requirements": requirements,
        "interface": [
            {
                "name": "kem.Scheme",
                "kind": "interface",
                "location": "kem/mlkem/",
                "description": "Registry names `ML-KEM-768`.",
            }
        ],
    }


def make_row(**overrides: Any) -> dict[str, Any]:
    f2p = ["demo__repo-1::keyGen/TgID_1/TcID_1", "demo__repo-1::keyGen/TgID_1/TcID_2"]
    row: dict[str, Any] = {
        "instance_id": "demo__repo-1",
        "repo": "demo/repo",
        "number": 1,
        "prUrl": "https://github.com/demo/repo/pull/1",
        "title": "Add ML-KEM",
        "base_commit": "a" * 40,
        "primaryLanguage": "Go",
        "pr_body": "body",
        "issue": task(),
        "acvp_issue": task("Decapsulation-key check per FIPS 203 section 7.3."),
        "patch": "diff --git a/x.go b/x.go\n",
        "test_patch": "diff --git a/x_test.go b/x_test.go\n",
        "acvp_patch": "",
        "FAIL_TO_PASS": f2p,
        "PASS_TO_PASS": [],
        "pqc_bench": {
            "counts": {"R2_NOT_RUN_TO_R3_PASS": 2},
            "categories": {"R2_NOT_RUN_TO_R3_PASS": f2p, "R2_PASS_TO_R3_PASS": []},
            "parser": "go",
            "language": "generic",
            "validated_at": "2026-07-21T17:45:44Z",
            "execution": {
                "test_command": "go test -json ./...",
                "recipe_digest": "sha256:8263a62561322afb",
                "base_image": f"ghcr.io/demo/pqc-bench:demo__repo-1-aaaaaaaaaaaa-8263a62561322afb@{DIGEST}",
            },
            "grading": {
                "mode": "pr_individual_cases",
                "reference": "grading/individual/demo__repo-1.json",
                "reference_sha256": "0" * 64,
                "adapter": "experiments/individual_cases/adapters/demo__repo-1",
            },
        },
    }
    row.update(overrides)
    return row


@pytest.fixture
def source_jsonl(tmp_path: Path) -> Path:
    path = tmp_path / "instances.jsonl"
    path.write_text(json.dumps(make_row()) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def instance_dir(tmp_path: Path, source_jsonl: Path) -> Path:
    from pqcbench.dataset.importer import import_dataset

    dest = tmp_path / "instances"
    import_dataset(source_jsonl, dest)
    return dest / "demo__repo-1"
