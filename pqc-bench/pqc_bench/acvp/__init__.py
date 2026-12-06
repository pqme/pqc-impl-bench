"""ACVP conformance validation — an oracle independent of the repo's own tests.

`run_instance.py` asks "did the maintainer's tests flip?". This package asks
"does this code compute FIPS 203/204/205 correctly?", by running NIST's
published test vectors against the implementation. The two never share inputs,
which is what makes a disagreement between them meaningful.

Typical use:

    from pqc_bench.acvp import drivers, service

    driver = drivers.get_driver("cloudflare/circl", "ML-KEM-keyGen-FIPS203")
    report = service.validate(
        instance_id="cloudflare__circl-470",
        repo="cloudflare/circl",
        image="pqc-bench/cloudflare__circl-470:v0",
        driver=driver,
        patch=Path("model.patch"),
        require_strong_interface=True,   # grading someone else's patch
    )
    if report.gradeable:
        print(report.conformance_rate)

Read `outcomes.py` first: a run has three outcomes, not two, and
`conformance_rate` is None — never 0.0 — when nothing was graded.
"""

from pqc_bench.acvp.outcomes import (
    CaseResult,
    ConformanceReport,
    RunStatus,
)

__all__ = ["CaseResult", "ConformanceReport", "RunStatus"]
