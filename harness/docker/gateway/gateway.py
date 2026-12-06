"""OpenRouter gateway for one agent attempt (stdlib only, runs in its own container).

The agent container sits on an internal network whose only other member is this gateway, so
it has no route to the internet and never holds the API key. The gateway pins the provider
routing, logs every call with usage and cost, and refuses calls once the budget is spent.

Environment: OPENROUTER_API_KEY, PQCBENCH_BUDGET_USD, PQCBENCH_PROVIDER (JSON),
PQCBENCH_MODEL (OpenRouter id), PQCBENCH_LOG_DIR, optional PQCBENCH_MAX_CALLS (step cap),
PQCBENCH_SPEC_UPSTREAM (search URL), PQCBENCH_SPEC_DOCS (JSON list), PQCBENCH_SPEC_MAX_K,
PQCBENCH_SPEC_MAX_CALLS, PQCBENCH_SPEC_IMAGES and PQCBENCH_SPEC_MAX_IMAGES. Listens on :4000
for model calls and ``/spec_search``. With
PQCBENCH_AGENT_TARGET=host:port it also forwards TCP :8000 to the agent server, so the harness
can reach a container on an internal network (ports cannot be published there).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM = os.environ.get("PQCBENCH_UPSTREAM", "https://openrouter.ai/api/v1")  # tests only
KEY = os.environ.pop("OPENROUTER_API_KEY")
BUDGET = float(os.environ["PQCBENCH_BUDGET_USD"])
PROVIDER = json.loads(os.environ["PQCBENCH_PROVIDER"])
MODEL = os.environ["PQCBENCH_MODEL"]
LOG_DIR = Path(os.environ.get("PQCBENCH_LOG_DIR", "/logs"))
MAX_CALLS = int(os.environ.get("PQCBENCH_MAX_CALLS", "0")) or None
SPEC_UPSTREAM = os.environ.get("PQCBENCH_SPEC_UPSTREAM") or None
SPEC_DOCS = json.loads(os.environ.get("PQCBENCH_SPEC_DOCS", "[]"))
SPEC_MAX_K = int(os.environ.get("PQCBENCH_SPEC_MAX_K", "3"))
SPEC_MAX_CALLS = int(os.environ.get("PQCBENCH_SPEC_MAX_CALLS", "25"))
SPEC_IMAGES = os.environ.get("PQCBENCH_SPEC_IMAGES") == "1"  # return pages as images
SPEC_MAX_IMAGES = int(os.environ.get("PQCBENCH_SPEC_MAX_IMAGES", "0"))  # 0: never rewrite images
PAGES: dict[str, str] = {}  # sha256 of a served page image's base64 -> "doc page N"
LOCK = threading.Lock()
STATE = {
    "spent_usd": 0.0,
    "calls": 0,
    "refused": 0,
    "refused_reason": None,
    "spec_calls": 0,
    "toolless_refused": 0,
    "images_dropped_max": 0,  # most spec page images removed from any one request
    "condense_calls": 0,  # condenser summaries: count towards the budget, not the step limit
}


def _scrub_images(value):
    """Data URLs become their hash and length, so a log line never holds image bytes."""
    if isinstance(value, str) and value.startswith("data:image/"):
        return {"data_url_sha256": hashlib.sha256(value.encode()).hexdigest(), "chars": len(value)}
    if isinstance(value, dict):
        return {k: _scrub_images(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_images(v) for v in value]
    return value


def _log(record: dict) -> None:
    with LOCK, (LOG_DIR / "llm_calls.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(_scrub_images(record), ensure_ascii=False) + "\n")


def _log_spec(record: dict) -> None:
    with LOCK, (LOG_DIR / "spec_calls.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(_scrub_images(record), ensure_ascii=False) + "\n")


def _without_image_data(reply: bytes) -> dict:
    """The response for the log: images keep their hash and size, not their bytes."""
    try:
        parsed = json.loads(reply or b"{}")
    except ValueError:
        return {"raw": reply[:2000].decode(errors="replace")}
    for hit in parsed.get("results") or []:
        image = hit.get("image")
        if isinstance(image, dict) and "b64" in image:
            hit["image"] = {k: v for k, v in image.items() if k != "b64"} | {
                "b64_chars": len(image["b64"])
            }
    return parsed


def _remember_pages(reply: bytes) -> None:
    try:
        hits = json.loads(reply).get("results") or []
    except ValueError:
        return
    for hit in hits:
        b64 = (hit.get("image") or {}).get("b64")
        if b64:
            key = hashlib.sha256(b64.encode()).hexdigest()
            PAGES[key] = f"{hit.get('doc')} page {hit.get('page')}"


def cap_page_images(request: dict, keep: int, floor: int = 1) -> tuple[int, int]:
    """Keep at most ``keep`` spec page images, dropping the oldest in batches.

    Once more than ``keep`` have built up, the oldest are replaced by a note naming the page,
    down to the newest ``floor``. The cut point moves only once per ``keep - floor`` new
    images, so the cached prompt prefix survives several searches instead of breaking on
    every step. Images not served by spec_search are left alone. Returns (kept, dropped).
    """
    found = []  # (part list, index, page label), oldest first
    for message in request.get("messages") or []:
        parts = message.get("content")
        if not isinstance(parts, list):
            continue
        for i, part in enumerate(parts):
            url = (part.get("image_url") or {}).get("url", "") if isinstance(part, dict) else ""
            if not url.startswith("data:image/"):
                continue
            label = PAGES.get(hashlib.sha256(url.split(",", 1)[-1].encode()).hexdigest())
            if label:
                found.append((parts, i, label))
    step = max(1, keep - max(0, min(floor, keep)))
    excess = len(found) - keep
    drop = found[: step * -(-excess // step)] if excess > 0 else []
    for parts, i, label in drop:
        parts[i] = {"type": "text", "text": f"[page image of {label} removed from context to "
                    "save space; search again if you need it]"}  # fmt: skip
    return len(found) - len(drop), len(drop)


def _save_state() -> None:
    tmp = LOG_DIR / ".gateway_state.json"
    tmp.write_text(json.dumps(STATE))
    tmp.replace(LOG_DIR / "gateway_state.json")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: object) -> None:  # requests are logged as JSON lines instead
        pass

    def _reply(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/health":
            self._reply(200, json.dumps(STATE).encode())
        else:
            self._reply(404, b'{"error":"not found"}')

    def _error(self, status: int, message: str) -> None:
        self._reply(status, json.dumps({"error": {"message": message, "code": status}}).encode())

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0].rstrip("/")
        condense = path.startswith("/condense/")
        path = path.removeprefix("/condense").removeprefix("/v1")
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if path == "/spec_search":
            self._spec_search(body)
        elif path == "/chat/completions":
            self._chat(body, condense=condense)
        else:
            self._error(404, "only /chat/completions and /spec_search are served")

    def _spec_search(self, body: dict) -> None:
        started = time.time()
        query, k = str(body.get("query", "")).strip(), int(body.get("k") or SPEC_MAX_K)
        with LOCK:
            over = bool(query) and STATE["spec_calls"] >= SPEC_MAX_CALLS
            if query and not over:
                STATE["spec_calls"] += 1
        record = {"ts": started, "query": query, "k": k, "docs": SPEC_DOCS}
        if not query:
            status, message = 400, "query must not be empty"
        elif over:
            status, message = 429, f"spec_search call limit reached ({SPEC_MAX_CALLS} per task)"
        elif not SPEC_UPSTREAM:
            status, message = 503, "spec_search is unavailable"
        else:
            payload = {"query": query, "k": max(1, min(k, SPEC_MAX_K)), "docs": SPEC_DOCS,
                       "image": SPEC_IMAGES}  # fmt: skip
            upstream = urllib.request.Request(
                SPEC_UPSTREAM,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(upstream, timeout=120) as resp:
                    status, reply = resp.status, resp.read()
            except urllib.error.HTTPError as exc:
                status, reply = exc.code, exc.read()
            except (urllib.error.URLError, OSError, ValueError) as exc:
                status, reply = 502, json.dumps({"error": {"message": f"spec: {exc}"}}).encode()
            if status == 200:
                _remember_pages(reply)
            _log_spec({**record, "status": status, "latency_s": round(time.time() - started, 3),
                       "response": _without_image_data(reply)})  # fmt: skip
            _save_state()
            self._reply(status, reply)
            return
        _log_spec({**record, "status": status, "error": message})
        _save_state()
        self._error(status, message)

    def _refuse(self, started: float, reason: str, message: str) -> None:
        with LOCK:
            STATE["refused"] += 1
            STATE["refused_reason"] = reason
        _log({"ts": started, "refused": True, "reason": reason, "spent_usd": STATE["spent_usd"]})
        _save_state()
        self._error(402, message)

    def _chat(self, request: dict, condense: bool = False) -> None:
        started = time.time()
        if not condense and not request.get("tools"):
            # Side calls such as auto-titling: never forwarded, never counted as a step.
            with LOCK:
                STATE["toolless_refused"] += 1
            _log({"ts": started, "refused": True, "reason": "no_tools"})
            _save_state()
            self._error(400, "pqcbench: only agent steps (with tools) are served")
            return
        if STATE["spent_usd"] >= BUDGET:
            spent = STATE["spent_usd"]
            self._refuse(
                started, "budget", f"pqcbench budget exhausted: ${spent:.4f} of ${BUDGET:.2f}"
            )
            return
        if not condense and MAX_CALLS is not None and STATE["calls"] >= MAX_CALLS:
            self._refuse(
                started, "max_calls", f"pqcbench step limit reached: {MAX_CALLS} model calls"
            )
            return
        kept, dropped = 0, 0
        if SPEC_MAX_IMAGES:
            kept, dropped = cap_page_images(
                request, SPEC_MAX_IMAGES, floor=min(SPEC_MAX_K, SPEC_MAX_IMAGES)
            )
        with LOCK:
            STATE["images_dropped_max"] = max(STATE["images_dropped_max"], dropped)
        request["model"] = MODEL
        request["provider"] = PROVIDER
        request["usage"] = {"include": True}
        request["stream"] = False
        upstream = urllib.request.Request(
            UPSTREAM + "/chat/completions",
            data=json.dumps(request).encode(),
            headers={
                "Authorization": f"Bearer {KEY}",
                "Content-Type": "application/json",
                "X-Title": "pqcbench",
            },
        )
        try:
            with urllib.request.urlopen(upstream, timeout=900) as resp:
                status, body = resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            status, body = exc.code, exc.read()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            status, body = 502, json.dumps({"error": {"message": f"upstream: {exc}"}}).encode()
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            parsed = {"raw": body.decode(errors="replace")[:2000]}
        usage = parsed.get("usage") or {}
        cost = float(usage.get("cost") or 0.0)
        with LOCK:
            STATE["spent_usd"] += cost
            STATE["condense_calls" if condense else "calls"] += 1
        _log(
            {
                "ts": started,
                "latency_s": round(time.time() - started, 3),
                "status": status,
                "provider": parsed.get("provider"),
                "model": parsed.get("model"),
                "usage": usage,
                "cost_usd": cost,
                "kind": "condense" if condense else "agent",
                "page_images_kept": kept,
                "page_images_dropped": dropped,
                "spent_usd": STATE["spent_usd"],
                "request": request,
                "response": parsed,
            }
        )
        _save_state()
        self._reply(status, body)


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (src, dst):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


def forward_agent(target: str, port: int = 8000) -> None:
    host, target_port = target.rsplit(":", 1)
    listener = socket.create_server(("0.0.0.0", port), reuse_port=False)
    while True:
        client, _ = listener.accept()
        try:
            upstream = socket.create_connection((host, int(target_port)), timeout=10)
        except OSError:
            client.close()
            continue
        upstream.settimeout(None)
        for a, b in ((client, upstream), (upstream, client)):
            threading.Thread(target=_pipe, args=(a, b), daemon=True).start()


if __name__ == "__main__":
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _save_state()
    if target := os.environ.get("PQCBENCH_AGENT_TARGET"):
        threading.Thread(target=forward_agent, args=(target,), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 4000), Handler).serve_forever()
