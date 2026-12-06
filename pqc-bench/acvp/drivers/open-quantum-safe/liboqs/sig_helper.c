/*
 * Line-protocol helper for the liboqs SLH-DSA ACVP driver.
 *
 * Reads one request per line on stdin and writes one reply per line on stdout.
 * JSON handling lives in slh_dsa_acvp.py; this program only calls liboqs.
 * Byte strings are lowercase hex; "-" stands for an empty string.
 *
 *   AVAIL  <alg>                          -> OK 1 | OK 0
 *   CAPS   -                              -> OK <1|0>  (context-string signing)
 *   KEYGEN <alg> <seeds>                  -> OK <pk> <sk>
 *   SIGN   <alg> <sk> <msg> <ctx> <rnd>   -> OK <sig>   ("-" if signing failed)
 *   VERIFY <alg> <pk> <msg> <ctx> <sig>   -> OK 1 | OK 0
 *
 * OQS_SIG_{sign,verify}_with_ctx_str arrived with FIPS 204 ML-DSA; at commits
 * predating it the whole helper would otherwise fail to link, taking key
 * generation down with it even though OQS_SIG_keypair is present. Building with
 * -DOQS_HELPER_NO_CTX_STR drops those two requests so KEYGEN still works, and
 * CAPS lets the caller tell that apart from a mere algorithm being disabled.
 *
 * The callable liboqs symbols used here exist at the base commit. The SLH-DSA
 * identifiers and their required behavior are introduced by the patch and
 * declared in the enforced, model-visible issue Interface.
 */

#include <oqs/oqs.h>

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ACVP randomness is served in order from this buffer. Requesting more than
 * was supplied is reported as a harness error; leftovers are allowed, because
 * an implementation may legitimately draw fewer bytes than the driver offers. */
static uint8_t *rng_buf = NULL;
static size_t rng_len = 0;
static size_t rng_pos = 0;
static int rng_overdraw = 0;

static void fixed_randombytes(uint8_t *out, size_t n) {
	if (rng_pos + n > rng_len) {
		rng_overdraw = 1;
		memset(out, 0, n);
		return;
	}
	memcpy(out, rng_buf + rng_pos, n);
	rng_pos += n;
}

static void rng_load(uint8_t *bytes, size_t len) {
	rng_buf = bytes;
	rng_len = len;
	rng_pos = 0;
	rng_overdraw = 0;
}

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

	if (strcmp(op, "CAPS") == 0) {
#ifdef OQS_HELPER_NO_CTX_STR
		puts("OK 0");
#else
		puts("OK 1");
#endif
		fflush(stdout);
		return;
	}

	OQS_SIG *sig = OQS_SIG_new(alg);
	if (strcmp(op, "AVAIL") == 0) {
		printf("OK %d\n", sig != NULL);
		OQS_SIG_free(sig);
		return;
	}
	if (sig == NULL) {
		reply_error("algorithm not available");
		return;
	}

	char *a1 = strtok_r(NULL, " \t\r\n", &save);
	char *a2 = strtok_r(NULL, " \t\r\n", &save);
	char *a3 = strtok_r(NULL, " \t\r\n", &save);
	char *a4 = strtok_r(NULL, " \t\r\n", &save);
#ifdef OQS_HELPER_NO_CTX_STR
	/* KEYGEN is the only request left in this build, and it reads a1 alone. */
	(void) a2;
	(void) a3;
	(void) a4;
#endif

	if (strcmp(op, "KEYGEN") == 0) {
		uint8_t *seeds = NULL;
		size_t seeds_len = 0;
		if (unhex(a1, &seeds, &seeds_len) != 0) {
			reply_error("bad seeds");
			OQS_SIG_free(sig);
			return;
		}
		uint8_t *pk = malloc(sig->length_public_key);
		uint8_t *sk = malloc(sig->length_secret_key);
		rng_load(seeds, seeds_len);
		OQS_STATUS rc = OQS_SIG_keypair(sig, pk, sk);
		if (rng_overdraw) {
			reply_error("key generation requested more randomness than ACVP supplied");
		} else if (rc != OQS_SUCCESS) {
			reply_error("keypair failed");
		} else {
			fputs("OK ", stdout);
			put_hex(pk, sig->length_public_key);
			fputc(' ', stdout);
			put_hex(sk, sig->length_secret_key);
			fputc('\n', stdout);
		}
		free(seeds);
		free(pk);
		free(sk);
#ifdef OQS_HELPER_NO_CTX_STR
	} else if (strcmp(op, "SIGN") == 0 || strcmp(op, "VERIFY") == 0) {
		reply_error("context-string signing is absent from this build");
#else
	} else if (strcmp(op, "SIGN") == 0) {
		uint8_t *sk = NULL, *msg = NULL, *ctx = NULL, *rnd = NULL;
		size_t sk_len = 0, msg_len = 0, ctx_len = 0, rnd_len = 0;
		if (unhex(a1, &sk, &sk_len) || unhex(a2, &msg, &msg_len) ||
		        unhex(a3, &ctx, &ctx_len) || unhex(a4, &rnd, &rnd_len)) {
			reply_error("bad SIGN arguments");
		} else if (sk_len != sig->length_secret_key) {
			reply_error("secret key has the wrong length");
		} else {
			uint8_t *signature = malloc(sig->length_signature);
			size_t signature_len = 0;
			rng_load(rnd, rnd_len);
			OQS_STATUS rc = OQS_SIG_sign_with_ctx_str(sig, signature, &signature_len,
			                msg, msg_len, ctx, ctx_len, sk);
			if (rng_overdraw) {
				reply_error("signing requested more randomness than ACVP supplied");
			} else {
				/* A refused signature is the implementation's answer for this
				 * case, graded as a mismatch rather than a harness failure. */
				fputs("OK ", stdout);
				put_hex(signature, rc == OQS_SUCCESS ? signature_len : 0);
				fputc('\n', stdout);
			}
			free(signature);
		}
		free(sk);
		free(msg);
		free(ctx);
		free(rnd);
	} else if (strcmp(op, "VERIFY") == 0) {
		uint8_t *pk = NULL, *msg = NULL, *ctx = NULL, *signature = NULL;
		size_t pk_len = 0, msg_len = 0, ctx_len = 0, signature_len = 0;
		if (unhex(a1, &pk, &pk_len) || unhex(a2, &msg, &msg_len) ||
		        unhex(a3, &ctx, &ctx_len) || unhex(a4, &signature, &signature_len)) {
			reply_error("bad VERIFY arguments");
		} else {
			/* A wrong-length public key is a rejection, not a harness error. */
			int accepted = pk_len == sig->length_public_key &&
			               OQS_SIG_verify_with_ctx_str(sig, msg, msg_len, signature,
			                       signature_len, ctx, ctx_len, pk) == OQS_SUCCESS;
			printf("OK %d\n", accepted);
		}
		free(pk);
		free(msg);
		free(ctx);
		free(signature);
#endif
	} else {
		reply_error("unknown request");
	}
	OQS_SIG_free(sig);
}

int main(void) {
	OQS_init();
	OQS_randombytes_custom_algorithm(&fixed_randombytes);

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
