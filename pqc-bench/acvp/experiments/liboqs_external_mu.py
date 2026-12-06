#!/usr/bin/env python3
"""Diagnostic only: run open-quantum-safe__liboqs-1919's external-mu groups.

Applies the frozen gold patch, then acvp/patches/open-quantum-safe__liboqs-1919/
external-mu.patch, which gives the three ML-DSA reference implementations
`crypto_sign_{signature,verify}_extmu` over the same code the internal entry
points run, named after liboqs' own external-mu work in PR #2366. The registered driver — its wrapper, its internal helper and
its adapter — is reused with the substitutions below. Never registered as a
driver; see external_mu.py.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from external_mu import BENCH, Experiment, run  # noqa: E402

HELPER = 'open-quantum-safe/liboqs/ml_dsa_internal_helper.c'
ADAPTER = 'open-quantum-safe/liboqs/ml_dsa_acvp.py'

HELPER_DECLS_OLD = """typedef int (*sign_internal_fn)(uint8_t *, size_t *, const uint8_t *, size_t,
"""
HELPER_DECLS_NEW = """/* EXPERIMENT ONLY: supplied by acvp/patches/open-quantum-safe__liboqs-1919/
 * external-mu.patch, which is not part of the frozen gold patch. */
#define MU_BYTES 64

extern int pqcrystals_ml_dsa_44_ref_signature_extmu(
    uint8_t *sig, size_t *siglen, const uint8_t mu[MU_BYTES],
    const uint8_t rnd[RND_BYTES], const uint8_t *sk);
extern int pqcrystals_ml_dsa_44_ref_verify_extmu(
    const uint8_t *sig, size_t siglen, const uint8_t mu[MU_BYTES],
    const uint8_t *pk);
extern int pqcrystals_ml_dsa_65_ref_signature_extmu(
    uint8_t *sig, size_t *siglen, const uint8_t mu[MU_BYTES],
    const uint8_t rnd[RND_BYTES], const uint8_t *sk);
extern int pqcrystals_ml_dsa_65_ref_verify_extmu(
    const uint8_t *sig, size_t siglen, const uint8_t mu[MU_BYTES],
    const uint8_t *pk);
extern int pqcrystals_ml_dsa_87_ref_signature_extmu(
    uint8_t *sig, size_t *siglen, const uint8_t mu[MU_BYTES],
    const uint8_t rnd[RND_BYTES], const uint8_t *sk);
extern int pqcrystals_ml_dsa_87_ref_verify_extmu(
    const uint8_t *sig, size_t siglen, const uint8_t mu[MU_BYTES],
    const uint8_t *pk);

typedef int (*sign_external_mu_fn)(uint8_t *, size_t *, const uint8_t *,
                                   const uint8_t *, const uint8_t *);
typedef int (*verify_extmu_fn)(const uint8_t *, size_t, const uint8_t *,
                                     const uint8_t *);

static const struct {
\tconst char *name;
\tsign_external_mu_fn sign;
\tverify_extmu_fn verify;
} MU_IMPLEMENTATIONS[] = {
\t{"ML-DSA-44", pqcrystals_ml_dsa_44_ref_signature_extmu, pqcrystals_ml_dsa_44_ref_verify_extmu},
\t{"ML-DSA-65", pqcrystals_ml_dsa_65_ref_signature_extmu, pqcrystals_ml_dsa_65_ref_verify_extmu},
\t{"ML-DSA-87", pqcrystals_ml_dsa_87_ref_signature_extmu, pqcrystals_ml_dsa_87_ref_verify_extmu},
};

typedef int (*sign_internal_fn)(uint8_t *, size_t *, const uint8_t *, size_t,
"""

HELPER_BRANCH_OLD = """	} else {
		reply_error("unknown request");
	}
"""
HELPER_BRANCH_NEW = """	} else if (strcmp(op, "SIGNMU") == 0) {
		uint8_t *sk = NULL, *mu = NULL, *rnd = NULL;
		size_t sk_len = 0, mu_len = 0, rnd_len = 0;
		sign_external_mu_fn sign_mu = NULL;
		for (size_t i = 0; i < sizeof(MU_IMPLEMENTATIONS) / sizeof(MU_IMPLEMENTATIONS[0]); i++) {
			if (strcmp(alg, MU_IMPLEMENTATIONS[i].name) == 0) {
				sign_mu = MU_IMPLEMENTATIONS[i].sign;
			}
		}
		if (unhex(a1, &sk, &sk_len) || unhex(a2, &mu, &mu_len) ||
		        unhex(a3, &rnd, &rnd_len)) {
			reply_error("bad SIGNMU arguments");
		} else if (sign_mu == NULL) {
			reply_error("parameter set not available");
		} else if (sk_len != sig->length_secret_key || rnd_len != RND_BYTES) {
			reply_error("secret key or rnd has the wrong length");
		} else if (mu_len != MU_BYTES) {
			/* A refusal, not a harness error: the malformed-mu controls send
			 * exactly this, and FIPS 204 fixes mu at 64 bytes. */
			puts("OK -");
		} else {
			uint8_t *signature = malloc(sig->length_signature);
			size_t signature_len = 0;
			int rc = sign_mu(signature, &signature_len, mu, rnd, sk);
			fputs("OK ", stdout);
			put_hex(signature, rc == 0 ? signature_len : 0);
			fputc('\\n', stdout);
			free(signature);
		}
		free(sk);
		free(mu);
		free(rnd);
	} else if (strcmp(op, "VERIFYMU") == 0) {
		uint8_t *pk = NULL, *mu = NULL, *signature = NULL;
		size_t pk_len = 0, mu_len = 0, signature_len = 0;
		verify_extmu_fn verify_mu = NULL;
		for (size_t i = 0; i < sizeof(MU_IMPLEMENTATIONS) / sizeof(MU_IMPLEMENTATIONS[0]); i++) {
			if (strcmp(alg, MU_IMPLEMENTATIONS[i].name) == 0) {
				verify_mu = MU_IMPLEMENTATIONS[i].verify;
			}
		}
		if (unhex(a1, &pk, &pk_len) || unhex(a2, &mu, &mu_len) ||
		        unhex(a3, &signature, &signature_len)) {
			reply_error("bad VERIFYMU arguments");
		} else if (verify_mu == NULL) {
			reply_error("parameter set not available");
		} else {
			int accepted = pk_len == sig->length_public_key &&
			               mu_len == MU_BYTES &&
			               verify_mu(signature, signature_len, mu, pk) == 0;
			printf("OK %d\\n", accepted);
		}
		free(pk);
		free(mu);
		free(signature);
	} else {
		reply_error("unknown request");
	}
