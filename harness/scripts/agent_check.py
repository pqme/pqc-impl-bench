"""Offline agent check for one instance: a scripted fake model drives the real agent stack.

uv run python scripts/agent_check.py open-quantum-safe__liboqs-2175 [--keep] [--real-spec]

--real-spec sends searches to the running vector-rag service instead of the fake one.
--condense makes the condenser fire after 6 steps and scripts eight extra steps.

Builds the task and agent images, runs one attempt through the gateway against a local fake
OpenAI-compatible model and a fake spec service, then checks the patch, logs, limits and
cleanup. No real model is called and no money is spent.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ["OPENROUTER_API_KEY"] = "sk-offline-check"  # never send a real key to the fake

from pqcbench.agent.runner import PATCH_FILE, AttemptInputs, run_attempt
from pqcbench.config import expand_experiment
from pqcbench.dataset.loader import load_instances
from pqcbench.grading.pr_cases import ensure_image, reference_image_id
from pqcbench.images.agent_image import build_agent_image
from pqcbench.images.task_image import (
    INSTANCE_LABEL,
    build_task_image,
    cleanup_instance,
    docker,
)
from pqcbench.orchestrate.stages import DockerStages
from pqcbench.orchestrate.timing import Timings
from pqcbench.paths import HARNESS_ROOT, default_layout

MARKER = "PQCBENCH_OFFLINE_CHECK.txt"
CONDENSE = "--condense" in sys.argv
SCRIPT = [
    ("terminal", {"command": f"printf 'offline check\\n' > {MARKER} && git status --short | head"}),
    ("spec_search", {"query": "SLH-DSA WOTS+ chain function", "k": 2}),
    ("finish", {"message": "done"}),
]
CONDENSE_SCRIPT = (
    [SCRIPT[0]] + [("terminal", {"command": f"echo step {i}"}) for i in range(8)] + [SCRIPT[-1]]
)


def _fill(schema: dict, given: dict) -> dict:
    """Add any required parameter the script does not set, from the tool's own schema."""
    args = dict(given)
    for name in schema.get("required", []):
        if name in args:
            continue
        prop = schema.get("properties", {}).get(name, {})
        if "enum" in prop:
            args[name] = "LOW" if "LOW" in prop["enum"] else prop["enum"][0]
        else:
            args[name] = {"boolean": False, "integer": 1, "number": 1, "array": []}.get(
                prop.get("type"), "x"
            )
    return args


