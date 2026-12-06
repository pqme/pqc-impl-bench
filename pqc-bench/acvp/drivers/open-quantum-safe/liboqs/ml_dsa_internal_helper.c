/*
 * Line-protocol helper for liboqs' ML-DSA *internal* signature interface.
 *
 * Separate from sig_helper.c on purpose. That helper is shared with the SLH-DSA
 * driver and must keep linking at commits that have no ML-DSA at all; this one
 * links the six reference internal entry points directly, so it only builds
 * where they exist. The wrapper compiles it opportunistically and the driver
 * falls back to the public interface alone when the compile fails.
 *
 * Reads one request per line on stdin, writes one reply per line on stdout.
 * Byte strings are lowercase hex; "-" stands for an empty string.
 *
 *   PING      -                                -> OK 1
 *   SIGNINT   <alg> <sk> <msg> <pre> <rnd>     -> OK <sig>   ("-" if refused)
 *   VERIFYINT <alg> <pk> <msg> <pre> <sig>     -> OK 1 | OK 0
 *
 * These are FIPS 204's ML-DSA.Sign_internal and ML-DSA.Verify_internal. They
 * derive the message representative themselves, mu = H(tr || pre || m), so the
 * caller chooses what goes in `pre`: nothing for ACVP's internal groups, and
 * the Algorithm 4 prefix for its pre-hash groups. Nothing here can supply a
 * ready-made mu; no entry point accepts one.
 *
 * The symbols are the ones the instance's enforced Interface declares, and the
 * ones liboqs' own vector test links against. They are the reference
 * implementation; the public OQS_SIG path may dispatch to AVX2 instead, which
 * is why the findings record the internal groups as reference-implementation
 * results.
 */

#include <oqs/oqs.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RND_BYTES 32

extern int pqcrystals_ml_dsa_44_ref_signature_internal(
    uint8_t *sig, size_t *siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t rnd[RND_BYTES],
    const uint8_t *sk);
extern int pqcrystals_ml_dsa_44_ref_verify_internal(
    const uint8_t *sig, size_t siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t *pk);
extern int pqcrystals_ml_dsa_65_ref_signature_internal(
    uint8_t *sig, size_t *siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t rnd[RND_BYTES],
    const uint8_t *sk);
extern int pqcrystals_ml_dsa_65_ref_verify_internal(
    const uint8_t *sig, size_t siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t *pk);
extern int pqcrystals_ml_dsa_87_ref_signature_internal(
    uint8_t *sig, size_t *siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t rnd[RND_BYTES],
    const uint8_t *sk);
extern int pqcrystals_ml_dsa_87_ref_verify_internal(
    const uint8_t *sig, size_t siglen, const uint8_t *m, size_t mlen,
    const uint8_t *pre, size_t prelen, const uint8_t *pk);

typedef int (*sign_internal_fn)(uint8_t *, size_t *, const uint8_t *, size_t,
                                const uint8_t *, size_t, const uint8_t *,
                                const uint8_t *);
typedef int (*verify_internal_fn)(const uint8_t *, size_t, const uint8_t *,
                                  size_t, const uint8_t *, size_t,
                                  const uint8_t *);

/* ACVP's parameter-set names, which liboqs spells identically. */
static const struct {
	const char *name;
	sign_internal_fn sign;
	verify_internal_fn verify;
} IMPLEMENTATIONS[] = {
	{"ML-DSA-44", pqcrystals_ml_dsa_44_ref_signature_internal, pqcrystals_ml_dsa_44_ref_verify_internal},
	{"ML-DSA-65", pqcrystals_ml_dsa_65_ref_signature_internal, pqcrystals_ml_dsa_65_ref_verify_internal},
	{"ML-DSA-87", pqcrystals_ml_dsa_87_ref_signature_internal, pqcrystals_ml_dsa_87_ref_verify_internal},
};

static int hex_value(char c) {
	if (c >= '0' && c <= '9') return c - '0';
	if (c >= 'a' && c <= 'f') return c - 'a' + 10;
	if (c >= 'A' && c <= 'F') return c - 'A' + 10;
	return -1;
}

/* Decode hex into a fresh buffer; returns 0 on success. "-" decodes to empty. */
static int unhex(const char *text, uint8_t **out, size_t *len) {
	if (text == NULL) return -1;
	if (strcmp(text, "-") == 0) {
		*out = malloc(1);
		*len = 0;
		return *out == NULL ? -1 : 0;
	}
	size_t chars = strlen(text);
	if (chars % 2 != 0) return -1;
	*out = malloc(chars / 2 + 1);
	if (*out == NULL) return -1;
	for (size_t i = 0; i < chars / 2; i++) {
		int hi = hex_value(text[2 * i]);
		int lo = hex_value(text[2 * i + 1]);
		if (hi < 0 || lo < 0) {
			free(*out);
			return -1;
		}
		(*out)[i] = (uint8_t) (hi << 4 | lo);
	}
	*len = chars / 2;
	return 0;
}

