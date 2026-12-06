"""Adapt TR1 seed inputs using the candidate's declared key-generation API."""
from . import replace_once

REPLACEMENTS = (
    (
        '    if LExternalMu then\n      LSignature :=',
        """    if GetStr(AGroup, 'keyFormat', 'expanded') = 'seed' then
      ATest.Add('sk', EncodeHex(TMlDsaPrivateKeyParameters.FromSeed(AParameters,
        DecodeHex(GetStr(ATest, 'seed', ''))).GetEncoded()));
    if LExternalMu then
      LSignature :=""",
    ),
)


def inject(source: str) -> str:
    for old, new in REPLACEMENTS:
        source = replace_once(source, old, new)
    return source


INJECTIONS = {'Xor-el/CryptoLib4Pascal/dsa_driver/mldsa_acvp.lpr': inject}