class FakeModel(BaseHTTPRequestHandler):
    calls: list[dict] = []  # noqa: RUF012
    summaries = 0

    def _send(self, reply: dict) -> None:
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_: object) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeModel.calls.append(body)
        tools = {t["function"]["name"]: t["function"] for t in body.get("tools", [])}
        if not tools:  # only condenser summaries arrive without tools
            FakeModel.summaries += 1
            self._send(
                {
                    "id": "sum",
                    "object": "chat.completion",
                    "model": body["model"],
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {
                                "role": "assistant",
                                "content": "Summary: explored the repo.",
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 20, "cost": 0.001},
                }
            )
            return
        script = CONDENSE_SCRIPT if CONDENSE else SCRIPT
        step = len([c for c in FakeModel.calls if c.get("tools")]) - 1
        name, args = script[min(step, len(script) - 1)]
        if name not in tools:  # e.g. no spec_search in this run
            name, args = SCRIPT[-1]
        args = _fill(tools[name].get("parameters", {}), args)
        reply = {
            "id": f"fake-{step}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body["model"],
            "provider": "Fake",
            "choices": [{
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {"role": "assistant", "content": None, "tool_calls": [{
                    "id": f"call_{step}", "type": "function",
                    "function": {"name": name, "arguments": json.dumps(args)},
                }]},
            }],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050,
                      "cost": 0.01},
        }  # fmt: skip
        data = json.dumps(reply).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeSpec(BaseHTTPRequestHandler):
    seen: list[dict] = []  # noqa: RUF012

    def log_message(self, *_: object) -> None:
        pass

    def do_GET(self) -> None:  # /info: the locked documents, as the real service reports them
        from pqcbench.dataset.specs import SpecCatalog

        catalog = SpecCatalog.load(default_layout().specs_root)
        docs = {d.doc_id: d.pdf_sha256 for d in catalog.docs.values()}
        data = json.dumps({"model": "fake", "pages_indexed": 182, "documents": docs}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeSpec.seen.append(body)
        hits = [{"doc": body["docs"][0], "page": 28, "score": 0.9, "text": "Algorithm 5 chain"}]
        data = json.dumps({"results": hits}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _serve(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    # Host preflight uses loopback; the container gateway uses the bridge address.
    # These temporary stubs serve only synthetic test data and a fake API key.
    bind = "0.0.0.0" if sys.platform.startswith("linux") else "127.0.0.1"
    server = ThreadingHTTPServer((bind, 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    iid, keep, real_spec = sys.argv[1], "--keep" in sys.argv, "--real-spec" in sys.argv
    layout = default_layout()
    [instance] = load_instances(layout.instances_dir, only=[iid])
    out = layout.out_root / "agent-check" / f"{iid}-{int(time.time())}"
    model, spec = _serve(FakeModel), _serve(FakeSpec)
    host = "http://host.docker.internal"
    [run] = expand_experiment(
        HARNESS_ROOT / "configs/experiments/paper-main.yaml",
        models=["gpt-6.1-sol"], settings=["correctness"], instances=[iid],
    )  # fmt: skip
    if real_spec:
        from pqcbench.orchestrate.stages import DEFAULT_SPEC_UPSTREAM
    stages = DockerStages(
        evaluator=None,  # type: ignore[arg-type]
        grading_root=layout.grading_root,
        layout=layout,
        spec_upstream=DEFAULT_SPEC_UPSTREAM if real_spec else f"{host}:{spec.server_port}/search",
    )
    if CONDENSE:  # fire after 6 steps (12 events, the smallest valid size with keep_first=4)
        limits = run.limits.model_copy(update={"condenser_max_steps": 6})
        run = run.model_copy(update={"limits": limits})
    checks: dict[str, object] = {}
    ok = True
    expected = reference_image_id(layout.grading_root, instance.grading.reference)
    try:
        timings = Timings()
        source = ensure_image(instance.execution.base_image, expected)
        task = build_task_image(instance, source, expected)
        with timings.stage("agent_image_build"):
            image = build_agent_image(iid, task)
        item = type("Item", (), {"spec": run, "run_id": "offline", "fingerprint": "offline"})()
        inputs: AttemptInputs = stages.attempt_inputs(item, instance, 0)  # type: ignore[arg-type]
        inputs = AttemptInputs(**{**inputs.__dict__, "upstream": f"{host}:{model.server_port}"})
        prediction = run_attempt(inputs, image, out / iid / "s0", timings)
        attempt = out / iid / "s0"
        patch = (attempt / PATCH_FILE).read_text()
        tool_calls = [
            json.loads(x) for x in (attempt / "tool_calls.jsonl").read_text().splitlines()
        ]
        names = [c.get("tool_name") for c in tool_calls if c["type"] == "ActionEvent"]
        spec_path = attempt / "gateway" / "spec_calls.jsonl"
        spec_log = spec_path.read_text().splitlines() if spec_path.exists() else []
        # The request after the search must carry the page images (the SDK moves them from the
        # tool result into the user message that follows it).
        if not FakeModel.calls:
            checks["exit_status"] = prediction.exit_status.value
            checks["error"] = "The container gateway could not reach the scripted model; inspect attempt.json."
            raise RuntimeError(checks["error"])
        messages = FakeModel.calls[-1]["messages"]
        parts = [p for m in messages if isinstance(m.get("content"), list) for p in m["content"]]
        images = [p for p in parts if p.get("type") == "image_url"]
        checks = {
            "exit_status": prediction.exit_status.value,
            "iterations": prediction.iterations,
            "patch_has_marker": MARKER in patch,
            "patch_files": prediction.patch_stats.files,
            "patch_paths": [
                ln[11:].split(" b/")[0] for ln in patch.splitlines() if ln.startswith("diff --git ")
            ],
            "tool_calls": names,
            "spec_request": FakeSpec.seen[-1] if FakeSpec.seen else "real service",
            "spec_logged": len(spec_log),
            "images_sent_to_model": len(images),
            "image_url_chars": [len(p["image_url"]["url"]) for p in images],
            "captions": [
                p["text"] for p in parts if p.get("type") == "text" and p["text"].startswith("[")
            ],
            "gateway_usd": prediction.cost.gateway_usd,
            "prompt_tokens": prediction.llm.prompt_tokens,
            "system_prompt_sent": "expert cryptography engineer"
            in json.dumps(FakeModel.calls[0]["messages"][0]),
            "model_forced": FakeModel.calls[0]["model"],
            "timings": timings.as_dict(),
        }
        print(json.dumps(checks, indent=1, default=str))
        ok &= prediction.exit_status.value == "finished"
        ok &= checks["patch_has_marker"] and prediction.patch_stats.files == 1
        if CONDENSE:
            state = json.loads((attempt / "gateway" / "gateway_state.json").read_text())
            checks["condense_calls"] = state.get("condense_calls")
            checks["summaries_served"] = FakeModel.summaries
            ok &= names[-1] == "finish" and names.count("terminal") >= 9
            ok &= state.get("condense_calls", 0) >= 1 and FakeModel.summaries >= 1
        else:
            ok &= names == ["terminal", "spec_search", "finish"]
        ok &= real_spec or CONDENSE or (bool(FakeSpec.seen) and FakeSpec.seen[-1]["k"] <= 3)
        ok &= not real_spec or (
            1 <= len(images) <= 2
            and all(p["image_url"]["url"].startswith("data:image/png;base64,") for p in images)
        )
        llm_log = (attempt / "gateway" / "llm_calls.jsonl").read_text()
        checks["llm_log_bytes"] = len(llm_log)
        ok &= "data:image/" not in llm_log
        ok &= checks["system_prompt_sent"] and checks["model_forced"] == run.model.openrouter_id
        ok &= all(
            (attempt / n).exists()
            for n in (
                "trajectory.jsonl",
                "events.live.jsonl",
                "agent_server.log",
                "gateway/llm_calls.jsonl",
            )
        )
    finally:
        model.shutdown()
        model.server_close()
        spec.shutdown()
        spec.server_close()
        if not keep:
            cleanup_instance(iid, [] if instance.execution.base_image.startswith("sha256:") else [expected])
            left = docker("ps", "-aq", "--filter", f"label={INSTANCE_LABEL}={iid}").split()
            left += docker("images", "-q", "--filter", f"label={INSTANCE_LABEL}={iid}").split()
            left += docker(
                "network", "ls", "-q", "--filter", f"label={INSTANCE_LABEL}={iid}"
            ).split()
            checks["left_behind"] = left
            ok &= not left
            print("left behind:", left)
        out.mkdir(parents=True, exist_ok=True)
        (out / "check.json").write_text(json.dumps(checks, indent=2, default=str))
    print("PASS" if ok else "FAIL", out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