static void put_hex(const uint8_t *bytes, size_t len) {
	static const char digits[] = "0123456789abcdef";
	if (len == 0) {
		fputc('-', stdout);
		return;
	}
	for (size_t i = 0; i < len; i++) {
		fputc(digits[bytes[i] >> 4], stdout);
		fputc(digits[bytes[i] & 0xf], stdout);
	}
}

static void reply_error(const char *message) {
	printf("ERR %s\n", message);
}

static void handle(char *line) {
	char *save = NULL;
	char *op = strtok_r(line, " \t\r\n", &save);
	char *alg = strtok_r(NULL, " \t\r\n", &save);
	if (op == NULL || alg == NULL) {
		reply_error("malformed request");
		return;
	}
	if (strcmp(op, "PING") == 0) {
		puts("OK 1");
		return;
	}

	sign_internal_fn sign = NULL;
	verify_internal_fn verify = NULL;
	for (size_t i = 0; i < sizeof(IMPLEMENTATIONS) / sizeof(IMPLEMENTATIONS[0]); i++) {
		if (strcmp(alg, IMPLEMENTATIONS[i].name) == 0) {
			sign = IMPLEMENTATIONS[i].sign;
			verify = IMPLEMENTATIONS[i].verify;
		}
	}
	/* Key and signature lengths come from the public registration, so a
	 * parameter set this build disabled is reported rather than guessed. */
	OQS_SIG *sig = OQS_SIG_new(alg);
	if (sign == NULL || sig == NULL) {
		reply_error("parameter set not available");
		OQS_SIG_free(sig);
		return;
	}

	char *a1 = strtok_r(NULL, " \t\r\n", &save);
	char *a2 = strtok_r(NULL, " \t\r\n", &save);
	char *a3 = strtok_r(NULL, " \t\r\n", &save);
	char *a4 = strtok_r(NULL, " \t\r\n", &save);

	if (strcmp(op, "SIGNINT") == 0) {
		uint8_t *sk = NULL, *msg = NULL, *pre = NULL, *rnd = NULL;
		size_t sk_len = 0, msg_len = 0, pre_len = 0, rnd_len = 0;
		if (unhex(a1, &sk, &sk_len) || unhex(a2, &msg, &msg_len) ||
		        unhex(a3, &pre, &pre_len) || unhex(a4, &rnd, &rnd_len)) {
			reply_error("bad SIGNINT arguments");
		} else if (sk_len != sig->length_secret_key) {
			reply_error("secret key has the wrong length");
		} else if (rnd_len != RND_BYTES) {
			reply_error("rnd must be 32 bytes");
		} else {
			uint8_t *signature = malloc(sig->length_signature);
			size_t signature_len = 0;
			int rc = sign(signature, &signature_len, msg, msg_len, pre, pre_len,
			              rnd, sk);
			/* A refused signature is this implementation's answer for the
			 * case, graded as a mismatch rather than a harness failure. */
			fputs("OK ", stdout);
			put_hex(signature, rc == 0 ? signature_len : 0);
			fputc('\n', stdout);
			free(signature);
		}
		free(sk);
		free(msg);
		free(pre);
		free(rnd);
	} else if (strcmp(op, "VERIFYINT") == 0) {
		uint8_t *pk = NULL, *msg = NULL, *pre = NULL, *signature = NULL;
		size_t pk_len = 0, msg_len = 0, pre_len = 0, signature_len = 0;
		if (unhex(a1, &pk, &pk_len) || unhex(a2, &msg, &msg_len) ||
		        unhex(a3, &pre, &pre_len) || unhex(a4, &signature, &signature_len)) {
			reply_error("bad VERIFYINT arguments");
		} else {
			/* A wrong-length public key is a rejection, not a harness error. */
			int accepted = pk_len == sig->length_public_key &&
			               verify(signature, signature_len, msg, msg_len, pre,
			                      pre_len, pk) == 0;
			printf("OK %d\n", accepted);
		}
		free(pk);
		free(msg);
		free(pre);
		free(signature);
	} else {
		reply_error("unknown request");
	}
	OQS_SIG_free(sig);
}

int main(void) {
	OQS_init();

	char *line = NULL;
	size_t cap = 0;
	while (getline(&line, &cap, stdin) != -1) {
		if (line[0] == '\n' || line[0] == '\0') continue;
		handle(line);
		fflush(stdout);
	}
	free(line);
	OQS_destroy();
	return 0;
}
