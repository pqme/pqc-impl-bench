"""Per-attempt internal network with the model gateway as its only reachable host.

The agent container joins only the internal network, so it cannot reach the internet. The
gateway joins both that network and the default bridge and holds the API key.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from pqcbench.config import ModelProfile
from pqcbench.images.task_image import INSTANCE_LABEL, MANAGED, docker
from pqcbench.paths import HARNESS_ROOT

GATEWAY_IMAGE = "python:3.12-alpine"
GATEWAY_ALIAS = "llm-gateway"
GATEWAY_PORT = 4000
AGENT_ALIAS = "agent"
AGENT_PORT = 8000


class GatewayError(RuntimeError):
    pass


@dataclass(frozen=True)
class SpecSettings:
    upstream: str | None  # spec service URL reachable from the gateway, None if unavailable
    docs: tuple[str, ...]
    max_k: int
    max_calls: int
    images: bool = False  # pages as images (multimodal models) instead of extracted text
    images_in_context: int | None = None  # None: never rewrite page images mid-run


@dataclass(frozen=True)
class AttemptNetwork:
    network: str
    gateway: str
    log_dir: Path
    agent_url: str  # host-side URL of the agent server, through the gateway

    @property
    def base_url(self) -> str:
        """What the agent's LLM config points at, from inside the internal network."""
        return f"http://{GATEWAY_ALIAS}:{GATEWAY_PORT}/v1"

    def state(self) -> dict:
        try:
            return json.loads((self.log_dir / "gateway_state.json").read_text())
        except (OSError, ValueError):
            return {}

    def spent_usd(self) -> float:
        return float(self.state().get("spent_usd", 0.0))


def check_api_key(timeout_s: float = 30) -> None:
    """Fail fast if OpenRouter rejects the key (a free call that never spends credit)."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise GatewayError("OPENROUTER_API_KEY is not set (put it in the repository's .env)")
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s):
            return
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise GatewayError(f"OpenRouter rejected OPENROUTER_API_KEY (HTTP {exc.code})") from exc
        raise GatewayError(f"could not check OPENROUTER_API_KEY: HTTP {exc.code}") from exc
    except OSError as exc:
        raise GatewayError(f"could not reach OpenRouter to check the key: {exc}") from exc


def start_attempt_network(
    instance_id: str,
    model: ModelProfile,
    budget_usd: float,
    log_dir: Path,
    *,
    max_calls: int | None = None,
    spec: SpecSettings | None = None,
    upstream: str | None = None,  # offline tests only; defaults to OpenRouter
) -> AttemptNetwork:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise GatewayError("OPENROUTER_API_KEY is not set")
    suffix = secrets.token_hex(4)
    labels = ["--label", f"{MANAGED}=1", "--label", f"{INSTANCE_LABEL}={instance_id}"]
    network = f"pqcbench-net-{suffix}"
    gateway = f"pqcbench-gw-{suffix}"
    log_dir.mkdir(parents=True, exist_ok=True)
    docker("network", "create", "--internal", *labels, network)
    provider = model.provider.model_dump(mode="json", exclude_none=True)
    env = [
        "-e", "OPENROUTER_API_KEY",
        "-e", f"PQCBENCH_BUDGET_USD={budget_usd}",
        "-e", f"PQCBENCH_PROVIDER={json.dumps(provider)}",
        "-e", f"PQCBENCH_MODEL={model.openrouter_id}",
        "-e", f"PQCBENCH_AGENT_TARGET={AGENT_ALIAS}:{AGENT_PORT}",
    ]  # fmt: skip
    if max_calls:
        env += ["-e", f"PQCBENCH_MAX_CALLS={max_calls}"]
    if upstream:
        env += ["-e", f"PQCBENCH_UPSTREAM={upstream}"]
    if spec:
        env += ["-e", f"PQCBENCH_SPEC_DOCS={json.dumps(list(spec.docs))}",
                "-e", f"PQCBENCH_SPEC_MAX_K={spec.max_k}",
                "-e", f"PQCBENCH_SPEC_MAX_CALLS={spec.max_calls}",
                "-e", f"PQCBENCH_SPEC_IMAGES={int(spec.images)}",
                "-e", f"PQCBENCH_SPEC_MAX_IMAGES={spec.images_in_context or 0}"]  # fmt: skip
        if spec.upstream:
            env += ["-e", f"PQCBENCH_SPEC_UPSTREAM={spec.upstream}"]
    net = AttemptNetwork(network, gateway, log_dir, agent_url="")
    try:
        docker(
            "create", "--name", gateway, *labels,
            "--network", network, "--network-alias", GATEWAY_ALIAS,
            "-p", f"127.0.0.1::{GATEWAY_PORT}", "-p", f"127.0.0.1::{AGENT_PORT}",
            "--add-host", "host.docker.internal:host-gateway",
            *env,
            "-v", f"{HARNESS_ROOT / 'docker' / 'gateway'}:/app:ro",
            "-v", f"{log_dir}:/logs",
            GATEWAY_IMAGE, "python", "-u", "/app/gateway.py",
        )  # fmt: skip
        docker("network", "connect", "bridge", gateway)
        docker("start", gateway)
        _wait_healthy(gateway)
        agent_port = _host_port(gateway, AGENT_PORT)
    except Exception:
        stop_attempt_network(net)
        raise
    return AttemptNetwork(network, gateway, log_dir, agent_url=f"http://127.0.0.1:{agent_port}")


def _host_port(container: str, port: int) -> str:
    return docker("port", container, str(port)).strip().splitlines()[0].rsplit(":", 1)[1]


def _wait_healthy(gateway: str, timeout_s: float = 30) -> None:
    port = _host_port(gateway, GATEWAY_PORT)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2):
                return
        except OSError:
            time.sleep(0.5)
    raise GatewayError(f"gateway {gateway} did not become healthy")


def stop_attempt_network(net: AttemptNetwork) -> None:
    docker("rm", "-f", net.gateway, check=False)
    docker("network", "rm", net.network, check=False)


_EGRESS_PROBE = (
    "if command -v getent >/dev/null && getent hosts openrouter.ai >/dev/null; then exit 1; fi; "
    "if command -v curl >/dev/null && curl -s -m 5 -o /dev/null https://1.1.1.1; then exit 1; fi; "
    "if command -v wget >/dev/null && wget -q -T 5 -O /dev/null https://1.1.1.1; then exit 1; fi; "
    "exit 0"
)


def probe_no_egress(container: str) -> bool:
    """True if the container can neither resolve nor reach a public host."""
    proc = subprocess.run(
        ["docker", "exec", container, "sh", "-c", _EGRESS_PROBE], capture_output=True, text=True
    )
    return proc.returncode == 0
