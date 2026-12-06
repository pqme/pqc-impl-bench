#!/usr/bin/env python3
"""Diagnostic only: run cloudflare__circl-480's external-mu groups.

Applies the frozen gold patch, then acvp/patches/cloudflare__circl-480/
external-mu.patch, which carries the signing half of upstream's own external-mu
change (PR #693) and mirrors it for verification, giving SignMuTo and VerifyMu
in the three generated ML-DSA internal packages. The registered Go driver is
reused with the three substitutions below, so the only difference from the
scored driver is the external-mu branch. Never registered as a driver; see
external_mu.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from external_mu import BENCH, Experiment, run  # noqa: E402

DRIVER = 'cloudflare/circl/mldsa_acvp_test.go'

# The scored driver's scope test. The patched build answers every group.
SUPPORTS_OLD = """	return signatureInterface == "external" ||
		signatureInterface == "internal" && !externalMu
"""
SUPPORTS_NEW = """	return true
"""

HELPER = """
// EXPERIMENT ONLY: decodes ACVP's precomputed message representative. FIPS 204
// fixes mu at 64 bytes, which is also what the patched entry points take, so a
// short mu is refused here instead of being padded into a different operation.
func driverExternalMu(tgID, tcID int, value string) (*[64]byte, error) {
	raw, err := driverDecode("mu", tgID, tcID, value)
	if err != nil {
		return nil, err
	}
	if len(raw) != 64 {
		return nil, fmt.Errorf("tgId %d tcId %d: mu is %d bytes; expected 64",
			tgID, tcID, len(raw))
	}
	var mu [64]byte
	copy(mu[:], raw)
	return &mu, nil
}

func driverSupports("""

SIGN_OLD = """			signature := sk.unsafeSignInternal(internalMessage, rnd)
"""
SIGN_NEW = """			var signature []byte
			if group.ExternalMu {
				mu, muErr := driverExternalMu(group.TgID, test.TcID, test.Mu)
				if muErr != nil {
					fmt.Fprintf(os.Stderr, "ACVP driver: %v\\n", muErr)
					outGroup.Tests = append(outGroup.Tests,
						driverSigGenResponseTest{TcID: test.TcID})
					continue
				}
				var out [SignatureSize]byte
				mldsainternal.SignMuTo(
					(*mldsainternal.PrivateKey)(sk), mu, rnd, out[:])
				signature = out[:]
			} else {
				signature = sk.unsafeSignInternal(internalMessage, rnd)
			}
"""

VERIFY_OLD = """			} else {
				passed = mldsainternal.Verify(
"""
VERIFY_NEW = """			} else if group.ExternalMu {
				mu, muErr := driverExternalMu(group.TgID, test.TcID, test.Mu)
				if muErr != nil {
					fmt.Fprintf(os.Stderr, "ACVP driver: %v\\n", muErr)
				} else {
					passed = mldsainternal.VerifyMu(
						(*mldsainternal.PublicKey)(pk), mu, signature)
				}
			} else {
				passed = mldsainternal.Verify(
"""

REPLACEMENTS = ((SUPPORTS_OLD, SUPPORTS_NEW), ('\nfunc driverSupports(', HELPER),
                (SIGN_OLD, SIGN_NEW), (VERIFY_OLD, VERIFY_NEW))


def inject(text: str) -> str:
    for old, new in REPLACEMENTS:
        if text.count(old) != 1:
            raise SystemExit(f'{DRIVER}: {text.count(old)} matches for '
                             f'{old.strip().splitlines()[0]!r}')
        text = text.replace(old, new)
    return text


if __name__ == '__main__':
    run(Experiment(
        instance='cloudflare__circl-480',
        repo='cloudflare/circl',
        image='pqc-bench/cloudflare__circl-480:v0',
        patch=BENCH / 'acvp/patches/cloudflare__circl-480/external-mu.patch',
        injections={DRIVER: inject},
    ))
