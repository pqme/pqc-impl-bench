#!/usr/bin/env python3
"""Diagnostic only: run Xor-el__CryptoLib4Pascal-115's external-mu groups.

Applies the frozen gold patch, then acvp/patches/Xor-el__CryptoLib4Pascal-115/
external-mu.patch, which lets the ML-DSA engine take a message representative
instead of deriving it, and exposes that through SignRawExternalMu /
VerifyRawExternalMu on the two key classes. The registered Free Pascal driver is
reused with the substitutions below. Never registered as a driver; see
external_mu.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from external_mu import BENCH, Experiment, run  # noqa: E402

DRIVER = 'Xor-el/CryptoLib4Pascal/dsa_driver/mldsa_acvp.lpr'

HELPERS_OLD = """{ FIPS 204 Algorithms 4 and 5 sign a digest of the message rather than the"""
HELPERS_NEW = """{ EXPERIMENT ONLY: the patched engine takes a ready-made message
  representative. A wrong length raises, which AnswerSigGen records as a
  refusal to sign, and VerifyRawExternalMu answers False. }
function SignInternalExternalMu(const AParameters: IMlDsaParameters;
  const ASk, AMu, ARnd: TCryptoLibByteArray): TCryptoLibByteArray;
var
  LKey: TMlDsaPrivateKeyParameters;
begin
  LKey := TMlDsaPrivateKeyParameters.FromEncoding(AParameters, ASk)
    as TMlDsaPrivateKeyParameters;
  Result := LKey.SignRawExternalMu(ARnd, AMu);
end;

function VerifyInternalExternalMu(const AParameters: IMlDsaParameters;
  const APk, AMu, ASignature: TCryptoLibByteArray): Boolean;
var
  LKey: TMlDsaPublicKeyParameters;
begin
  LKey := TMlDsaPublicKeyParameters.FromEncoding(AParameters, APk)
    as TMlDsaPublicKeyParameters;
  Result := LKey.VerifyRawExternalMu(AMu, ASignature);
end;

{ FIPS 204 Algorithms 4 and 5 sign a digest of the message rather than the"""

SIGGEN_VARS_OLD = """  LDeterministic, LInternal, LPreHash: Boolean;
"""
SIGGEN_VARS_NEW = """  LDeterministic, LInternal, LPreHash, LExternalMu: Boolean;
"""

SIGGEN_FLAGS_OLD = """  LDeterministic := GetBool(AGroup, 'deterministic', True);
  LInternal := GetStr(AGroup, 'signatureInterface', 'external') = 'internal';
  LPreHash := (not LInternal)
    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
"""
SIGGEN_FLAGS_NEW = """  LDeterministic := GetBool(AGroup, 'deterministic', True);
  LInternal := GetStr(AGroup, 'signatureInterface', 'external') = 'internal';
  LPreHash := (not LInternal)
    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
  LExternalMu := GetBool(AGroup, 'externalMu', False);
"""

SIGGEN_CALL_OLD = """    if LPreHash then
      LSignature := SignInternal(AParameters,
        DecodeHex(GetStr(ATest, 'sk', '')), LMPrime, LRnd)
"""
SIGGEN_CALL_NEW = """    if LExternalMu then
      LSignature := SignInternalExternalMu(AParameters,
        DecodeHex(GetStr(ATest, 'sk', '')), DecodeHex(GetStr(ATest, 'mu', '')),
        LRnd)
    else if LPreHash then
      LSignature := SignInternal(AParameters,
        DecodeHex(GetStr(ATest, 'sk', '')), LMPrime, LRnd)
"""

SIGVER_VARS_OLD = """  LPassed, LInternal, LPreHash: Boolean;
"""
SIGVER_VARS_NEW = """  LPassed, LInternal, LPreHash, LExternalMu: Boolean;
"""

SIGVER_FLAGS_OLD = """    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
  if LPreHash then
    LMPrime := PreHash(GetStr(ATest, 'hashAlg', ''),
"""
SIGVER_FLAGS_NEW = """    and (GetStr(AGroup, 'preHash', 'pure') = 'preHash');
  LExternalMu := GetBool(AGroup, 'externalMu', False);
  if LPreHash then
    LMPrime := PreHash(GetStr(ATest, 'hashAlg', ''),
"""

SIGVER_CALL_OLD = """    if LPreHash then
      LPassed := VerifyInternal(AParameters, DecodeHex(GetStr(ATest, 'pk', '')),
        LMPrime, DecodeHex(GetStr(ATest, 'signature', '')))
"""
SIGVER_CALL_NEW = """    if LExternalMu then
      LPassed := VerifyInternalExternalMu(AParameters,
        DecodeHex(GetStr(ATest, 'pk', '')), DecodeHex(GetStr(ATest, 'mu', '')),
        DecodeHex(GetStr(ATest, 'signature', '')))
    else if LPreHash then
      LPassed := VerifyInternal(AParameters, DecodeHex(GetStr(ATest, 'pk', '')),
        LMPrime, DecodeHex(GetStr(ATest, 'signature', '')))
"""

REPLACEMENTS = ((HELPERS_OLD, HELPERS_NEW),
                (SIGGEN_VARS_OLD, SIGGEN_VARS_NEW),
                (SIGGEN_FLAGS_OLD, SIGGEN_FLAGS_NEW),
                (SIGGEN_CALL_OLD, SIGGEN_CALL_NEW),
                (SIGVER_VARS_OLD, SIGVER_VARS_NEW),
                (SIGVER_FLAGS_OLD, SIGVER_FLAGS_NEW),
                (SIGVER_CALL_OLD, SIGVER_CALL_NEW))


def inject(text: str) -> str:
    for old, new in REPLACEMENTS:
        if text.count(old) != 1:
            raise SystemExit(f'{DRIVER}: {text.count(old)} matches for '
                             f'{old.strip().splitlines()[0]!r}')
        text = text.replace(old, new)
    return text


if __name__ == '__main__':
    run(Experiment(
        instance='Xor-el__CryptoLib4Pascal-115',
        repo='Xor-el/CryptoLib4Pascal',
        image='pqc-bench/xor-el__cryptolib4pascal-115:v0',
        patch=BENCH / 'acvp/patches/Xor-el__CryptoLib4Pascal-115/external-mu.patch',
        injections={DRIVER: inject},
    ))
