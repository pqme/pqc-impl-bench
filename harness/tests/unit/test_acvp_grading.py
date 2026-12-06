"""Harness side of full-scope ACVP grading, against a stand-in run_acvp.py (no Docker)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pqcbench.grading.acvp import AcvpGradeError, AcvpGrader

STAND_IN = """
import json, sys
from pathlib import Path
args = sys.argv[1:]
assert args[0] == "--candidate-full-scope"
out = Path(args[args.index("--output") + 1]); out.mkdir(parents=True)
mode = "gold-plus-acvp" if "--gold-plus-acvp" in args else "candidate"
if "{fail}" == "harness":
    sys.exit(3)
report = {{"status": "FAILED", "mode": mode, "passed_total": 900, "published_total": 1248,
          "not_run_total": 48, "argv": args}}
(out / "report.json").write_text(json.dumps(report))
sys.exit(1)
"""


def _grader(tmp_path: Path, fail: str = "") -> AcvpGrader:
    (tmp_path / "run_acvp.py").write_text(STAND_IN.format(fail=fail))
    return AcvpGrader(root=tmp_path, manifest=tmp_path / "m.jsonl", timeout_s=60)


def test_grade_reads_the_report(tmp_path: Path) -> None:
    patch = tmp_path / "c.patch"
    patch.write_text("diff\n")
    score = _grader(tmp_path).grade(
        "cloudflare__circl-512", "sha256:abc", tmp_path / "out", log=tmp_path / "acvp.log",
        patch=patch,
    )  # fmt: skip
    assert (score.status, score.passed, score.total, score.not_run) == ("FAILED", 900, 1248, 48)
    argv = score.report["argv"]
    assert argv[argv.index("--image") + 1] == "sha256:abc" and "--patch" in argv
    gold = _grader(tmp_path).grade("x", "img", tmp_path / "gold", log=tmp_path / "g.log",
                                   gold_plus_acvp=True)  # fmt: skip
    assert gold.report["mode"] == "gold-plus-acvp"


def test_a_grader_fault_is_an_infrastructure_error(tmp_path: Path) -> None:
    with pytest.raises(AcvpGradeError, match="exited 3"):
        _grader(tmp_path, fail="harness").grade(
            "x", "img", tmp_path / "out", log=tmp_path / "acvp.log", patch=tmp_path / "p"
        )