"""

ADAPTER_SUPPORTED_OLD = """    if group.get("externalMu"):
        # A ready-made message representative has no entry point here.
        return False
"""
ADAPTER_SUPPORTED_NEW = """    if group.get("externalMu"):
        # EXPERIMENT ONLY: the patched build does accept a ready-made mu.
        return internal_available
"""

ADAPTER_FLAG_OLD = """            through_internal = group.get("signatureInterface") == "internal" or \\
                group.get("preHash") == "preHash"
"""
ADAPTER_FLAG_NEW = """            through_internal = group.get("signatureInterface") == "internal" or \\
                group.get("preHash") == "preHash"
            external_mu = bool(group.get("externalMu"))
"""

ADAPTER_SIGN_OLD = """                    if through_internal:
                        pre, message = internal_input(group, test)
"""
ADAPTER_SIGN_NEW = """                    if external_mu:
                        (signature,) = internal.ask(
                            "SIGNMU", name, test["sk"], token(test["mu"]),
                            signing_randomness(group, test),
                        )
                    elif through_internal:
                        pre, message = internal_input(group, test)
"""

ADAPTER_VERIFY_OLD = """                elif through_internal:
                    pre, message = internal_input(group, test)
"""
ADAPTER_VERIFY_NEW = """                elif external_mu:
                    (verdict,) = internal.ask(
                        "VERIFYMU", name, test["pk"], token(test["mu"]),
                        token(test["signature"]),
                    )
                    tests.append({"tcId": test["tcId"], "testPassed": verdict == "1"})
                elif through_internal:
                    pre, message = internal_input(group, test)
"""


def _apply(label, replacements):
    def inject(text: str) -> str:
        for old, new in replacements:
            if text.count(old) != 1:
                raise SystemExit(f'{label}: {text.count(old)} matches for '
                                 f'{old.strip().splitlines()[0]!r}')
            text = text.replace(old, new)
        return text
    return inject


if __name__ == '__main__':
    run(Experiment(
        instance='open-quantum-safe__liboqs-1919',
        repo='open-quantum-safe/liboqs',
        image='pqc-bench/open-quantum-safe__liboqs-1919:v0',
        patch=BENCH / 'acvp/patches/open-quantum-safe__liboqs-1919/external-mu.patch',
        injections={
            HELPER: _apply(HELPER, ((HELPER_DECLS_OLD, HELPER_DECLS_NEW),
                                    (HELPER_BRANCH_OLD, HELPER_BRANCH_NEW))),
            ADAPTER: _apply(ADAPTER, ((ADAPTER_SUPPORTED_OLD, ADAPTER_SUPPORTED_NEW),
                                      (ADAPTER_FLAG_OLD, ADAPTER_FLAG_NEW),
                                      (ADAPTER_SIGN_OLD, ADAPTER_SIGN_NEW),
                                      (ADAPTER_VERIFY_OLD, ADAPTER_VERIFY_NEW))),
        },
    ))
