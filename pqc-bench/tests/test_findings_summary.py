"""Generated coverage must distinguish scores, diagnostics and controls."""

import copy
import json
import shutil

import pytest

from pqc_bench.acvp.findings import FINDINGS, load_coverage, render


def test_coverage_matches_evidence_and_independent_inventory():
    data = load_coverage()
    assert len(data["rows"]) == 15  # OpenSSL contributes two algorithm families.
    assert sum(r["published"] for r in data["rows"]) == 9591
    assert sum(r["graded"] for r in data["rows"]) == 7980
    assert sum(r["excluded"] for r in data["rows"]) == 1611
    orion = next(r for r in data["rows"] if r["instance_id"] == "orion-rs__orion-654")
    assert orion["diagnostic_counts"] == {
        "kind": "modified-build", "executed": 615, "passed": 615, "failed": 0,
    }
    overview = render(data)
    assert "Historical scope" in overview
    assert "DISCUSSION.md" not in overview
    for row in data["rows"]:
        assert f"`{row['instance_id']}`" in overview
        assert row['finding'] not in overview


@pytest.fixture
def records(tmp_path):
    root = tmp_path / "acvp/findings"
    shutil.copytree(FINDINGS, root)
    (root.parent / "vectors").mkdir()
    shutil.copyfile(
        FINDINGS.parent / "vectors/manifest.json", root.parent / "vectors/manifest.json"
    )
    return root / "coverage.json"


@pytest.mark.parametrize(
    "mutation",
    ["count", "passed", "duplicate", "controls", "inventory", "source", "revision"],
)
def test_bad_coverage_cannot_regenerate_summary(records, mutation):
    data = json.loads(records.read_text())
    if mutation == "count":
        data["rows"][0]["graded"] += 1
    elif mutation == "passed":
        data["rows"][0]["graded_passed"] += 1
    elif mutation == "revision":
        data["vectors_commit"] = "not-the-pinned-revision"
    elif mutation == "duplicate":
        data["rows"].append(copy.deepcopy(data["rows"][0]))
    elif mutation == "controls":
        data["rows"][0]["diagnostic"]["case_count_keys"].append(
            "damaged_hash_encapDecap"
        )
    elif mutation == "inventory":
        data["rows"].pop(0)
    else:
        source = records.parent / data["rows"][0]["diagnostic"]["evidence"]
        source.write_text(source.read_text() + "\nchanged\n")
    records.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load_coverage(records)


def test_check_validates_without_creating_markdown(monkeypatch, records, capsys):
    from pqc_bench.acvp.findings import main
    monkeypatch.setattr("sys.argv", ["findings", "--data", str(records), "--check"])
    assert main() == 0
    assert "pinned evidence are valid" in capsys.readouterr().out
    assert not list(records.parent.glob("*.md"))


def test_optional_output_can_be_generated_and_checked(monkeypatch, records, tmp_path):
    from pqc_bench.acvp.findings import main
    output = tmp_path / "overview.md"
    argv = ["findings", "--data", str(records), "--out", str(output)]
    monkeypatch.setattr("sys.argv", argv)
    assert main() == 0
    assert output.read_text() == render(load_coverage(records))
    monkeypatch.setattr("sys.argv", argv + ["--check"])
    assert main() == 0
    output.write_text("stale")
    assert main() == 1
