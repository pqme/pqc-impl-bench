"""Agent runner helpers: exit-status mapping, patch stats, token totals."""

from __future__ import annotations

import json
from pathlib import Path

from pqcbench.agent.runner import classify_exit, llm_usage, patch_stats
from pqcbench.orchestrate.records import ExitStatus


def test_limits_take_precedence_over_the_conversation_status() -> None:
    assert classify_exit("error", False, {"refused_reason": "budget"}, False, "") is (
        ExitStatus.COST_CAP
    )
    assert classify_exit("error", False, {"refused_reason": "max_calls"}, False, "") is (
        ExitStatus.MAX_ITERATIONS
    )
    assert classify_exit("running", False, {}, True, "") is ExitStatus.WALL_TIMEOUT
    assert classify_exit("finished", True, {}, False, "") is ExitStatus.FINISHED
    assert classify_exit("stuck", False, {}, False, "") is ExitStatus.STUCK
    assert classify_exit("error", False, {}, False, "max iterations reached") is (
        ExitStatus.MAX_ITERATIONS
    )
    assert classify_exit("error", False, {}, False, "ContextWindowExceeded: window") is (
        ExitStatus.CONTEXT_LIMIT
    )
    assert classify_exit("error", False, {}, False, "boom") is ExitStatus.AGENT_ERROR


def test_patch_stats_counts_files_binaries_and_nested_repos() -> None:
    text = (
        "diff --git a/a.c b/a.c\n--- a/a.c\n+++ b/a.c\n@@ -1 +1 @@\n-x\n+y\n"
        "diff --git a/b.bin b/b.bin\nnew file mode 100644\nGIT binary patch\nliteral 1\n"
        "diff --git a/sub b/sub\nnew file mode 160000\n--- /dev/null\n+++ b/sub\n"
        "@@ -0,0 +1 @@\n+Subproject commit 0123\n"
    )
    stats = patch_stats(text)
    assert (stats.files, stats.binary_files, stats.nested_git) == (3, 1, True)
    assert patch_stats("").files == 0


def test_llm_usage_sums_gateway_calls_and_skips_refusals(tmp_path: Path) -> None:
    calls = [
        {"provider": "Google", "usage": {"prompt_tokens": 100, "completion_tokens": 10,
         "completion_tokens_details": {"reasoning_tokens": 4},
         "prompt_tokens_details": {"cached_tokens": 60}}},
        {"provider": "Google", "usage": {"prompt_tokens": 200, "completion_tokens": 20}},
        {"refused": True, "reason": "budget"},
    ]  # fmt: skip
    (tmp_path / "llm_calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    usage, providers = llm_usage(tmp_path)
    assert (usage.calls, usage.prompt_tokens, usage.completion_tokens) == (2, 300, 30)
    assert (usage.reasoning_tokens, usage.cache_read_tokens) == (4, 60)
    assert providers == ["Google"]
    assert llm_usage(tmp_path / "missing")[0].calls == 0


def test_retrieval_stats_record_each_query_page_and_count(tmp_path: Path) -> None:
    from pqcbench.agent.runner import retrieval_stats
    from pqcbench.orchestrate.layout import Phase
    from pqcbench.orchestrate.records import Prediction
    from pqcbench.report.summary import search_rows, write_summaries

    hit = {"doc": "FIPS-205-SLH-DSA-final", "page": 28, "score": 0.9, "text": "chain"}
    calls = [
        {"query": "WOTS+ chain", "k": 3, "status": 200,
         "response": {"results": [hit, dict(hit, page=29, score=0.7)]}},
        {"query": "  wots+   CHAIN ", "k": 3, "status": 200, "response": {"results": [hit]}},
        {"query": "FORS", "k": 10, "status": 429, "error": "limit"},
    ]  # fmt: skip
    gateway = tmp_path / "gateway"
    gateway.mkdir()
    (gateway / "spec_calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls))
    trajectory = [{"type": "ActionEvent", "tool_name": "spec_search"}] * 4
    stats = retrieval_stats(gateway, trajectory)
    assert (stats.tool_calls, stats.served, stats.refused_limit) == (4, 2, 1)
    assert (stats.repeated_queries, stats.pages_returned) == (1, 3)
    first = stats.searches[0]
    assert (first.n, first.query, first.k, first.count) == (1, "WOTS+ chain", 3, 2)
    assert [(h.doc, h.page) for h in first.hits] == [
        ("FIPS-205-SLH-DSA-final", 28),
        ("FIPS-205-SLH-DSA-final", 29),
    ]
    assert stats.searches[1].repeated and stats.searches[2].count == 0

    attempt = tmp_path / "run" / "iid" / "s0"
    attempt.mkdir(parents=True)
    prediction = Prediction(instance_id="iid", setting="correctness", sample=0, run_id="r",
                            fingerprint="f", attempts=1, exit_status="finished",
                            retrieval=stats)  # fmt: skip
    (attempt / "prediction.json").write_text(prediction.model_dump_json())
    rows = search_rows(tmp_path / "run")
    assert [(r["n"], r.get("rank"), r.get("page")) for r in rows] == [
        (1, 1, 28), (1, 2, 29), (2, 1, 28), (3, None, None)
    ]  # fmt: skip
    summary = write_summaries(tmp_path / "run", Phase.INFERENCE)
    assert (summary["spec_calls"], summary["spec_repeated_queries"]) == (4, 1)
    assert summary["attempts_hitting_spec_limit"] == 1
    assert (tmp_path / "run" / "spec_searches.csv").read_text().count("\n") == 5


def test_provider_auth_failures_are_detected(tmp_path: Path) -> None:
    from pqcbench.agent.runner import auth_failures

    log = tmp_path / "llm_calls.jsonl"
    log.write_text(json.dumps({"refused": True, "reason": "no_tools"}) + "\n")
    assert auth_failures(tmp_path) is None
    log.write_text(log.read_text() + json.dumps({"status": 401, "response": {}}) + "\n")
    assert auth_failures(tmp_path) == 401
    assert auth_failures(tmp_path / "missing") is None
