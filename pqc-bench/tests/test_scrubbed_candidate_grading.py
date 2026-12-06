"""Scrubbed-image candidate grading, exercised against a fake Docker daemon.

No test here starts a container: `docker` subprocess calls and `docker exec`
commands are answered by `FakeDocker`, while `git apply` path parsing runs for real.
"""
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

import pqc_bench.individual_adapters.run as runner
from pqc_bench.individual_adapters.common import EVENT_FILE
from pqc_bench.individual_adapters.grading import load_reference, score
from pqc_bench.individual_cases import EVENT_PREFIX, text_hash
from pqc_bench.paths import BENCH

ROOT = Path(__file__).resolve().parents[1]
IID = "vlang__v-26711"
DERIVED = "sha256:" + "d" * 64


@pytest.fixture(scope="module")
def rows():
    with (ROOT / "instances.jsonl").open() as stream:
        return {r["instance_id"]: r for r in map(json.loads, stream)}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeDocker:
    """Answer docker CLI calls for one container; record every exec in order."""

    def __init__(self, row, catalog, *, image_id, label="", scrubbed=True,
                 failing_checks=(), failing_applies=(), source_hashes=None):
        self.row, self.catalog = row, catalog
        self.image_id, self.label = image_id, label
        self.failing_checks, self.failing_applies = set(failing_checks), set(failing_applies)
        self.source_hashes = {**catalog["source_files"], **(source_hashes or {})}
        self.files = {"/tmp/test.patch": row["test_patch"].encode()}
        if not scrubbed:
            self.files["/tmp/fix.patch"] = row["patch"].encode()
        self.execs, self.events, self.created = [], [], None
        self.real_run = subprocess.run

    def install(self, monkeypatch):
        monkeypatch.setattr(runner.subprocess, "run", self.run)
        monkeypatch.setattr(runner.subprocess, "check_output", self.check_output)
        monkeypatch.setattr(runner, "command", self.command)
        return self

    def check_output(self, argv, **_):
        assert argv[:3] == ["docker", "image", "inspect"]
        self.events.append(("inspect", argv[4]))
        return (self.image_id if argv[4] == "{{.Id}}" else self.label) + "\n"

    def run(self, argv, *args, **kwargs):
        if argv[0] != "docker":
            return self.real_run(argv, *args, **kwargs)
        self.events.append(tuple(argv[:2]))
        if argv[1] == "create":
            self.created = argv
        if argv[1] == "cp":
            source, target = argv[2], argv[3]
            if ":" in target and not target.startswith("/"):
                path = target.split(":", 1)[1]
                self.events.append(("cp-in", path))
                if Path(source).is_file():
                    self.files[path] = Path(source).read_bytes()
            else:
                path = source.split(":", 1)[1]
                if path not in self.files:
                    return subprocess.CompletedProcess(argv, 1, b"", b"missing")
                Path(target).write_bytes(self.files[path])
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    def command(self, argv, timeout):
        assert argv[:2] == ["docker", "exec"]
        argv = argv[3:]
        self.execs.append(tuple(argv))
        self.events.append(("exec", argv[0], argv[-1]))
        for label, check in runner.SCRUBBED_CHECKS:
            if argv == check:
                if label == "gold patch absent":
                    return int("/tmp/fix.patch" in self.files or label in self.failing_checks), "", False
                return int(label in self.failing_checks), "", False
        if argv == ["git", "rev-parse", "HEAD"]:
            return 0, self.row["base_commit"] + "\n", False
        if argv[0] == "sha256sum":
            lines, code = [], 0
            for path in argv[1:]:
                if path in self.files:
                    lines.append(f"{sha(self.files[path])}  {path}")
                elif path in self.source_hashes:
                    lines.append(f"{self.source_hashes[path]}  {path}")
                else:
                    code = 1
            return code, "\n".join(lines) + "\n", False
        if argv[:2] == ["git", "apply"]:
            return int(argv[-1] in self.failing_applies and "--check" not in argv), "", False
        if argv == ["sh", "-c", ": > " + EVENT_FILE]:
            self.files[EVENT_FILE] = b""
            return 0, "", False
        if argv[:2] == ["bash", "-c"]:
            build, test = runner.commands(self.row)
            if argv[2] == build:
                return 0, "BUILD OUTPUT\n", False
            assert argv[2] == test
            self.files[EVENT_FILE] = "".join(
                EVENT_PREFIX + json.dumps(dict(event=kind, id=case["id"], **extra)) + "\n"
                for case in self.catalog["cases"]
                for kind, extra in (("case_start", {}), ("case_result", {"status": "PASSED"}))
            ).encode()
            return 0, "TEST OUTPUT\n", False
        raise AssertionError(f"unexpected exec {argv}")

    def applied(self):
        return [argv[-1] for argv in self.execs if argv[:2] == ("git", "apply") and "--check" not in argv]


