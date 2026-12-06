"""Model gateway: provider pinning, cost logging, budget refusal (fake upstream, no network)."""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from pqcbench.paths import HARNESS_ROOT


class FakeOpenRouter(BaseHTTPRequestHandler):
    seen: ClassVar[list[dict]] = []

    def log_message(self, *_: object) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeOpenRouter.seen.append({"body": body, "auth": self.headers["Authorization"]})
        reply = json.dumps(
            {"model": body["model"], "provider": "Anthropic",
             "choices": [{"message": {"role": "assistant", "content": "ok"}}],
             "usage": {"prompt_tokens": 10, "completion_tokens": 2, "cost": 2.0}}
        ).encode()  # fmt: skip
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def _serve(handler: type[BaseHTTPRequestHandler]) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _post(port: int) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(
            {
                "model": "x",
                "messages": [],
                "provider": {"order": ["evil"]},
                "tools": [{"type": "function", "function": {"name": "t"}}],
            }
        ).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer dummy"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_gateway_pins_provider_logs_cost_and_enforces_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    monkeypatch.setenv("PQCBENCH_BUDGET_USD", "3.0")
    monkeypatch.setenv("PQCBENCH_PROVIDER", json.dumps({"only": ["anthropic"]}))
    monkeypatch.setenv("PQCBENCH_MODEL", "anthropic/claude-sonnet-5.5")
    monkeypatch.setenv("PQCBENCH_LOG_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location(
        "gateway", HARNESS_ROOT / "docker" / "gateway" / "gateway.py"
    )
    assert spec and spec.loader
    gateway = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway)
    assert "OPENROUTER_API_KEY" not in __import__("os").environ  # removed from the environment

    upstream = _serve(FakeOpenRouter)
    gateway.UPSTREAM = f"http://127.0.0.1:{upstream.server_port}"
    server = _serve(gateway.Handler)
    port = server.server_port

    assert _post(port)[0] == 200
    sent = FakeOpenRouter.seen[-1]
    assert sent["auth"] == "Bearer sk-test"
    assert sent["body"]["provider"] == {"only": ["anthropic"]}
    assert sent["body"]["model"] == "anthropic/claude-sonnet-5.5"
    assert _post(port)[0] == 200  # spent 4.0 now: over the 3.0 budget
    status, body = _post(port)
    assert status == 402 and "budget exhausted" in body["error"]["message"]
    assert len(FakeOpenRouter.seen) == 2

    calls = [json.loads(line) for line in (tmp_path / "llm_calls.jsonl").read_text().splitlines()]
    assert [c.get("cost_usd") for c in calls[:2]] == [2.0, 2.0] and calls[2]["refused"]
    state = json.loads((tmp_path / "gateway_state.json").read_text())
    assert state == {
        "spent_usd": 4.0, "calls": 2, "refused": 1, "refused_reason": "budget", "spec_calls": 0,
        "toolless_refused": 0,
        "images_dropped_max": 0,
        "condense_calls": 0,
    }  # fmt: skip
    assert "sk-test" not in (tmp_path / "llm_calls.jsonl").read_text()
    server.shutdown()
    upstream.shutdown()


