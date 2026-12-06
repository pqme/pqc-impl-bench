"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        '            for test in group["tests"]:\n',
        """            for test in group["tests"]:
                if mode == "siggen" and group.get("keyFormat") == "seed":
                    _, sk = helper.ask("KEYGEN", name, test["seed"])
                    test = {**test, "sk": sk}
""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'open-quantum-safe/liboqs/ml_dsa_acvp.py': inject}
