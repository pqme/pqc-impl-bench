"""Run and archive empty-submission controls against the frozen split targets."""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from pqc_bench.individual_adapters.run import run
from pqc_bench.individual_adapters.grading import score


def record(directory):
    """Replay scoring from saved candidate executions; never infer targets here."""
    summaries = []
    for row in map(json.loads, (HERE / "instances.jsonl").read_text().splitlines()):
        result_dir = directory / row["instance_id"]
        phase = json.loads((result_dir / "R3.json").read_text())
        if (
            phase["provenance"]["implementation_patch_sha256"]
            != hashlib.sha256(b"").hexdigest()
        ):
            raise ValueError("control is not an empty submission")
        result = score(row, result_dir)
        if result["resolved"] or result["targets"]["FAIL_TO_PASS"]["PASSED"]:
            raise ValueError("empty candidate passed grading targets")
        (result_dir / "evaluation.json").write_text(json.dumps(result, indent=2) + "\n")
        summaries.append(
            {
                "instance_id": row["instance_id"],
                "resolved": result["resolved"],
                "targets": result["targets"],
            }
        )
    evidence = HERE / "evidence"
    archive = evidence / "empty-controls.tar.gz"
    with tarfile.open(archive, "w:gz") as out:
        out.add(directory, arcname="empty-controls")
    artifacts = json.loads((evidence / "artifacts.json").read_text())
    artifacts = [a for a in artifacts if a["path"] != archive.name]
    artifacts.append(
        {
            "path": archive.name,
            "bytes": archive.stat().st_size,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        }
    )
    (evidence / "artifacts.json").write_text(json.dumps(artifacts, indent=2) + "\n")
    (evidence / "empty-controls.json").write_text(
        json.dumps(summaries, indent=2) + "\n"
    )
    print(json.dumps(summaries, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    empty = args.output / "empty.patch"
    empty.write_text("")
    for row in map(json.loads, (HERE / "instances.jsonl").read_text().splitlines()):
        iid = row["instance_id"]
        run(
            row,
            HERE / "adapters" / iid,
            args.output / iid,
            row["pqc_bench"]["execution"]["base_image"],
            phases=("R3",),
            candidate=empty,
        )
    record(args.output)


if __name__ == "__main__":
    main()