class FakeSpecService(BaseHTTPRequestHandler):
    seen: ClassVar[list[dict]] = []

    def log_message(self, *_: object) -> None:
        pass

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeSpecService.seen.append(body)
        reply = json.dumps({"results": [{"doc": "FIPS-203", "page": 33, "text": "NTT"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def _load_gateway(monkeypatch: pytest.MonkeyPatch, log_dir: Path, **env: str):
    base = {"OPENROUTER_API_KEY": "sk-test", "PQCBENCH_BUDGET_USD": "100",
            "PQCBENCH_PROVIDER": "{}", "PQCBENCH_MODEL": "m", "PQCBENCH_LOG_DIR": str(log_dir)}  # fmt: skip
    for key, value in {**base, **env}.items():
        monkeypatch.setenv(key, value)
    spec = importlib.util.spec_from_file_location(
        "gateway", HARNESS_ROOT / "docker" / "gateway" / "gateway.py"
    )
    assert spec and spec.loader
    gateway = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gateway)
    return gateway


def _post_json(port: int, path: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_gateway_enforces_the_step_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path, PQCBENCH_MAX_CALLS="1")
    upstream = _serve(FakeOpenRouter)
    gateway.UPSTREAM = f"http://127.0.0.1:{upstream.server_port}"
    server = _serve(gateway.Handler)
    assert _post(server.server_port)[0] == 200
    status, body = _post(server.server_port)
    assert status == 402 and "step limit" in body["error"]["message"]
    state = json.loads((tmp_path / "gateway_state.json").read_text())
    assert (state["calls"], state["refused_reason"]) == (1, "max_calls")
    server.shutdown()
    upstream.shutdown()


def test_spec_search_is_filtered_capped_and_logged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _serve(FakeSpecService)
    gateway = _load_gateway(
        monkeypatch, tmp_path,
        PQCBENCH_SPEC_UPSTREAM=f"http://127.0.0.1:{spec.server_port}/search",
        PQCBENCH_SPEC_DOCS=json.dumps(["FIPS-203-ML-KEM-final"]),
        PQCBENCH_SPEC_MAX_K="5", PQCBENCH_SPEC_MAX_CALLS="2",
    )  # fmt: skip
    server = _serve(gateway.Handler)
    port = server.server_port
    status, body = _post_json(port, "/spec_search", {"query": "NTT", "k": 50})
    assert status == 200 and body["results"][0]["page"] == 33
    assert FakeSpecService.seen[-1] == {
        "query": "NTT", "k": 5, "docs": ["FIPS-203-ML-KEM-final"], "image": False
    }  # fmt: skip
    assert _post_json(port, "/spec_search", {"query": ""})[0] == 400  # not counted
    assert _post_json(port, "/spec_search", {"query": "again"})[0] == 200
    status, body = _post_json(port, "/spec_search", {"query": "third"})
    assert status == 429 and "limit" in body["error"]["message"]
    calls = (tmp_path / "spec_calls.jsonl").read_text().splitlines()
    assert [json.loads(c)["status"] for c in calls] == [200, 400, 200, 429]
    server.shutdown()
    spec.shutdown()


def test_spec_search_without_a_service_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path)
    server = _serve(gateway.Handler)
    status, body = _post_json(server.server_port, "/spec_search", {"query": "NTT"})
    assert status == 503 and "unavailable" in body["error"]["message"]
    server.shutdown()


def test_toolless_side_calls_are_refused_without_counting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path, PQCBENCH_MAX_CALLS="1")
    server = _serve(gateway.Handler)
    status, body = _post_json(server.server_port, "/v1/chat/completions", {"messages": []})
    assert status == 400 and "with tools" in body["error"]["message"]
    state = json.loads((tmp_path / "gateway_state.json").read_text())
    assert (state["calls"], state["refused_reason"], state["toolless_refused"]) == (0, None, 1)
    server.shutdown()


def test_spec_images_are_requested_and_kept_out_of_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class WithImage(FakeSpecService):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            FakeSpecService.seen.append(body)
            image = {"mime": "image/png", "sha256": "ab", "b64": "QUJD" * 1000}
            reply = json.dumps({"results": [{"doc": "d", "page": 1, "image": image}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    spec = _serve(WithImage)
    gateway = _load_gateway(
        monkeypatch, tmp_path, PQCBENCH_SPEC_IMAGES="1",
        PQCBENCH_SPEC_UPSTREAM=f"http://127.0.0.1:{spec.server_port}/search",
        PQCBENCH_SPEC_DOCS=json.dumps(["d"]),
    )  # fmt: skip
    server = _serve(gateway.Handler)
    status, body = _post_json(server.server_port, "/spec_search", {"query": "NTT", "k": 1})
    assert status == 200 and body["results"][0]["image"]["b64"] == "QUJD" * 1000  # agent gets it
    assert FakeSpecService.seen[-1]["image"] is True
    logged = json.loads((tmp_path / "spec_calls.jsonl").read_text())
    image = logged["response"]["results"][0]["image"]
    assert "b64" not in image and image == {"mime": "image/png", "sha256": "ab", "b64_chars": 4000}
    server.shutdown()
    spec.shutdown()


def test_model_log_never_holds_image_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path)
    url = "data:image/png;base64," + "QUJD" * 500
    record = {"request": {"messages": [{"content": [{"type": "image_url",
              "image_url": {"url": url}}, {"type": "text", "text": "page 28"}]}]}}  # fmt: skip
    gateway._log(record)
    logged = (tmp_path / "llm_calls.jsonl").read_text()
    assert "data:image/" not in logged and "page 28" in logged
    assert json.loads(logged)["request"]["messages"][0]["content"][0]["image_url"]["url"][
        "chars"
    ] == len(url)


def test_only_the_newest_page_images_stay_in_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    gateway = _load_gateway(monkeypatch, tmp_path)
    pages = [f"PAGE{i}" for i in range(5)]
    for i, b64 in enumerate(pages):  # as if spec_search had served them
        gateway.PAGES[hashlib.sha256(b64.encode()).hexdigest()] = f"FIPS-205 page {i}"
    other = {"type": "image_url", "image_url": {"url": "data:image/png;base64,USERIMG"}}
    request = {"messages": [
        {"role": "user", "content": [{"type": "image_url", "image_url": {
            "url": f"data:image/png;base64,{b}"}} for b in pages[:3]]},
        {"role": "user", "content": [other] + [{"type": "image_url", "image_url": {
            "url": f"data:image/png;base64,{b}"}} for b in pages[3:]]},
    ]}  # fmt: skip
    assert gateway.cap_page_images(request, keep=2) == (2, 3)
    first, second = (m["content"] for m in request["messages"])
    assert [p["type"] for p in first] == ["text", "text", "text"]
    assert "FIPS-205 page 0 removed from context" in first[0]["text"]
    assert second[0] == other  # images spec_search did not serve are left alone
    assert [p["image_url"]["url"][-5:] for p in second[1:]] == ["PAGE3", "PAGE4"]
    assert gateway.cap_page_images(request, keep=9) == (2, 0)


def test_page_images_are_dropped_in_batches_so_the_prefix_stays_stable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    gateway = _load_gateway(monkeypatch, tmp_path)

    def request_with(n: int) -> dict:
        parts = []
        for i in range(n):
            b64 = f"P{i:03d}"
            gateway.PAGES[hashlib.sha256(b64.encode()).hexdigest()] = f"doc page {i}"
            parts.append(
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
            )
        return {"messages": [{"role": "user", "content": parts}]}

    # keep at most 9, cut back to the newest 3: the cut point moves once per 6 new images
    results = {n: gateway.cap_page_images(request_with(n), keep=9, floor=3) for n in range(1, 22)}
    assert all(results[n] == (n, 0) for n in range(1, 10))
    assert [results[n][1] for n in (10, 12, 15, 16, 18, 21)] == [6, 6, 6, 12, 12, 12]
    assert all(results[n][0] <= 9 for n in results)


def test_condenser_summaries_pass_without_tools_and_skip_the_step_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path, PQCBENCH_MAX_CALLS="1")
    upstream = _serve(FakeOpenRouter)
    gateway.UPSTREAM = f"http://127.0.0.1:{upstream.server_port}"
    server = _serve(gateway.Handler)
    port = server.server_port
    assert _post(port)[0] == 200  # the one agent step allowed
    status, _ = _post_json(port, "/condense/v1/chat/completions", {"model": "x", "messages": []})
    assert status == 200  # summary: no tools needed, not stopped by the step limit
    assert _post_json(port, "/v1/chat/completions", {"model": "x", "messages": []})[0] == 400
    state = json.loads((tmp_path / "gateway_state.json").read_text())
    assert (state["calls"], state["condense_calls"], state["spent_usd"]) == (1, 1, 4.0)
    kinds = [
        json.loads(line).get("kind")
        for line in (tmp_path / "llm_calls.jsonl").read_text().splitlines()
    ]
    assert kinds[:2] == ["agent", "condense"]
    server.shutdown()
    upstream.shutdown()


def test_page_images_are_never_rewritten_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = _load_gateway(monkeypatch, tmp_path)  # no PQCBENCH_SPEC_MAX_IMAGES
    assert gateway.SPEC_MAX_IMAGES == 0  # images stay until the condenser summarises them
