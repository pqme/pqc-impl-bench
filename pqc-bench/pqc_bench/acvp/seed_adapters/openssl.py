"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        '    my %out = (tcId => $test->{tcId});',
        """    if ($mode eq 'mldsa-siggen' && ($group->{keyFormat} // 'expanded') eq 'seed') {
        my ($pk, $sk) = $ask->('DSA_KEYGEN', $name, $test->{seed});
        $test = { %$test, sk => $sk };
    }
    my %out = (tcId => $test->{tcId});""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'openssl/openssl/pqc_acvp.pl': inject}
