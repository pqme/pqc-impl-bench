"""Shared types for test-log parsers: log text in, ``{test name: status}`` out."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum


class TestStatus(StrEnum):
    __test__ = False  # not a pytest test class

    PASSED = "PASSED"
    FAILED = "FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


# When one name is reported more than once (e.g. the same test function in two cargo
# targets), the most severe report wins, so a failure is never hidden by a later pass.
_SEVERITY = {
    TestStatus.SKIPPED: 0,
    TestStatus.PASSED: 1,
    TestStatus.ERROR: 2,
    TestStatus.FAILED: 3,
}


@dataclass
class ParseResult:
    tests: dict[str, TestStatus] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def record(self, name: str, status: TestStatus) -> None:
        name = name.strip()
        if not name:
            return
        previous = self.tests.get(name)
        if previous is None or _SEVERITY[status] > _SEVERITY[previous]:
            self.tests[name] = status
        if previous is not None:
            self.warnings.append(f"duplicate result for {name!r}")


Parser = Callable[[str], ParseResult]
