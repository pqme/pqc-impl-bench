"""One agent attempt: gateway + agent container on an internal network, OpenHands conversation.

The agent server (and so every model call) runs inside the container; the harness drives it
through the gateway's forwarded port. The patch is always extracted, including after errors,
limits and timeouts, as the diff from the working tree the agent started with.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pqcbench.config import RunSpec
from pqcbench.dataset.models import Instance
from pqcbench.images.agent_image import AGENT_DIR, SERVER_PYTHON, TOOL_MODULE, AgentImage
from pqcbench.images.task_image import INSTANCE_LABEL, MANAGED, docker
from pqcbench.io_atomic import sha256_text, write_json, write_text
from pqcbench.orchestrate.records import (
    AttemptError,
    CostRecord,
    ExitStatus,
    LlmUsage,
    PatchStats,
    Prediction,
    RetrievalStats,
    SpecHit,
    SpecSearch,
)
from pqcbench.orchestrate.timing import Timings
from pqcbench.sandbox.network import (
    AGENT_ALIAS,
    AGENT_PORT,
    GATEWAY_ALIAS,
    GATEWAY_PORT,
    AttemptNetwork,
    SpecSettings,
    probe_no_egress,
    start_attempt_network,
    stop_attempt_network,
)

PATCH_FILE = "model.patch"
SERVER_HOME = "/agent-server/home"
_TREE = re.compile(r"^[0-9a-f]{40,64}$")
os.environ.setdefault("OPENHANDS_SUPPRESS_BANNER", "1")


class InfraError(RuntimeError):
    """The attempt could not run (not the agent's fault); retried, never scored."""


@dataclass(frozen=True)
class AttemptInputs:
    spec: RunSpec
    instance: Instance
    sample: int
    run_id: str
    fingerprint: str
    system_prompt: str  # appended to OpenHands' own system prompt
    task_prompt: str
    continue_prompt: str
    spec_settings: SpecSettings | None  # None when the run has no spec_search
    upstream: str | None = None  # offline tests only; defaults to OpenRouter


# --- container helpers ------------------------------------------------------------------


def _exec(container: str, workdir: str, script: str, timeout: float = 1800) -> str:
    return docker("exec", "-w", workdir, container, "sh", "-c", script, timeout=timeout)


def container_logs(container: str) -> str:
    proc = subprocess.run(
        ["docker", "logs", "--timestamps", container],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )  # fmt: skip
    return proc.stdout


def snapshot_tree(container: str, workdir: str, name: str) -> str:
    """Write the whole working tree (tracked and untracked, minus ignored) as a git tree."""
    script = (
        f'set -e; export GIT_INDEX_FILE=/tmp/pqcbench-{name}.idx; rm -f "$GIT_INDEX_FILE"; '
        'git read-tree HEAD; git add -A; git write-tree; rm -f "$GIT_INDEX_FILE"'
    )
    tree = _exec(container, workdir, script).strip().splitlines()[-1]
    if not _TREE.match(tree):
        raise InfraError(f"snapshot {name} failed: {tree!r}")
    return tree


def diff_trees(container: str, workdir: str, before: str, after: str) -> str:
    return _exec(container, workdir, f"git diff --binary --no-color --no-ext-diff {before} {after}")


def patch_stats(patch: str) -> PatchStats:
    files = [c for c in re.split(r"(?m)^(?=diff --git )", patch) if c.startswith("diff --git ")]
    return PatchStats(
        bytes=len(patch.encode()),
        files=len(files),
        binary_files=sum("GIT binary patch" in c or "Binary files " in c for c in files),
        crlf_files=sum("\r\n" in c for c in files),
        nested_git=any(re.search(r"(?m)^\+Subproject commit ", c) for c in files),
    )


# --- logs -------------------------------------------------------------------------------


class EventLog:
    """Writes every streamed event as it arrives (kept even if the run crashes)."""

    def __init__(self, path: Path) -> None:
        self._handle = path.open("a", encoding="utf-8")
        self._lock = threading.Lock()

    def __call__(self, event: Any) -> None:
        record = {"type": type(event).__name__, **_dump(event)}
        with self._lock:
            self._handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
            self._handle.flush()

    def close(self) -> None:
        self._handle.close()


def _dump(event: Any) -> dict:
    try:
        return event.model_dump(mode="json")
    except Exception:
        return {"repr": repr(event)}


def write_trajectory(events: Iterable[Any], out_dir: Path) -> list[dict]:
    """Final, ordered event list from the server, plus the tool calls alone."""
    records = [{"type": type(e).__name__, **_dump(e)} for e in events]
    tool_types = {"ActionEvent", "ObservationEvent", "AgentErrorEvent", "UserRejectObservation"}
    for name, rows in (
        ("trajectory.jsonl", records),
        ("tool_calls.jsonl", [r for r in records if r["type"] in tool_types]),
    ):
        text = "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows)
        write_text(out_dir / name, text)
    return records


def llm_usage(log_dir: Path) -> tuple[LlmUsage, list[str]]:
    usage, providers = LlmUsage(), []
    path = log_dir / "llm_calls.jsonl"
    if not path.exists():
        return usage, providers
    for line in path.read_text(encoding="utf-8").splitlines():
        call = json.loads(line)
        if call.get("refused"):
            continue
        u = call.get("usage") or {}
        usage.calls += 1
        usage.prompt_tokens += int(u.get("prompt_tokens") or 0)
        usage.completion_tokens += int(u.get("completion_tokens") or 0)
        usage.reasoning_tokens += int((u.get("completion_tokens_details") or {}).get(
            "reasoning_tokens") or 0)  # fmt: skip
        details = u.get("prompt_tokens_details") or {}
        usage.cache_read_tokens += int(details.get("cached_tokens") or 0)
        usage.cache_write_tokens += int(details.get("cache_write_tokens") or 0)
        if call.get("provider") and call["provider"] not in providers:
            providers.append(call["provider"])
    return usage, providers


def retrieval_stats(log_dir: Path, trajectory: list[dict]) -> RetrievalStats:
    stats = RetrievalStats(
        tool_calls=sum(
            r["type"] == "ActionEvent" and r.get("tool_name") == "spec_search" for r in trajectory
        )
    )
    path = log_dir / "spec_calls.jsonl"
    if not path.exists():
        return stats
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        call = json.loads(line)
        status = call.get("status")
        results = (call.get("response") or {}).get("results") or [] if status == 200 else []
        hits = [SpecHit(doc=str(r.get("doc")), page=int(r.get("page") or 0), score=r.get("score"))
                for r in results]  # fmt: skip
        if status == 200:
            stats.served += 1
            stats.pages_returned += len(hits)
        elif status == 429:
            stats.refused_limit += 1
        else:
            stats.errors += 1
        query = " ".join(str(call.get("query", "")).lower().split())
        repeated = bool(query) and query in seen
        stats.repeated_queries += repeated
        if query:
            seen.add(query)
        stats.searches.append(
            SpecSearch(
                n=n,
                query=str(call.get("query", "")),
                k=call.get("k"),
                status=status,
                count=len(hits),
                hits=hits,
                repeated=repeated,
            )
        )
    return stats


def auth_failures(log_dir: Path) -> int | None:
    """First 401/403 the provider returned in this attempt, if any."""
    path = log_dir / "llm_calls.jsonl"
    if not path.exists():
        return None
    for line in path.read_text(encoding="utf-8").splitlines():
        status = json.loads(line).get("status")
        if status in (401, 403):
            return status
    return None


def classify_exit(
    status: str | None, finished_by_tool: bool, gateway: dict, timed_out: bool, error: str
) -> ExitStatus:
    reason = gateway.get("refused_reason")
    if reason == "budget":
        return ExitStatus.COST_CAP
    if reason == "max_calls":
        return ExitStatus.MAX_ITERATIONS
    if timed_out:
        return ExitStatus.WALL_TIMEOUT
    if status == "finished" or finished_by_tool:
        return ExitStatus.FINISHED
    if status == "stuck":
        return ExitStatus.STUCK
    text = error.lower()
    if "iteration" in text:
        return ExitStatus.MAX_ITERATIONS
    if "context" in text and ("window" in text or "length" in text or "too long" in text):
        return ExitStatus.CONTEXT_LIMIT
    return ExitStatus.AGENT_ERROR


# --- the attempt ------------------------------------------------------------------------


def _wait_for_server(url: str, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=3) as resp:
                if resp.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise InfraError(f"agent server did not become healthy within {timeout_s:.0f}s")


def start_agent_container(
    inputs: AttemptInputs, image: AgentImage, net: AttemptNetwork, session_key: str
) -> str:
    iid = inputs.instance.instance_id
    name = f"pqcbench-agent-{secrets.token_hex(4)}"
    command = [SERVER_PYTHON, "-m", "openhands.agent_server", "--host", "0.0.0.0",
               "--port", str(AGENT_PORT)]  # fmt: skip
    if inputs.spec_settings is not None:
        command += ["--import-modules", TOOL_MODULE]
    env = {
        "OH_SESSION_API_KEYS_0": session_key,
        "OH_ENABLE_VSCODE": "false",
        "OPENHANDS_SUPPRESS_BANNER": "1",
        "LITELLM_LOCAL_MODEL_COST_MAP": "True",
        "LOG_JSON": "true",
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
    }
    if inputs.spec_settings is not None:  # the tool's schema reads its cap from the environment
        env["PQCBENCH_SPEC_MAX_K"] = str(inputs.spec_settings.max_k)
    flags = [f"--env={k}={v}" for k, v in env.items()]
    docker(
        "create", "--name", name, "--init",
        "--label", f"{MANAGED}=1", "--label", f"{INSTANCE_LABEL}={iid}",
        "--network", net.network, "--network-alias", AGENT_ALIAS,
        "--ulimit", "nofile=65536:65536",
        # The server keeps its state in relative paths; keep them out of the repository.
        "--workdir", SERVER_HOME,
        *flags, "--entrypoint", command[0], image.ref, *command[1:],
    )  # fmt: skip
    docker("start", name)
    return name


def _register_tools() -> None:
    """Import the tool modules the server uses, so the client can parse their events."""
    import importlib.util
    import sys

    import openhands.tools.file_editor
    import openhands.tools.task_tracker
    import openhands.tools.terminal  # noqa: F401

    if TOOL_MODULE not in sys.modules:
        spec = importlib.util.spec_from_file_location(TOOL_MODULE, AGENT_DIR / f"{TOOL_MODULE}.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[TOOL_MODULE] = module
        spec.loader.exec_module(module)


def run_attempt(
    inputs: AttemptInputs, image: AgentImage, out_dir: Path, timings: Timings
) -> Prediction:
    """Run one attempt end to end; raises ``InfraError`` if it could not run at all."""
    _register_tools()
    from openhands.sdk import LLM, Agent, Conversation
    from openhands.sdk.context import AgentContext
    from openhands.sdk.context.condenser import LLMSummarizingCondenser
    from openhands.sdk.tool import Tool
    from openhands.sdk.workspace import RemoteWorkspace
    from pydantic import SecretStr

    spec, instance = inputs.spec, inputs.instance
    limits, profile = spec.limits, spec.model
    out_dir.mkdir(parents=True, exist_ok=True)
    log_dir = out_dir / "gateway"
    errors: list[AttemptError] = []
    started = time.monotonic()
    net = container = conversation = events_log = None
    status_text: str | None = None
    trajectory: list[dict] = []
    finished_by_tool = timed_out = False
    continues, error_text = 0, ""
    patch, base_tree = None, None
    try:
        with timings.stage("network_start"):
            net = start_attempt_network(
                instance.instance_id, profile, limits.cost_per_instance_usd, log_dir,
                max_calls=limits.max_iterations, spec=inputs.spec_settings,
                upstream=inputs.upstream,
            )  # fmt: skip
        session_key = secrets.token_urlsafe(24)
        with timings.stage("agent_start"):
            container = start_agent_container(inputs, image, net, session_key)
            if not probe_no_egress(container):
                raise InfraError("agent container can reach the internet")
            _wait_for_server(net.agent_url, limits.agent_startup_timeout_s)
        with timings.stage("snapshot"):
            base_tree = snapshot_tree(container, image.workdir, "base")

        pricing = profile.pricing
        llm = LLM(
            model=profile.litellm_model,
            base_url=f"http://{GATEWAY_ALIAS}:{GATEWAY_PORT}/v1",
            api_key=SecretStr("pqcbench-gateway"),  # the gateway holds the real key
            usage_id="agent",
            num_retries=limits.llm_num_retries,
            timeout=limits.llm_timeout_s,
            temperature=profile.temperature,
            reasoning_effort=profile.reasoning_effort,
            max_output_tokens=profile.max_output_tokens,
            input_cost_per_token=pricing.input_per_mtok / 1e6 if pricing else None,
            output_cost_per_token=pricing.output_per_mtok / 1e6 if pricing else None,
            drop_params=True,
            api_mode="chat",  # the gateway only serves chat completions
            # The SDK does not know every model; without this it silently drops images.
            capability_overrides={"supports_vision": "image" in profile.input_modalities},
        )
        tools = [
            Tool(name="terminal", params={"terminal_type": "subprocess"}),
            Tool(name="file_editor"),
            Tool(name="task_tracker"),
        ]
        if inputs.spec_settings is not None:
            tools.append(Tool(name="spec_search"))
        # Summaries use the same model through the gateway's /condense path: they count towards
        # the cost cap but not the step limit.
        condenser = LLMSummarizingCondenser(
            llm=llm.model_copy(
                update={
                    "base_url": f"http://{GATEWAY_ALIAS}:{GATEWAY_PORT}/condense/v1",
                    "usage_id": "condenser",
                }
            ),
            max_size=2 * limits.condenser_max_steps,  # the SDK counts events
            max_tokens=limits.condenser_max_tokens,
            keep_first=4,
        )
        agent = Agent(
            llm=llm,
            tools=tools,
            include_default_tools=["FinishTool"],
            agent_context=AgentContext(system_message_suffix=inputs.system_prompt),
            condenser=condenser,
        )
        workspace = RemoteWorkspace(
            host=net.agent_url, working_dir=image.workdir, api_key=session_key
        )
        events_log = EventLog(out_dir / "events.live.jsonl")
        conversation = Conversation(
            agent=agent,
            workspace=workspace,
            callbacks=[events_log],
            max_iteration_per_run=limits.max_iterations,
            stuck_detection=True,
            visualizer=None,
        )
        deadline = started + limits.wall_time_s
        message = inputs.task_prompt
        with timings.stage("agent_run"):
            while True:
                conversation.send_message(message)
                remaining = deadline - time.monotonic()
                try:
                    conversation.run(timeout=max(remaining, 1.0))
                except Exception as exc:
                    error_text = f"{type(exc).__name__}: {exc}"
                status_text = str(getattr(conversation.state.execution_status, "value", ""))
                finished_by_tool = any(
                    type(e).__name__ == "ActionEvent" and getattr(e, "tool_name", "") == "finish"
                    for e in conversation.state.events
                )
                timed_out = time.monotonic() >= deadline
                stop = (
                    finished_by_tool
                    or timed_out
                    or net.state().get("refused_reason")
                    or status_text != "finished"
                    or continues >= limits.max_continue_prompts
                )
                if stop:
                    break
                continues += 1  # the agent stopped without calling finish
                message = inputs.continue_prompt
            if timed_out:
                conversation.pause()
    except InfraError:
        raise
    except Exception as exc:
        error_text = error_text or f"{type(exc).__name__}: {exc}"
        errors.append(AttemptError(attempt=1, error_class=type(exc).__name__,
                                   message=str(exc)[:2000], stage="agent"))  # fmt: skip
    finally:
        try:
            if container and base_tree:
                with timings.stage("patch_extract"):
                    final_tree = snapshot_tree(container, image.workdir, "final")
                    patch = diff_trees(container, image.workdir, base_tree, final_tree)
                write_text(out_dir / PATCH_FILE, patch)
            if conversation is not None:
                trajectory = write_trajectory(conversation.state.events, out_dir)
        finally:
            if events_log:
                events_log.close()
            if conversation is not None:
                with contextlib.suppress(Exception):
                    conversation.close()
            if container:
                write_text(out_dir / "agent_server.log", container_logs(container))
                docker("rm", "-f", container, check=False)
            if net:
                stop_attempt_network(net)

    if base_tree is None:
        raise InfraError(error_text or "the agent container never became ready")
    gateway = net.state() if net else {}
    auth = auth_failures(log_dir)
    if auth:  # the provider refused our credentials: not the model's fault, never scored
        raise InfraError(f"model provider rejected the request: HTTP {auth} (check the API key)")
    if error_text and not gateway.get("calls"):  # failed before any model call reached the gateway
        raise InfraError(f"no model call was served: {error_text[:300]}")
    usage, providers = llm_usage(log_dir)
    exit_status = classify_exit(status_text, finished_by_tool, gateway, timed_out, error_text)
    if error_text and not errors:
        errors.append(AttemptError(attempt=1, error_class="ConversationError",
                                   message=error_text[:2000], stage="agent"))  # fmt: skip
    sdk_cost = None
    with contextlib.suppress(Exception):
        sdk_cost = conversation.conversation_stats.get_combined_metrics().accumulated_cost
    iid = instance.instance_id
    prediction = Prediction(
        instance_id=iid,
        setting=spec.setting,
        sample=inputs.sample,
        run_id=inputs.run_id,
        fingerprint=inputs.fingerprint,
        attempts=1,
        exit_status=exit_status,
        model_patch_path=f"{out_dir.parent.name}/{out_dir.name}/{PATCH_FILE}"
        if patch is not None
        else None,
        model_patch_sha256=sha256_text(patch) if patch is not None else None,
        patch_stats=patch_stats(patch or ""),
        iterations=int(gateway.get("calls", 0)),
        wall_s=round(time.monotonic() - started, 1),
        llm=usage,
        cost=CostRecord(gateway_usd=gateway.get("spent_usd"), sdk_usd=sdk_cost),
        providers_seen=providers,
        continue_prompts=continues,
        retrieval_calls=int(gateway.get("spec_calls", 0)),
        retrieval=retrieval_stats(log_dir, trajectory).model_copy(
            update={"images_dropped_max": int(gateway.get("images_dropped_max", 0))}
        ),
        errors=errors,
    )
    write_json(out_dir / "attempt.json", {"execution_status": status_text,
               "finished_by_tool": finished_by_tool, "error": error_text,
               "condense_calls": int(gateway.get("condense_calls", 0))})  # fmt: skip
    return prediction