def bundle(row):
    return BENCH / row["pqc_bench"]["grading"]["adapter"]


def setup(rows, tmp_path, monkeypatch, **kwargs):
    row = rows[IID]
    reference, catalog = load_reference(row)
    kwargs.setdefault("image_id", DERIVED)
    kwargs.setdefault("label", reference["image_id"])
    fake = FakeDocker(row, catalog, **kwargs).install(monkeypatch)
    candidate = tmp_path / "candidate.patch"
    candidate.write_text(row["patch"])
    return row, reference, fake, candidate


def scrubbed_run(row, reference, candidate, output, **kwargs):
    return runner.run(row, bundle(row), output, DERIVED, phases=("R3",), candidate=candidate,
                      base_image_id=reference["image_id"], inject_test_patch=True, **kwargs)


# 1-3. Scrubbed image, injected test patch, candidate-first order.

def test_scrubbed_candidate_run_injects_tests_after_candidate(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch)
    output = tmp_path / "out"
    [result] = scrubbed_run(row, reference, candidate, output)
    assert result["state"] == "COMPLETE"
    assert result["counts"]["PASSED"] == len(fake.catalog["cases"])
    assert "--network" in fake.created and fake.created[fake.created.index("--network") + 1] == "none"
    # The hidden test patch arrives by docker cp, before its hash is checked.
    assert fake.events.index(("cp-in", "/tmp/test.patch")) < fake.events.index(("exec", "sha256sum", "/tmp/test.patch"))
    assert ("sha256sum", "/tmp/test.patch") in fake.execs
    assert all("/tmp/fix.patch" not in argv for argv in fake.execs if argv[0] == "sha256sum")
    for _, check in runner.SCRUBBED_CHECKS:
        assert tuple(check) in fake.execs
    assert fake.applied() == ["/tmp/pqc-candidate.patch", "/tmp/test.patch", "/tmp/pqc-reporting.patch"]
    provenance = result["provenance"]
    assert provenance["image_id"] == DERIVED
    assert provenance["base_image_id"] == reference["image_id"]
    assert provenance["test_patch_source"] == "injected"
    assert provenance["implementation"] == "candidate"
    report = json.loads((output / "evaluation.json").read_text())
    assert report["status"] == "VALID" and report["resolved"]


def test_unlabelled_or_mislabelled_derived_image_is_rejected(rows, tmp_path, monkeypatch):
    for label in ("", "sha256:" + "e" * 64):
        row, reference, _, candidate = setup(rows, tmp_path, monkeypatch, label=label)
        with pytest.raises(ValueError, match="base image differs"):
            scrubbed_run(row, reference, candidate, tmp_path / ("out" + label[-3:]))


def test_base_image_id_must_be_the_frozen_reference(rows, tmp_path, monkeypatch):
    row, reference, _, candidate = setup(rows, tmp_path, monkeypatch, label="sha256:" + "e" * 64)
    with pytest.raises(ValueError, match="base image differs"):
        runner.run(row, bundle(row), tmp_path / "out", DERIVED, phases=("R3",), candidate=candidate,
                   base_image_id="sha256:" + "e" * 64, inject_test_patch=True)


@pytest.mark.parametrize("label", [label for label, _ in runner.SCRUBBED_CHECKS])
def test_each_scrubbed_image_check_fails_closed(rows, tmp_path, monkeypatch, label):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch, failing_checks=[label])
    with pytest.raises(ValueError, match="scrubbed image check failed: " + label):
        scrubbed_run(row, reference, candidate, tmp_path / "out")
    assert not fake.applied()
    assert ("docker", "rm") in fake.events


def test_leftover_gold_patch_fails_closed(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch, scrubbed=False)
    with pytest.raises(ValueError, match="gold patch absent"):
        scrubbed_run(row, reference, candidate, tmp_path / "out")


