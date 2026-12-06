"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        'struct Group {',
        """struct Group {
	key_format string @[json: 'keyFormat']""",
    ),
    (
        "\tsk := mldsa.PrivateKey.from_bytes(decode('sk', test.sk)!, kind_of(group.parameter_set)!)!",
        """	sk := if group.key_format == 'seed' {
		mldsa.PrivateKey.from_seed(decode('seed', test.seed)!, kind_of(group.parameter_set)!)!
	} else {
		mldsa.PrivateKey.from_bytes(decode('sk', test.sk)!, kind_of(group.parameter_set)!)!
	}""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'vlang/v/ml_dsa_acvp.v': inject}
