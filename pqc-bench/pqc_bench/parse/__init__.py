"""Parse test-runner output into {test_id: status}.

Each test framework prints results differently, so the recipe names a parser and
`get_parser` returns the matching function. The names are the `parser` values a
recipe may use:

    unittest | pytest | cargo | go | ctest | exitcode | openssl-tap | gtest
    mbedtls | jtreg | wolfssl | botan | automake | vtest | fpcunit

One module per parser, each holding that framework's regexes, its status map and
its parse function, so adding a framework means adding a file and one registry
entry rather than editing a single long module. Two modules carry a `_log`
suffix — `unittest_log` and `pytest_log` — so they cannot be mistaken for, or
shadow, the stdlib and installed packages of the same name.

`_common` holds the truncation guard the output-parsing frameworks share: a run
whose exit code says it stopped mid-stream is discarded rather than reported as
a green partial result.
"""

from __future__ import annotations

from typing import Callable

from .automake import parse_automake
from .botan import botan_requested_groups, botan_silent_groups, parse_botan
from .cargo import parse_cargo
from .ctest import parse_ctest
from .exitcode import parse_exitcode
from .fpcunit import parse_fpcunit
from .go import parse_go
from .gtest import parse_gtest
from .jtreg import parse_jtreg
from .mbedtls import parse_mbedtls
from .openssl_tap import parse_openssl_tap
from .pytest_log import parse_pytest
from .unittest_log import parse_unittest
from .vtest import parse_vtest
from .wolfssl import parse_wolfssl

_PARSERS: dict[str, Callable[[str], dict[str, str]]] = {
    "unittest": parse_unittest,
    "pytest": parse_pytest,
    "cargo": parse_cargo,
    "go": parse_go,
    "ctest": parse_ctest,
    "exitcode": parse_exitcode,
    "openssl-tap": parse_openssl_tap,
    "gtest": parse_gtest,
    "mbedtls": parse_mbedtls,
    "jtreg": parse_jtreg,
    "wolfssl": parse_wolfssl,
    "botan": parse_botan,
    "automake": parse_automake,
    "vtest": parse_vtest,
    "fpcunit": parse_fpcunit,
}


def get_parser(name: str) -> Callable[[str], dict[str, str]]:
    try:
        return _PARSERS[name]
    except KeyError:
        known = ", ".join(sorted(_PARSERS))
        raise SystemExit(f"Unknown parser {name!r}. Known: {known}")


__all__ = [
    "get_parser",
    "botan_requested_groups",
    "botan_silent_groups",
    "parse_automake",
    "parse_botan",
    "parse_cargo",
    "parse_ctest",
    "parse_exitcode",
    "parse_fpcunit",
    "parse_go",
    "parse_gtest",
    "parse_jtreg",
    "parse_mbedtls",
    "parse_openssl_tap",
    "parse_pytest",
    "parse_unittest",
    "parse_vtest",
    "parse_wolfssl",
]
