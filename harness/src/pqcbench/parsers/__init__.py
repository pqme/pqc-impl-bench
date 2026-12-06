"""Test-log parsers, keyed by the instance's ``pqc_bench.parser`` label."""

from __future__ import annotations

from pqcbench.parsers.automake import parse_automake
from pqcbench.parsers.base import Parser, ParseResult, TestStatus
from pqcbench.parsers.botan import parse_botan
from pqcbench.parsers.cargo import parse_cargo
from pqcbench.parsers.fpcunit import parse_fpcunit
from pqcbench.parsers.go import parse_go
from pqcbench.parsers.jtreg import parse_jtreg
from pqcbench.parsers.openssl_tap import parse_openssl_tap
from pqcbench.parsers.pytest import parse_pytest
from pqcbench.parsers.vtest import parse_vtest
from pqcbench.parsers.wolfssl import parse_wolfssl

PARSERS: dict[str, Parser] = {
    "automake": parse_automake,
    "botan": parse_botan,
    "cargo": parse_cargo,
    "fpcunit": parse_fpcunit,
    "go": parse_go,
    "jtreg": parse_jtreg,
    "openssl-tap": parse_openssl_tap,
    "pytest": parse_pytest,
    "vtest": parse_vtest,
    "wolfssl": parse_wolfssl,
}

# Parsers whose format has not yet been checked against a real log from a gold-patch run.
# The gold gate (Phase 2) saves real logs as fixtures and clears entries from this set.
UNVERIFIED_FORMATS: frozenset[str] = frozenset({"botan", "fpcunit", "vtest", "wolfssl"})


def get_parser(label: str) -> Parser:
    try:
        return PARSERS[label]
    except KeyError:
        raise KeyError(f"no parser for {label!r}; known: {sorted(PARSERS)}") from None


__all__ = ["PARSERS", "UNVERIFIED_FORMATS", "ParseResult", "Parser", "TestStatus", "get_parser"]