def test_tampered_injected_test_patch_fails_closed(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch)
    real_run = fake.run

    def corrupting_run(argv, *args, **kwargs):
        result = real_run(argv, *args, **kwargs)
        if argv[:2] == ["docker", "cp"] and argv[3].endswith(":/tmp/test.patch"):
            fake.files["/tmp/test.patch"] += b"tampered"
        return result
    monkeypatch.setattr(runner.subprocess, "run", corrupting_run)
    with pytest.raises(ValueError, match="embedded patch mismatch"):
        scrubbed_run(row, reference, candidate, tmp_path / "out")


def test_failed_test_patch_after_candidate_is_setup_error(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch, failing_applies=["/tmp/test.patch"])
    output = tmp_path / "out"
    [result] = scrubbed_run(row, reference, candidate, output)
    assert result["state"] == "SETUP_ERROR"
    assert result["provenance"]["apply_failure"] == "test_patch"
    assert fake.applied() == ["/tmp/pqc-candidate.patch", "/tmp/test.patch"]
    assert not json.loads((output / "evaluation.json").read_text())["resolved"]


def test_empty_candidate_applies_only_hidden_tests(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch)
    candidate.write_text("")
    scrubbed_run(row, reference, candidate, tmp_path / "out")
    assert fake.applied() == ["/tmp/test.patch", "/tmp/pqc-reporting.patch"]


def test_gold_order_uses_manifest_patches_with_existing_base_image(rows, tmp_path, monkeypatch):
    row = rows[IID]
    reference, catalog = load_reference(row)
    fake = FakeDocker(row, catalog, image_id=reference["image_id"], scrubbed=False).install(monkeypatch)
    fake.files["/tmp/test.patch"] = b"old split"
    fake.files["/tmp/fix.patch"] = b"old split"
    [result] = runner.run(row, bundle(row), tmp_path / "out", reference["image_id"], phases=("R3",))
    assert fake.files["/tmp/test.patch"] == row["test_patch"].encode()
    assert fake.files["/tmp/fix.patch"] == row["patch"].encode()
    assert result["provenance"]["patch_source"] == "manifest"
    assert ("sha256sum", "/tmp/test.patch", "/tmp/fix.patch") in fake.execs
    assert fake.applied() == ["/tmp/test.patch", "/tmp/fix.patch", "/tmp/pqc-reporting.patch"]
    assert not any(tuple(check) in fake.execs for _, check in runner.SCRUBBED_CHECKS)
    assert "base_image_id" not in result["provenance"]
    assert result["provenance"]["implementation"] == "gold"


# 4. Protected files.

@pytest.mark.parametrize("iid", sorted(p.name for p in (BENCH / "experiments/individual_cases/adapters").iterdir()
                                       if (p / "catalog.json").exists() and not json.loads((p / "catalog.json").read_text()).get("validation_control")))
def test_every_gold_patch_is_an_acceptable_candidate(iid, rows, tmp_path):
    if iid not in rows:
        pytest.skip("adapter without a manifest row")
    row = rows[iid]
    _, catalog = load_reference(row)
    candidate = tmp_path / "gold.patch"
    candidate.write_text(row["patch"])
    runner.validate_candidate(row, catalog, candidate)


def test_mixed_test_files_stay_editable_but_created_tests_do_not(rows, tmp_path):
    row = rows["RustCrypto__signatures-877"]
    _, catalog = load_reference(row)
    assert "ml-dsa/src/lib.rs" in runner.patch_paths(row["test_patch"])
    assert "ml-dsa/src/lib.rs" not in runner.protected_paths(row, catalog)
    created = sorted(runner.created_paths(row["test_patch"]))
    assert created and set(created) <= runner.protected_paths(row, catalog)
    assert set(catalog["source_files"]) <= runner.protected_paths(row, catalog)
    candidate = tmp_path / "c.patch"
    candidate.write_text(diff(created[0]))
    with pytest.raises(ValueError, match="frozen PR tests"):
        runner.validate_candidate(row, catalog, candidate)


def diff(path, *, new=False):
    if new:
        return f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+x\n"
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-a\n+b\n"


