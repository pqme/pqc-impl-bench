"""Wall-clock timing of named stages (image pull, builds, agent, grading setup/build/test)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any


class Timings:
    def __init__(self) -> None:
        self.stages: dict[str, dict[str, Any]] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        started = datetime.now(UTC).isoformat()
        start = time.monotonic()
        ok = False
        try:
            yield
            ok = True
        finally:
            self.stages[name] = {
                "started_at": started,
                "seconds": round(time.monotonic() - start, 3),
                "ok": ok,
            }

    def add(self, name: str, seconds: float, **extra: Any) -> None:
        self.stages[name] = {"seconds": round(seconds, 3), "ok": True, **extra}

    def merge(self, other: dict[str, dict[str, Any]], prefix: str = "") -> None:
        for name, value in other.items():
            self.stages[prefix + name] = value

    def as_dict(self) -> dict[str, dict[str, Any]]:
        return dict(self.stages)
