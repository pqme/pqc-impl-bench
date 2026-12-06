"""Config/fingerprint, atomic IO, pass@k, resume, system prompt, models and experiments."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from pqcbench.config import Limits, ModelProfile, RunSpec, Setting, SpecAccess, load_run_spec
from pqcbench.io_atomic import append_jsonl, read_jsonl, sha256_file, write_json, write_text
from pqcbench.orchestrate.records import ExitStatus, Prediction
from pqcbench.orchestrate.resume import (
    FingerprintMismatch,
    assert_run_fingerprint,
    check_done,
    sample_dir,
)
from pqcbench.paths import HARNESS_ROOT
from pqcbench.prompts.render import templates_sha256
from pqcbench.report.passk import mean_pass_at_k, pass_at_k

MODEL = {
    "name": "m",
    "litellm_model": "openrouter/vendor/model",
    "provider": {"only": ["vendor"]},
}


def spec(**overrides: object) -> RunSpec:
    return RunSpec.model_validate(
        {"run_name": "r", "setting": "correctness", "model": MODEL, **overrides}
    )


# --- config -----------------------------------------------------------------------------


def test_defaults_match_the_plan() -> None:
    limits = Limits()
    assert limits.max_iterations == 150
    assert limits.cost_per_instance_usd == 4.0
    run = spec()
    assert run.spec_access is SpecAccess.RAG
    assert (run.retrieval.max_k, run.retrieval.calls_per_instance) == (3, 25)
    assert run.samples == 1  # k=1 unless a run deliberately asks for more


def test_fingerprint_ignores_operational_fields_only() -> None:
    base = spec().fingerprint(template_sha256="t")
    assert spec(run_name="other", global_cost_cap_usd=9).fingerprint(template_sha256="t") == base
    assert spec(limits={"max_iterations": 100}).fingerprint(template_sha256="t") != base
    assert spec(spec_access="files").fingerprint(template_sha256="t") != base
    assert spec().fingerprint(template_sha256="u") != base


def test_model_profile_rules() -> None:
    with pytest.raises(ValidationError):
        ModelProfile.model_validate({**MODEL, "litellm_model": "anthropic/claude"})
    with pytest.raises(ValidationError):
        ModelProfile.model_validate({**MODEL, "litellm_model": "openrouter/x/y:online"})
    with pytest.raises(ValidationError):
        ModelProfile.model_validate({**MODEL, "provider": {"only": []}})


def test_shipped_run_configs_load() -> None:
    for name in ("correctness-main", "conformance-main"):
        run = load_run_spec(HARNESS_ROOT / "configs" / "runs" / f"{name}.yaml")
        assert run.model.name == "gpt-6.1-sol"
    assert (
        load_run_spec(HARNESS_ROOT / "configs/runs/conformance-main.yaml").setting
        is Setting.CONFORMANCE
    )


# --- atomic io --------------------------------------------------------------------------


def test_jsonl_tolerates_a_torn_last_line(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    append_jsonl(path, [{"a": 1}, {"a": 2}])
    with path.open("a") as handle:
        handle.write('{"a": 3')
    assert read_jsonl(path) == [{"a": 1}, {"a": 2}]


def test_failed_write_keeps_previous_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "r.json"
    write_json(path, {"v": 1})

    def boom(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pqcbench.io_atomic.os.replace", boom)
    with pytest.raises(OSError):
        write_text(path, "partial")
    assert json.loads(path.read_text()) == {"v": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["r.json"]


# --- pass@k -----------------------------------------------------------------------------


def _brute_force(n: int, c: int, k: int) -> float:
    outcomes = [True] * c + [False] * (n - c)
    subsets = list(itertools.combinations(outcomes, k))
    return sum(any(s) for s in subsets) / len(subsets)


@pytest.mark.parametrize(("n", "c", "k"), [(3, 0, 1), (3, 1, 1), (3, 1, 3), (5, 2, 2), (6, 3, 4)])
def test_pass_at_k_matches_enumeration(n: int, c: int, k: int) -> None:
    assert pass_at_k(n, c, k) == pytest.approx(_brute_force(n, c, k))


def test_mean_pass_at_k() -> None:
    assert mean_pass_at_k([(3, 3), (3, 0)], k=1) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        pass_at_k(2, 1, 3)


# --- resume -----------------------------------------------------------------------------


def _write_prediction(
    run_dir: Path, *, status: ExitStatus, fingerprint: str, patch: bytes | None
) -> None:
    directory = sample_dir(run_dir, "demo__repo-1", 0)
    directory.mkdir(parents=True, exist_ok=True)
    patch_rel = None
    digest = None
    if patch is not None:
        (directory / "model.patch").write_bytes(patch)
        patch_rel = str((directory / "model.patch").relative_to(run_dir))
        digest = sha256_file(directory / "model.patch")
    prediction = Prediction(
        instance_id="demo__repo-1",
        setting=Setting.CORRECTNESS,
        sample=0,
        run_id="r",
        fingerprint=fingerprint,
        attempts=1,
        exit_status=status,
        model_patch_path=patch_rel,
        model_patch_sha256=digest,
    )
    write_json(directory / "prediction.json", prediction.model_dump(mode="json"))


def test_resume_rules(tmp_path: Path) -> None:
    assert not check_done(tmp_path, "demo__repo-1", 0, "fp").done
    _write_prediction(tmp_path, status=ExitStatus.INFRA_ERROR, fingerprint="fp", patch=None)
    assert not check_done(tmp_path, "demo__repo-1", 0, "fp").done
    _write_prediction(tmp_path, status=ExitStatus.FINISHED, fingerprint="other", patch=b"x")
    assert not check_done(tmp_path, "demo__repo-1", 0, "fp").done
    _write_prediction(tmp_path, status=ExitStatus.FINISHED, fingerprint="fp", patch=b"diff")
    assert check_done(tmp_path, "demo__repo-1", 0, "fp").done
    (sample_dir(tmp_path, "demo__repo-1", 0) / "model.patch").write_bytes(b"tampered")
    assert check_done(tmp_path, "demo__repo-1", 0, "fp").reason == "patch hash mismatch"
    _write_prediction(tmp_path, status=ExitStatus.NO_PREDICTION, fingerprint="fp", patch=None)
    assert check_done(tmp_path, "demo__repo-1", 0, "fp").done


def test_run_fingerprint_guard(tmp_path: Path) -> None:
    assert_run_fingerprint(tmp_path, "fp")  # new run: nothing to compare
    write_json(tmp_path / "run.json", {"fingerprint": "fp"})
    assert_run_fingerprint(tmp_path, "fp")
    with pytest.raises(FingerprintMismatch):
        assert_run_fingerprint(tmp_path, "different")


def _system(setting: Setting, access: SpecAccess, **retrieval: int) -> str:
    from pqcbench.config import RetrievalConfig
    from pqcbench.prompts.render import render_system_prompt

    return render_system_prompt(
        HARNESS_ROOT / "templates" / "prompts",
        setting=setting,
        spec_access=access,
        retrieval=RetrievalConfig(**retrieval),
    ).text


def test_system_prompt_role_and_setting_specific_rules() -> None:
    correctness = _system(Setting.CORRECTNESS, SpecAccess.RAG)
    conformance = _system(Setting.CONFORMANCE, SpecAccess.RAG)
    for text in (correctness, conformance):
        assert text.startswith("You are an expert cryptography engineer")
        assert "quantum-resistant (post-quantum, PQC)" in text and "NIST standards" in text
        assert "no internet access" in text and "kept but not graded" in text
    assert "hidden tests from the project." in correctness and "ACVP" not in correctness
    assert "deliver the change the task describes" in conformance
    assert "official NIST ACVP test" in conformance and "Both\n  must pass" in conformance


def test_system_prompt_describes_exactly_the_tools_the_agent_has() -> None:
    rag = _system(Setting.CORRECTNESS, SpecAccess.RAG)
    assert "spec_search(query, k)" in rag
    assert (
        "from 1 to 3 (default 3); a search\n  can return fewer" in rag
        and "as page\nimages" in rag
        and "at most 25 times" in rag
        and "most recent page images stay visible" not in rag  # no mid-run image cap
        and "Do not repeat searches" in rag
        and "whenever you are unsure" in rag
        and "single initial commit" in rag
    )
    assert "/workspace/specs" not in rag

    files = _system(Setting.CORRECTNESS, SpecAccess.FILES)
    assert "spec_search" not in files and "/workspace/specs" in files

    both = _system(Setting.CORRECTNESS, SpecAccess.RAG_AND_FILES)
    assert "spec_search(query, k)" in both and "/workspace/specs" in both

    none = _system(Setting.CORRECTNESS, SpecAccess.NONE)
    assert "spec_search" not in none and "No specification lookup is available" in none

    custom = _system(Setting.CORRECTNESS, SpecAccess.RAG, max_k=3, calls_per_instance=10)
    assert "from 1 to 3 (default 3)" in custom and "at most 10 times" in custom


def test_editing_the_system_prompt_changes_the_fingerprint(tmp_path: Path) -> None:
    import shutil

    templates = tmp_path / "prompts"
    shutil.copytree(HARNESS_ROOT / "templates" / "prompts", templates)
    before = templates_sha256(templates, Setting.CORRECTNESS)
    (templates / "system.md.j2").write_text("You are someone else.\n")
    assert templates_sha256(templates, Setting.CORRECTNESS) != before


# --- model profiles and experiments -----------------------------------------------------

MAIN_MODELS = {  # name -> (OpenRouter id, (input, output) USD per Mtok, reasoning effort)
    "gpt-6.1-sol": ("openai/gpt-6.1-sol", (2.0, 10.0), "medium"),
    "glm-5.3-flashx": ("z-ai/glm-5.3-flashx", (0.37, 1.25), "high"),  # chosen as high for GLM
    "kimi-k3.1-pro": ("moonshotai/kimi-k3.1-pro", (2.0, 10.0), "medium"),
}


def test_model_profiles_match_the_experiment_table() -> None:
    from pqcbench.config import load_model_profile

    models_dir = HARNESS_ROOT / "configs" / "models"
    for name, (openrouter_id, (price_in, price_out), effort) in MAIN_MODELS.items():
        profile = load_model_profile(models_dir / f"{name}.yaml")
        assert (profile.name, profile.openrouter_id) == (name, openrouter_id)
        assert profile.pricing is not None
        assert (profile.pricing.input_per_mtok, profile.pricing.output_per_mtok) == (
            price_in,
            price_out,
        )
        assert profile.provider.allow_fallbacks is False
        assert profile.reasoning_effort == effort
    assert {p.stem for p in models_dir.glob("*.yaml")} == set(MAIN_MODELS)


def test_paper_main_expands_to_three_models_by_two_settings() -> None:
    from pqcbench.config import expand_experiment

    runs = expand_experiment(HARNESS_ROOT / "configs" / "experiments" / "paper-main.yaml")
    assert len(runs) == 6  # 3 models × 2 settings
    assert {r.model.name for r in runs} == set(MAIN_MODELS)
    assert {r.setting for r in runs} == {Setting.CORRECTNESS, Setting.CONFORMANCE}
    assert all(
        r.spec_access is SpecAccess.RAG and r.limits.cost_per_instance_usd == 4.0 for r in runs
    )
    assert len({r.fingerprint(template_sha256="t") for r in runs}) == 6


def test_experiment_subsets_and_paper_ablations() -> None:
    from pqcbench.config import expand_experiment

    experiments = HARNESS_ROOT / "configs" / "experiments"
    subset = expand_experiment(
        experiments / "paper-main.yaml", models=["gpt-6.1-sol"], settings=["conformance"]
    )
    assert [(r.model.name, r.setting) for r in subset] == [
        ("gpt-6.1-sol", Setting.CONFORMANCE)
    ]
    with pytest.raises(ValueError, match="not in the experiment"):
        expand_experiment(experiments / "paper-main.yaml", models=["gemini-4-carbon"])

    subset = expand_experiment(
        experiments / "paper-main.yaml", models=["gpt-6.1-sol"],
        settings=["correctness"], instances=["open-quantum-safe__liboqs-2175"],
    )
    assert len(subset) == 1
    assert subset[0].instances == ("open-quantum-safe__liboqs-2175",)
    assert subset[0].limits.max_iterations == 150

    full = expand_experiment(experiments / "paper-main.yaml")
    ablation = expand_experiment(experiments / "paper-nospec.yaml")
    assert all(r.spec_access is SpecAccess.NONE for r in ablation)
    assert {(r.model.name, r.setting) for r in ablation} == {
        ("gpt-6.1-sol", Setting.CONFORMANCE)
    }
    assert ablation[0].default_run_id(template_sha256="t").split("-")[1] == "nospec"
    assert full[0].default_run_id(template_sha256="t").split("-")[1] == "rag"

    from pqcbench.config import TaskDetail

    statement = expand_experiment(experiments / "paper-statement.yaml")
    assert {(r.model.name, r.setting) for r in statement} == {
        ("gpt-6.1-sol", Setting.CONFORMANCE)
    }
    assert all(
        r.task_detail is TaskDetail.STATEMENT and r.spec_access is SpecAccess.RAG
        for r in statement
    )
    assert all(r.task_detail is TaskDetail.FULL for r in full)
    assert statement[0].default_run_id(template_sha256="t").split("-")[1:3] == ["rag", "stmt"]
    assert statement[0].fingerprint(template_sha256="t") != next(
        r for r in full if r.model.name == "gpt-6.1-sol" and r.setting is statement[0].setting
    ).fingerprint(template_sha256="t")


def test_paper_experiments_cover_the_dataset_and_120_attempts() -> None:
    from pqcbench.config import expand_experiment

    dataset = HARNESS_ROOT.parent / "pqc-bench/instances.jsonl"
    rows = [json.loads(line) for line in dataset.read_text().splitlines() if line.strip()]
    ids = {row["instance_id"] for row in rows}
    assert len(ids) == 15
    experiments = HARNESS_ROOT / "configs/experiments"
    assert {p.stem for p in experiments.glob("*.yaml")} == {
        "paper-main", "paper-nospec", "paper-statement",
    }
    for name, attempts in [("paper-main", 90), ("paper-nospec", 15), ("paper-statement", 15)]:
        runs = expand_experiment(experiments / f"{name}.yaml")
        assert all(set(r.instances) == ids and len(r.instances) == 15 for r in runs)
        assert all(r.samples == 1 for r in runs)
        assert sum(len(r.instances) * r.samples for r in runs) == attempts


@pytest.mark.parametrize("command", ["run", "infer", "grade"])
def test_cli_defaults_to_paper_main(command: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner
    from pqcbench.cli import main

    received = {}
    monkeypatch.setattr(main, "_execute", lambda **kwargs: received.update(kwargs))
    result = CliRunner().invoke(main.app, [command, "--dry-run"])
    assert result.exit_code == 0, result.output
    assert received["experiment"] == "paper-main"
    assert received["dry_run"] is True