def test_protection_rule_on_synthetic_patches(tmp_path):
    row = {"test_patch": diff("t/new_test.c", new=True) + diff("src/shared.rs") + diff("t/vectors.json"),
           "patch": diff("src/shared.rs") + diff("t/mixed.c")}
    catalog = {"source_files": {"t/vectors.json": "0" * 64, "t/mixed.c": "0" * 64}}
    assert runner.created_paths(row["test_patch"]) == {"t/new_test.c"}
    assert runner.mixed_source_files(row, catalog) == {"t/mixed.c"}
    assert runner.protected_paths(row, catalog) == {"t/new_test.c", "t/vectors.json"}
    candidate = tmp_path / "c.patch"
    for path, allowed in [("src/shared.rs", True), ("t/mixed.c", True), ("t/other.c", True),
                          ("t/new_test.c", False), ("t/vectors.json", False)]:
        candidate.write_text(diff(path))
        if allowed:
            runner.validate_candidate(row, catalog, candidate)
        else:
            with pytest.raises(ValueError, match="frozen PR tests"):
                runner.validate_candidate(row, catalog, candidate)


def test_patch_path_parsing_does_not_depend_on_cwd(rows, monkeypatch):
    row = rows[IID]
    monkeypatch.chdir("/")
    expected = runner.patch_paths(row["test_patch"]), runner.created_paths(row["test_patch"])
    monkeypatch.chdir(ROOT / "tests")  # a subdirectory of the git checkout
    assert (runner.patch_paths(row["test_patch"]), runner.created_paths(row["test_patch"])) == expected
    assert expected[0] and expected[1]


def test_created_paths_unquotes_unusual_names():
    patch = diff("dir/spaced name.c", new=True) + 'diff --git "a/t/\\303\\251.c" "b/t/\\303\\251.c"\nnew file mode 100644\n--- /dev/null\n+++ "b/t/\\303\\251.c"\n@@ -0,0 +1 @@\n+x\n'
    assert runner.created_paths(patch) == {"dir/spaced name.c", "t/é.c"}


def test_mixed_source_files_skip_only_their_hash_check(rows, tmp_path, monkeypatch):
    row = copy.deepcopy(rows[IID])
    row["pqc_bench"].pop("grading")  # an unofficial run lets the gold patch differ from the frozen one
    _, catalog = load_reference(rows[IID])
    mixed, pure = list(catalog["source_files"])[1], list(catalog["source_files"])[0]
    row["patch"] += diff(mixed)
    fake = FakeDocker(row, catalog, image_id=DERIVED, label=load_reference(rows[IID])[0]["image_id"],
                      source_hashes={mixed: "f" * 64}).install(monkeypatch)
    candidate = tmp_path / "candidate.patch"
    candidate.write_text(rows[IID]["patch"])
    [result] = runner.run(row, bundle(rows[IID]), tmp_path / "ok", DERIVED, phases=("R3",), candidate=candidate,
                          base_image_id=load_reference(rows[IID])[0]["image_id"], inject_test_patch=True)
    assert result["provenance"]["unpinned_source_files"] == [mixed]
    assert result["counts"]["PASSED"] == len(catalog["cases"])
    fake.source_hashes[pure] = "f" * 64
    with pytest.raises(ValueError, match="frozen PR test/fixture changed: " + pure):
        runner.run(row, bundle(rows[IID]), tmp_path / "bad", DERIVED, phases=("R3",), candidate=candidate,
                   base_image_id=load_reference(rows[IID])[0]["image_id"], inject_test_patch=True)


# 5. No network for candidates.

def test_candidate_never_fetches_dependencies(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="never enables networking"):
        runner.run(row, bundle(row), tmp_path / "out", DERIVED, phases=("R3",), candidate=candidate,
                   fetch_dependencies=True)
    assert fake.created is None and not (tmp_path / "out").exists()


def test_injection_requires_a_candidate(rows, tmp_path, monkeypatch):
    row, reference, fake, _ = setup(rows, tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="only for candidate"):
        runner.run(row, bundle(row), tmp_path / "out", DERIVED, phases=("R3",),
                   base_image_id=reference["image_id"], inject_test_patch=True)


# 6-7. Stage timings and split logs.

