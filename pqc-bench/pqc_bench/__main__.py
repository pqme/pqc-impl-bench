"""Allow `python -m pqc_bench` from a source or editable checkout."""
from pqc_bench.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
