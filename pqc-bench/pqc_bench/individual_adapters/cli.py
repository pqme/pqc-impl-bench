"""Individual PR-case reporting for the workshop instances (default workshop grading)."""

import argparse
import importlib
import sys

ACTIONS = {
    "freeze": ("pqc_bench.individual_adapters.freeze", "Freeze targets from verified reference archives"),
    "sources": (
        "pqc_bench.individual_adapters.sources",
        "Recover audited sources from local base images",
    ),
    "run": (
        "pqc_bench.individual_adapters.run",
        "Run R1/R2/R3 or a candidate implementation patch",
    ),
    "build": (
        "pqc_bench.individual_adapters.build",
        "Rebuild catalogs and overlays from audited sources",
    ),
    "report": (
        "pqc_bench.individual_case_report",
        "Render grouped JSON/Markdown from recorded outcomes",
    ),
    "compare": (
        "pqc_bench.individual_adapters.comparison",
        "Compare recorded phases by individual case",
    ),
    "controls": (
        "pqc_bench.individual_adapters.controls",
        "Build explicitly labeled failing-test controls",
    ),
}


def main():
    p = argparse.ArgumentParser(
        description=__doc__,
        epilog="\n".join(f"{k}: {v[1]}" for k, v in ACTIONS.items()),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("action", choices=ACTIONS)
    if len(sys.argv) == 1 or sys.argv[1] in ("-h", "--help"):
        p.print_help()
        return
    args, rest = p.parse_known_args()
    old = sys.argv
    try:
        sys.argv = [old[0] + " " + args.action, *rest]
        importlib.import_module(ACTIONS[args.action][0]).main()
    finally:
        sys.argv = old


if __name__ == "__main__":
    main()