def test_stage_timings_and_split_logs(rows, tmp_path, monkeypatch):
    row, reference, _, candidate = setup(rows, tmp_path, monkeypatch)
    output = tmp_path / "out"
    scrubbed_run(row, reference, candidate, output)
    provenance = json.loads((output / "R3.json").read_text())["provenance"]
    timings = provenance["stage_timings"]
    assert list(timings) == ["setup", "apply", "build", "test", "collect"]
    previous = None
    for stage in timings.values():
        start, end = datetime.fromisoformat(stage["start"]), datetime.fromisoformat(stage["end"])
        assert start.utcoffset().total_seconds() == 0 and start <= end
        assert stage["duration_seconds"] >= 0
        assert previous is None or previous <= start
        previous = end
    assert (output / "R3.build.log").read_text() == "BUILD OUTPUT\n"
    assert (output / "R3.test.log").read_text() == "TEST OUTPUT\n"
    combined = (output / "R3.log").read_text()
    assert "BUILD OUTPUT" in combined and "TEST OUTPUT" in combined


def test_setup_failure_records_partial_timings_and_empty_logs(rows, tmp_path, monkeypatch):
    row, reference, _, candidate = setup(rows, tmp_path, monkeypatch, failing_applies=["/tmp/pqc-candidate.patch"])
    output = tmp_path / "out"
    [result] = scrubbed_run(row, reference, candidate, output)
    assert result["provenance"]["apply_failure"] == "candidate"
    assert list(result["provenance"]["stage_timings"]) == ["setup", "apply", "collect"]
    assert (output / "R3.build.log").read_text() == "" == (output / "R3.test.log").read_text()


# score() compares the frozen base image ID.

def test_score_compares_base_image_id(rows, tmp_path, monkeypatch):
    row, reference, _, candidate = setup(rows, tmp_path, monkeypatch)
    output = tmp_path / "out"
    scrubbed_run(row, reference, candidate, output)
    result = json.loads((output / "R3.json").read_text())
    assert score(row, output)["resolved"]
    result["provenance"]["base_image_id"] = "sha256:" + "e" * 64
    (output / "R3.json").write_text(json.dumps(result))
    with pytest.raises(ValueError, match="execution differs from frozen reference: image_id"):
        score(row, output)
    del result["provenance"]["base_image_id"]  # a derived image without its base is not the reference
    (output / "R3.json").write_text(json.dumps(result))
    with pytest.raises(ValueError, match="image_id"):
        score(row, output)


# evaluate CLI.

def evaluate_main(monkeypatch, tmp_path, *extra):
    from pqc_bench import evaluate
    calls = []

    def fake_run(row, bundle, output, image, **kwargs):
        calls.append((image, kwargs))
        output.mkdir(parents=True)
        (output / "evaluation.json").write_text(json.dumps({"status": "VALID", "resolved": True}))
    monkeypatch.setattr(evaluate, "run", fake_run)
    patch = tmp_path / "model.patch"
    patch.write_text("")
    monkeypatch.setattr(sys, "argv", ["evaluate", "--instance-id", IID, "--candidate-patch", str(patch),
                                     "--output", str(tmp_path / "scores"), *extra])
    return evaluate.main(), calls


def test_evaluate_scrubbed_image_flag(rows, tmp_path, monkeypatch):
    code, calls = evaluate_main(monkeypatch, tmp_path, "--scrubbed-image", "pqcbench/scrubbed:vlang")
    reference, _ = load_reference(rows[IID])
    assert code == 0
    [(image, kwargs)] = calls
    assert image == "pqcbench/scrubbed:vlang"
    assert kwargs["base_image_id"] == reference["image_id"] and kwargs["inject_test_patch"] is True
    assert kwargs["fetch_dependencies"] is False and kwargs["phases"] == ("R3",)


def test_evaluate_default_image_is_not_scrubbed(rows, tmp_path, monkeypatch):
    code, calls = evaluate_main(monkeypatch, tmp_path)
    assert code == 0
    [(image, kwargs)] = calls
    assert image == load_reference(rows[IID])[0]["image_id"]
    assert "inject_test_patch" not in kwargs and "base_image_id" not in kwargs


@pytest.mark.parametrize("extra", [["--fetch-dependencies"],
                                   ["--image", "x", "--scrubbed-image", "y"]])
def test_evaluate_rejects_network_or_ambiguous_images(tmp_path, monkeypatch, extra):
    with pytest.raises(SystemExit):
        evaluate_main(monkeypatch, tmp_path, *extra)


def test_injected_test_patch_is_written_as_exact_bytes(rows, tmp_path, monkeypatch):
    row, reference, fake, candidate = setup(rows, tmp_path, monkeypatch)
    scrubbed_run(row, reference, candidate, tmp_path / "out")
    assert sha(fake.files["/tmp/test.patch"]) == text_hash(row["test_patch"])
