#!/usr/bin/env python3
"""Resume unfiltered keyword search, or enrich an explicitly selected corpus.

By default, stop after candidate collection to allow relevance screening.
With --enrich-input, skip search and collect patches and closing issues only
for the supplied JSONL. No linked-issue, star, language, or test requirements
are applied. Raw candidates remain authoritative and are never overwritten.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
STOP = False
CHILD: subprocess.Popen | None = None


def write_json(path: Path, value: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def stop(signum: int, _frame: object) -> None:
    global STOP
    STOP = True
    if CHILD is not None and CHILD.poll() is None:
        CHILD.send_signal(signum)


def main() -> int:
    global CHILD
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data/new_data/v1")
    parser.add_argument("--refresh-since")
    parser.add_argument("--enrich-input", type=Path,
                        help="Selected candidate JSONL to enrich; skips keyword search")
    parser.add_argument("--batch-size", type=int, default=250)
    args = parser.parse_args()
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive")
    if args.enrich_input is None and not args.refresh_since:
        parser.error("--refresh-since is required for candidate collection")
    if args.enrich_input is not None and not args.enrich_input.is_file():
        parser.error("--enrich-input must be an existing selected-candidate JSONL")
    data = args.data_dir.resolve()
    run = data / "unfiltered"
    run.mkdir(parents=True, exist_ok=True)
    lock = (run / "collector.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    (run / "collector.pid").write_text(str(os.getpid()) + "\n")
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    deno = shutil.which("deno")
    if not deno:
        raise RuntimeError("Deno is not installed")
    command = [deno, "run", "--config", str(ROOT / "scraper/deno.json"), "-A"]
    candidate = data / "pqc_candidates.jsonl"
    status = {"pid": os.getpid(), "updated_at": "", "stage": "starting", "status": "running"}

    def record(**values: object) -> None:
        status.update(values)
        status["updated_at"] = datetime.now(timezone.utc).isoformat()
        write_json(run / "status.json", status)

    def execute(stage: str, arguments: list[str]) -> int:
        global CHILD
        if STOP:
            return 130
        record(stage=stage, status="running")
        print(f"[collector] starting {stage}", flush=True)
        CHILD = subprocess.Popen(command + arguments, cwd=ROOT)
        disk_stopped = False
        while CHILD.poll() is None:
            if shutil.disk_usage(data).free < 15 * 1024**3 and not disk_stopped:
                disk_stopped = True
                print("[collector] stopping: fewer than 15 GiB free; progress will be retained", flush=True)
                CHILD.send_signal(signal.SIGTERM)
            time.sleep(5)
        code = CHILD.returncode
        CHILD = None
        if disk_stopped:
            record(status="paused_low_disk")
            raise RuntimeError("Free disk space before resuming collection")
        return code

    try:
        search_done = run / "search.done.json"
        if args.enrich_input is None and not search_done.exists():
            search = [
                "scraper/pipeline/search_prs.ts", "--limit=all", "--from-year=2010",
                f"--to-year={datetime.now(timezone.utc).year}",
                f"--out={candidate}", f"--sqlite={data / 'pqc_candidates.sqlite'}",
                f"--refresh-since={args.refresh_since}", "--searches-per-request=1",
                "--search-page-size=25", "--graphql-delay-ms=4000", "--checkpoint-every=1",
            ]
            for attempt in range(3):
                code = execute("search", search)
                if STOP:
                    record(status="paused")
                    return 130
                if code == 0:
                    break
                if attempt == 2:
                    raise RuntimeError(f"Search stopped with exit code {code}; rerun to resume")
                time.sleep(30)
            state = json.loads(Path(str(candidate) + ".state.json").read_text())
            if state.get("chunkProgress"):
                raise RuntimeError("Search still has unfinished queries; refusing to mark it complete")
            write_json(search_done, {"completed_at": datetime.now(timezone.utc).isoformat(),
                                     "refresh_since": args.refresh_since})

        if args.enrich_input is None:
            record(stage="selection", status="awaiting_selection", candidate_file=str(candidate))
            print("[collector] Candidate search complete. Raw candidates retained; "
                  "no enrichment started. Resume with --enrich-input pointing to a "
                  "relevance-screened candidate JSONL.", flush=True)
            return 0

        candidate = args.enrich_input.resolve()
        with candidate.open("rb") as source:
            fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
        # Separate outputs prevent other selections or old all-candidate batches
        # from silently determining which records this run enriches.
        work = data / "selected" / fingerprint
        work.mkdir(parents=True, exist_ok=True)
        record(selected_input=str(candidate), selection_sha256=fingerprint, output_dir=str(work))
        batch_manifest = work / "batches.json"
        if not batch_manifest.exists():
            record(stage="batching")
            inputs = work / "candidates"
            inputs.mkdir(exist_ok=True)
            batches = []
            handle = None
            try:
                with candidate.open() as source:
                    for index, line in enumerate(line for line in source if line.strip()):
                        row = json.loads(line)
                        if not isinstance(row, dict) or not row.get("repo") or not isinstance(row.get("number"), int):
                            raise ValueError(f"Invalid candidate at row {index + 1}: repo and number required")
                        if index % args.batch_size == 0:
                            if handle:
                                handle.close()
                            path = inputs / f"{len(batches):06d}.jsonl"
                            handle = path.open("w")
                            batches.append({"input": str(path), "rows": 0})
                        handle.write(line)
                        batches[-1]["rows"] += 1
            finally:
                if handle:
                    handle.close()
            with candidate.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != fingerprint:
                    raise RuntimeError("Selection changed during batching; rerun with a stable input")
            if not batches:
                raise ValueError("Selected candidate file is empty")
            write_json(work / "selection.json", {
                "source": str(candidate), "sha256": fingerprint,
                "rows": sum(b["rows"] for b in batches),
                "created_at": datetime.now(timezone.utc).isoformat(),
            })
            write_json(batch_manifest, batches)
        batches = json.loads(batch_manifest.read_text())
        for index, batch in enumerate(batches):
            source = Path(batch["input"])
            for kind in ("patches", "issues"):
                directory = work / kind
                directory.mkdir(exist_ok=True)
                output = directory / source.name
                marker = output.with_suffix(".done.json")
                if marker.exists():
                    continue
                record(batch=index + 1, batches=len(batches), candidate_rows=sum(b["rows"] for b in batches))
                script = "enrich_patches.ts" if kind == "patches" else "fetch_issues.ts"
                arguments = [f"scraper/pipeline/{script}", f"--in={source}", f"--out={output}"]
                if kind == "patches":
                    arguments += ["--keep-raw", "--rest-delay-ms=1000"]
                for attempt in range(3):
                    code = execute(f"{kind}:{index + 1}/{len(batches)}", arguments)
                    if STOP:
                        record(status="paused")
                        return 130
                    if code == 0 and not Path(str(output) + ".partial.jsonl").exists():
                        write_json(marker, {"completed_at": datetime.now(timezone.utc).isoformat(),
                                            "input_rows": batch["rows"]})
                        break
                    if code != 0 and attempt == 2:
                        raise RuntimeError(f"{kind} stopped with exit code {code}; rerun to resume")
                    if attempt < 2:
                        time.sleep(30)
                if not marker.exists():
                    print(f"[collector] {kind} batch {index + 1} has gaps; candidates and retry progress retained", flush=True)
        gaps = [f"{kind}/{Path(b['input']).stem}" for b in batches for kind in ("patches", "issues")
                if not (work / kind / Path(b["input"]).name).with_suffix(".done.json").exists()]
        record(stage="finished", status="completed_with_gaps" if gaps else "completed", incomplete_batches=gaps)
        print(f"[collector] {status['status']}", flush=True)
        return 2 if gaps else 0
    except Exception as exc:
        if status["status"] != "paused_low_disk":
            record(status="failed", error=str(exc))
        raise
    finally:
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
